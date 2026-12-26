from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)
_warned_unavailable = False
_warned_failed = False

# 上传连接数和分片大小采用保守默认，并限制历史大配置的影响。
DEFAULT_CONNECTIONS = 4
MAX_CONNECTIONS = 8
DEFAULT_PART_SIZE = 512 * 1024
ALLOWED_PART_SIZES = {
    32 * 1024,
    64 * 1024,
    128 * 1024,
    256 * 1024,
    512 * 1024,
}
CONNECTION_SIZE_STEP_BYTES = 8 * 1024 * 1024
LARGE_FILE_THRESHOLD_BYTES = 10 * 1024 * 1024


def _parse_env_positive_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = str(os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    if value <= 0:
        return default
    return max(minimum, min(value, maximum))


async def _wait_upload_senders_finished(senders: list[Any]) -> None:
    """成功上传时等待各 sender 最后一个分片请求，失败则向上传播。"""
    for sender in senders:
        previous = getattr(sender, "previous", None)
        if previous is not None:
            await previous


async def _cancel_upload_tasks(senders: list[Any]) -> None:
    """异常或取消时取消并收齐所有仍挂着的上传子任务。"""
    tasks: list[asyncio.Task[Any]] = []
    for sender in senders:
        previous = getattr(sender, "previous", None)
        if previous is None:
            continue
        tasks.append(previous)
        if not previous.done():
            previous.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


async def _disconnect_upload_senders(senders: list[Any]) -> None:
    """断开每个已创建的底层连接；清理失败只记录，取消在全部尝试后继续抛出。"""
    cancelled: asyncio.CancelledError | None = None
    for sender in senders:
        raw_sender = getattr(sender, "sender", None)
        if raw_sender is None:
            continue
        try:
            await raw_sender.disconnect()
        except asyncio.CancelledError as exc:
            if cancelled is None:
                cancelled = exc
        except Exception as exc:  # noqa: BLE001
            logger.warning("断开 FastTelethon 上传连接失败: %s", exc)
    if cancelled is not None:
        raise cancelled


async def _init_upload_senders(
    uploader: Any,
    *,
    file_id: int,
    file_size: int,
    part_size: int,
    connection_count: int,
) -> tuple[int, int, bool]:
    """1.0.7 的 _init_upload 在 gather 失败时不会暴露已创建 sender，这里逐个创建并保留以便回收。"""
    part_count = max(1, (file_size + part_size - 1) // part_size)
    is_large = file_size > LARGE_FILE_THRESHOLD_BYTES
    senders: list[Any] = []
    try:
        for index in range(connection_count):
            sender = await uploader._create_upload_sender(
                file_id,
                part_count,
                is_large,
                index,
                connection_count,
            )
            senders.append(sender)
    except BaseException:
        try:
            await _disconnect_upload_senders(senders)
        except BaseException:
            pass
        raise

    uploader.senders = senders
    uploader.upload_ticker = 0
    return part_size, part_count, is_large


async def fast_upload_file(
    client: Any,
    file_path: str | Path,
    *,
    connections: int | None = None,
    part_size: int = DEFAULT_PART_SIZE,
    progress_callback: Callable[[int, int], None] | None = None,
):
    """优先使用 FastTelethon 多连接上传，失败时自动降级到 Telethon 原生上传。"""
    global _warned_unavailable, _warned_failed

    path = Path(file_path)
    if connections is None:
        requested_connections = _parse_env_positive_int(
            "FAST_TELETHON_CONNECTIONS",
            DEFAULT_CONNECTIONS,
            1,
            MAX_CONNECTIONS,
        )
    else:
        try:
            requested_connections = max(1, min(int(connections), MAX_CONNECTIONS))
        except (TypeError, ValueError):
            requested_connections = DEFAULT_CONNECTIONS

    if part_size <= 0:
        part_size = DEFAULT_PART_SIZE
    elif part_size == DEFAULT_PART_SIZE:
        raw_part_size = str(os.environ.get("FAST_TELETHON_PART_SIZE") or "").strip()
        if raw_part_size:
            try:
                parsed_part_size = int(raw_part_size)
                if parsed_part_size > 0:
                    part_size = parsed_part_size
            except ValueError:
                part_size = DEFAULT_PART_SIZE
    if part_size not in ALLOWED_PART_SIZES:
        part_size = DEFAULT_PART_SIZE

    try:
        import FastTelethonhelper  # type: ignore  # noqa: F401
        from FastTelethonhelper.FastTelethon import ParallelTransferrer  # type: ignore
    except Exception:  # noqa: BLE001
        if not _warned_unavailable:
            _warned_unavailable = True
            logger.info("FastTelethon 未安装，上传将回退到 Telethon 原生方式")
        return await client.upload_file(str(path))

    try:
        from telethon import helpers
        from telethon.tl.types import InputFile, InputFileBig
    except Exception:  # noqa: BLE001
        return await client.upload_file(str(path))

    uploader = None
    try:
        file_size = path.stat().st_size
        if file_size <= 0:
            return await client.upload_file(str(path))

        part_count_estimate = max(1, (file_size + part_size - 1) // part_size)
        size_connections = max(
            1,
            (file_size + CONNECTION_SIZE_STEP_BYTES - 1) // CONNECTION_SIZE_STEP_BYTES,
        )
        connection_count = max(
            1,
            min(
                requested_connections,
                size_connections,
                part_count_estimate,
                MAX_CONNECTIONS,
            ),
        )
        if connection_count <= 1:
            return await client.upload_file(str(path))

        file_id = helpers.generate_random_long()
        uploader = ParallelTransferrer(client)
        part_size_bytes, part_count, is_large = await _init_upload_senders(
            uploader,
            file_id=file_id,
            file_size=file_size,
            part_size=part_size,
            connection_count=connection_count,
        )

        try:
            uploaded = 0
            md5 = hashlib.md5()
            with path.open("rb") as handle:
                while True:
                    chunk = handle.read(part_size_bytes)
                    if not chunk:
                        break
                    await uploader.upload(chunk)
                    uploaded += len(chunk)
                    if not is_large:
                        md5.update(chunk)
                    if progress_callback is not None:
                        try:
                            progress_callback(uploaded, file_size)
                        except Exception:  # noqa: BLE001
                            pass

            await _wait_upload_senders_finished(uploader.senders or [])
        except BaseException:
            await _cancel_upload_tasks(uploader.senders or [])
            try:
                await _disconnect_upload_senders(uploader.senders or [])
            except asyncio.CancelledError:
                pass
            raise
        else:
            await _disconnect_upload_senders(uploader.senders or [])

        if is_large:
            return InputFileBig(file_id, part_count, path.name)
        return InputFile(file_id, part_count, path.name, md5.hexdigest())
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        if not _warned_failed:
            _warned_failed = True
            logger.warning("FastTelethon 上传失败，已自动降级到 Telethon 原生方式: %s", exc)
        return await client.upload_file(str(path))
