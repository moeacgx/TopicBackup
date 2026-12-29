import asyncio
import copy
import logging
import mimetypes
import os
import shutil
import stat
import tempfile
import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:
    fcntl = None

from telethon.errors import ChatAdminRequiredError, ChatWriteForbiddenError, FloodWaitError, RPCError
from telethon.tl.custom.message import Message
from telethon.tl.types import (
    DocumentAttributeVideo, InputMediaUploadedDocument, InputMediaUploadedPhoto,
    MessageMediaContact, MessageMediaGeo, MessageMediaPoll, MessageMediaVenue, MessageMediaWebPage,
)

from app.db import Database
from app.services.channel_service import is_channel_permission_error
from app.services.clone_runtime_settings import CloneRuntimeSettings, CloneSettingsService
from app.services.fast_telethon_transfer import fast_upload_file
from app.services.media_md5_mutator import mutate_media_file_md5
from app.services.telegram_accounts import TelegramAccounts
from app.services.telegram_manager import TelegramManager

logger = logging.getLogger(__name__)

TEMP_DIR_PREFIX = "tg_clone_"
OWNER_MARKER_NAME = ".topicbackup_clone"
OWNER_MARKER_CONTENT = b"topicbackup-clone-temp-v1\n"
# 仅回收长时间未更新的本程序临时目录。
DEFAULT_TEMP_CLEANUP_HOURS = 24
STALE_TEMP_DIR_AGE_SECONDS = DEFAULT_TEMP_CLEANUP_HOURS * 60 * 60
TEMP_CLEANUP_INTERVAL_SECONDS = 60 * 60
# MD5 改写与大流量下载重传使用独立上限，避免占满内存和磁盘。
MAX_CONCURRENT_MUTATIONS = 1
MAX_CONCURRENT_DOWNLOAD_TRANSFERS = 2
MAX_TRACKED_ALBUM_GROUPS = 256

# 这类消息由 Telethon 从字段重建，下载会丢失结构或把联系人变成附件。
NON_FILE_MEDIA = (MessageMediaContact, MessageMediaGeo, MessageMediaPoll, MessageMediaVenue, MessageMediaWebPage)


def _has_downloadable_media(message: Message) -> bool:
    media = getattr(message, "media", None)
    return bool(media) and not isinstance(media, NON_FILE_MEDIA)


def _history_failure_reason(error: Exception | None) -> str:
    """面板和通知只展示诊断信息，不带消息正文、媒体对象或临时文件路径。"""
    if error is None:
        return "未收到发送成功结果"
    name = type(error).__name__
    if isinstance(error, FloodWaitError):
        return f"Telegram 限流，需等待 {error.seconds} 秒（{name}）"
    if is_channel_permission_error(error):
        return f"请核对登录用户的频道访问和发帖权限（{name}）"
    if isinstance(error, TimeoutError):
        return f"Telegram 请求超时（{name}）"
    if isinstance(error, ConnectionError):
        return f"Telegram 连接中断（{name}）"
    if isinstance(error, RPCError):
        detail = str(error).partition("\n")[0][:180]
        return f"{name}：{detail}"
    if isinstance(error, OSError) and error.strerror:
        return f"{name}：{error.strerror}"
    if "could not find the input entity" in str(error).lower():
        return "登录用户找不到目标频道，请确认已加入频道并可访问"
    if str(error).startswith("下载媒体失败:"):
        return "媒体下载失败，未取得文件"
    return f"{name}，请查看对应消息的克隆日志"


class DynamicConcurrencyLimiter:
    """运行时可调并发的异步限流器；已运行任务自然结束，等待者按共享上限被唤醒。"""

    def __init__(self, initial_limit: int):
        self._limit = max(1, int(initial_limit))
        self._active = 0
        self._condition: asyncio.Condition | None = None
        self._condition_loop: asyncio.AbstractEventLoop | None = None

    def _get_condition(self) -> asyncio.Condition:
        loop = asyncio.get_running_loop()
        if self._condition is None or self._condition_loop is not loop:
            self._condition = asyncio.Condition()
            self._condition_loop = loop
        return self._condition

    async def set_limit(self, limit: int) -> None:
        condition = self._get_condition()
        desired = max(1, int(limit))
        async with condition:
            if desired != self._limit:
                self._limit = desired
                condition.notify_all()

    async def acquire(self) -> None:
        condition = self._get_condition()
        async with condition:
            await condition.wait_for(lambda: self._active < self._limit)
            self._active += 1

    async def release(self) -> None:
        condition = self._get_condition()
        async with condition:
            self._active = max(0, self._active - 1)
            condition.notify_all()

    @asynccontextmanager
    async def slot(self):
        await self.acquire()
        try:
            yield
        finally:
            await self.release()


class CloneTempDir:
    """持有归属锁的临时目录，清理时先释放锁再删除目录。"""

    def __init__(self, temp_dir: tempfile.TemporaryDirectory, lock_handle: Any | None = None):
        self._temp_dir = temp_dir
        self.name = temp_dir.name
        self._lock_handle = lock_handle

    def cleanup(self) -> None:
        if self._lock_handle is not None:
            try:
                self._lock_handle.close()
            except OSError:
                pass
            self._lock_handle = None
        self._temp_dir.cleanup()


@dataclass(slots=True)
class PreparedMediaItem:
    message: Message
    file_path: str
    thumb_path: str | None
    mime_type: str | None
    attributes: list[Any]
    is_photo: bool
    supports_streaming: bool
    caption: str | None
    caption_entities: list[Any] | None


@dataclass(slots=True)
class HistoryCloneUnit:
    messages: list[Message]
    checkpoint_message_id: int
    total_count: int
    skipped_count: int
    runtime_settings: CloneRuntimeSettings
    prepared_media_items: list[PreparedMediaItem] = field(default_factory=list)
    temp_dir_obj: Any | None = None
    needs_prefetch_download: bool = False

    @property
    def cloneable_count(self) -> int:
        return len(self.messages)


class CloneService:
    def __init__(
        self,
        telegram: TelegramManager,
        db: Database,
        settings_service: CloneSettingsService | None = None,
        download_temp_dir: str | None = None,
        accounts: TelegramAccounts | None = None,
    ):
        self.telegram = telegram
        self.accounts = accounts
        self.db = db
        self.settings_service = settings_service or CloneSettingsService(db)
        self.download_temp_dir = str(download_temp_dir or "").strip() or None
        self._mutation_limiter = DynamicConcurrencyLimiter(MAX_CONCURRENT_MUTATIONS)
        self._transfer_limiter = DynamicConcurrencyLimiter(MAX_CONCURRENT_DOWNLOAD_TRANSFERS)
        self._history_download_limit = CloneSettingsService.DEFAULT_DOWNLOAD_GROUP_CONCURRENCY
        self._history_limit_event = asyncio.Event()
        self._runtime_limits_initialized = False
        add_listener = getattr(self.settings_service, "add_update_listener", None)
        if callable(add_listener):
            add_listener(self.apply_runtime_settings)
        self._last_temp_cleanup_at: float | None = None

    async def apply_runtime_settings(self, runtime: CloneRuntimeSettings) -> None:
        self._runtime_limits_initialized = True
        history_limit = max(1, int(runtime.download_group_concurrency))
        if history_limit != self._history_download_limit:
            self._history_download_limit = history_limit
            self._history_limit_event.set()
        await self._mutation_limiter.set_limit(runtime.md5_mutation_concurrency)
        await self._transfer_limiter.set_limit(runtime.realtime_retransfer_concurrency)

    async def refresh_runtime_limits(self) -> None:
        runtime = await self.settings_service.get_settings()
        await self.apply_runtime_settings(runtime)

    def _create_temp_dir(self) -> CloneTempDir:
        base_dir = self.download_temp_dir
        if base_dir:
            Path(base_dir).mkdir(parents=True, exist_ok=True)
        temp_dir_obj = tempfile.TemporaryDirectory(prefix=TEMP_DIR_PREFIX, dir=base_dir)
        lock_handle = None
        if fcntl is not None:
            marker_path = Path(temp_dir_obj.name) / OWNER_MARKER_NAME
            handle = None
            try:
                handle = marker_path.open("wb")
                handle.write(OWNER_MARKER_CONTENT)
                handle.flush()
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                lock_handle = handle
            except OSError as exc:
                logger.warning("创建克隆临时目录归属标记失败: path=%s reason=%s", marker_path, exc)
                if handle is not None:
                    try:
                        handle.close()
                    except OSError:
                        pass
                try:
                    marker_path.unlink(missing_ok=True)
                except OSError:
                    pass
        return CloneTempDir(temp_dir_obj, lock_handle)

    def _cleanup_stale_temp_dirs(
        self,
        stale_hours: float = DEFAULT_TEMP_CLEANUP_HOURS,
    ) -> None:
        """只清理带归属标记、已过期且未被活动任务占用的本程序临时目录。"""
        if fcntl is None:
            return
        base_dir = self.download_temp_dir
        if not base_dir:
            return

        root = Path(base_dir)
        try:
            if root.is_symlink() or not root.is_dir():
                return
            resolved_root = root.resolve()
            if resolved_root == Path(tempfile.gettempdir()).resolve():
                return
            if resolved_root == Path(resolved_root.anchor):
                return

            cutoff = time.time() - max(1.0, float(stale_hours)) * 60 * 60
            with os.scandir(resolved_root) as entries:
                for entry in entries:
                    if not entry.name.startswith(TEMP_DIR_PREFIX):
                        continue
                    try:
                        if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                            continue
                        entry_stat = entry.stat(follow_symlinks=False)
                        if not stat.S_ISDIR(entry_stat.st_mode) or entry_stat.st_mtime > cutoff:
                            continue
                        entry_path = Path(entry.path)
                        marker_path = entry_path / OWNER_MARKER_NAME
                        if marker_path.is_symlink() or not marker_path.is_file():
                            continue
                        if marker_path.read_bytes() != OWNER_MARKER_CONTENT:
                            continue
                        lock_handle = None
                        try:
                            lock_handle = marker_path.open("r+b")
                            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                            if entry.stat(follow_symlinks=False).st_mtime > cutoff:
                                continue
                            shutil.rmtree(entry_path)
                            logger.info("已清理过期克隆临时目录: %s", entry.path)
                        except OSError:
                            continue
                        finally:
                            if lock_handle is not None:
                                lock_handle.close()
                    except OSError as exc:
                        logger.warning("清理过期克隆临时目录失败: path=%s reason=%s", entry.path, exc)
        except OSError as exc:
            logger.warning("扫描克隆临时目录失败: path=%s reason=%s", root, exc)

    async def cleanup_stale_temp_dirs_if_due(self) -> None:
        if fcntl is None or not self.download_temp_dir:
            return
        now = time.monotonic()
        if (
            self._last_temp_cleanup_at is not None
            and now - self._last_temp_cleanup_at < TEMP_CLEANUP_INTERVAL_SECONDS
        ):
            return
        self._last_temp_cleanup_at = now
        runtime_settings = await self.settings_service.get_settings()
        await asyncio.to_thread(
            self._cleanup_stale_temp_dirs,
            runtime_settings.temp_cleanup_hours,
        )

    @staticmethod
    def extract_topic_id(message: Message) -> int | None:
        reply_to = getattr(message, "reply_to", None)
        if not reply_to:
            return None

        topic_id = getattr(reply_to, "reply_to_top_id", None)
        if topic_id:
            return int(topic_id)

        if getattr(reply_to, "forum_topic", False):
            fallback = getattr(reply_to, "reply_to_msg_id", None)
            if fallback:
                return int(fallback)

        return None

    @classmethod
    def in_topic(cls, message: Message, topic_id: int) -> bool:
        msg_topic_id = cls.extract_topic_id(message)
        if msg_topic_id is None and int(getattr(message, "id", 0)) == int(topic_id):
            return True
        return int(msg_topic_id or 0) == int(topic_id)

    @staticmethod
    def is_cloneable(message: Message) -> bool:
        if hasattr(message, "action") and message.action:
            return False
        if getattr(message, "deleted", False):
            return False
        if getattr(message, "media", None):
            return True
        text = getattr(message, "message", None) or getattr(message, "text", None)
        return bool(text and str(text).strip())

    async def _load_runtime_settings(self, source_group_id: int | None = None) -> CloneRuntimeSettings:
        runtime = await self.settings_service.get_effective_settings(source_group_id)
        if not self._runtime_limits_initialized:
            await self.apply_runtime_settings(runtime)
        return runtime

    def _publisher(self, target_channel: int) -> TelegramManager:
        return self.accounts.publisher(target_channel) if self.accounts else self.telegram

    async def _sending_client(self, target_channel: int):
        if self.accounts and target_channel in self.accounts.channels:
            return await self.accounts.publishing_client(target_channel)
        return self.telegram.user_client

    async def _forward_ids_no_reference(
        self,
        source_chat_id: int,
        target_channel: int,
        message_ids: list[int],
        on_error: Callable[[Exception], None] | None = None,
    ) -> bool:
        # 只有源群会话能直接转发。其他发布号按原文和本地下载的媒体重新发布。
        if not message_ids or self._publisher(target_channel) is not self.telegram:
            return False

        for _ in range(2):
            try:
                client = await self._sending_client(target_channel)
                await client.forward_messages(
                    entity=target_channel,
                    messages=message_ids,
                    from_peer=source_chat_id,
                    drop_author=True,
                )
                logger.info(
                    "无引用转发成功: source=%s target=%s ids=%s",
                    source_chat_id,
                    target_channel,
                    message_ids,
                )
                return True
            except FloodWaitError as flood:
                logger.warning(
                    "无引用转发触发 FloodWait: source=%s target=%s ids=%s wait=%ss",
                    source_chat_id,
                    target_channel,
                    message_ids,
                    int(flood.seconds),
                )
                await asyncio.sleep(int(flood.seconds) + 1)
            except Exception as exc:
                if on_error is not None:
                    on_error(exc)
                logger.warning(
                    "无引用转发失败，将回退复制: source=%s target=%s ids=%s reason=%s",
                    source_chat_id,
                    target_channel,
                    message_ids,
                    str(exc),
                )
                return False
        return False

    async def _send_text_message(
        self,
        message: Message,
        target_channel: int,
        on_error: Callable[[Exception], None] | None = None,
    ) -> bool:
        message_id = int(getattr(message, "id", 0) or 0)
        text = getattr(message, "message", None) or getattr(message, "text", None)
        entities = getattr(message, "entities", None)
        if not text:
            return False

        for attempt in range(2):
            try:
                client = await self._sending_client(target_channel)
                await client.send_message(
                    entity=target_channel,
                    message=text,
                    formatting_entities=entities,
                )
                logger.info("文本复制成功: msg_id=%s target=%s", message_id, target_channel)
                return True
            except FloodWaitError as flood:
                logger.warning(
                    "文本复制触发 FloodWait: msg_id=%s target=%s wait=%ss",
                    message_id,
                    target_channel,
                    int(flood.seconds),
                )
                if attempt == 1 and on_error is not None:
                    on_error(flood)
                await asyncio.sleep(int(flood.seconds) + 1)
            except Exception as exc:
                if on_error is not None:
                    on_error(exc)
                logger.warning("文本复制失败: msg_id=%s target=%s reason=%s", message_id, target_channel, str(exc))
                return False
        return False

    async def _copy_single_message(
        self,
        message: Message,
        target_channel: int,
        runtime_settings: CloneRuntimeSettings,
        on_error: Callable[[Exception], None] | None = None,
    ) -> bool:
        if not self.is_cloneable(message):
            return False

        if getattr(message, "media", None):
            if isinstance(message.media, MessageMediaWebPage):
                return await self._send_text_message(message, target_channel, on_error=on_error)
            cross_account = self._publisher(target_channel) is not self.telegram
            if (runtime_settings.md5_mutation_enabled or cross_account) and _has_downloadable_media(message):
                return await self._copy_media_messages_by_download(
                    messages=[message],
                    target_channel=target_channel,
                    runtime_settings=runtime_settings,
                    on_error=on_error,
                )
            return await self._copy_single_message_with_direct_fallback(
                message=message,
                target_channel=target_channel,
                runtime_settings=runtime_settings,
                on_error=on_error,
            )

        return await self._send_text_message(message, target_channel, on_error=on_error)

    async def _copy_single_message_with_direct_fallback(
        self,
        message: Message,
        target_channel: int,
        runtime_settings: CloneRuntimeSettings,
        on_error: Callable[[Exception], None] | None = None,
    ) -> bool:
        message_id = int(getattr(message, "id", 0) or 0)
        caption = (getattr(message, "message", None) or getattr(message, "text", None)) or None
        caption_entities = getattr(message, "entities", None) if caption else None

        for attempt in range(2):
            try:
                try:
                    client = await self._sending_client(target_channel)
                    await client.send_file(
                        entity=target_channel,
                        file=getattr(message, "media", None),
                        caption=caption,
                        formatting_entities=caption_entities,
                    )
                    logger.info("媒体复制成功(直传媒体对象): msg_id=%s target=%s", message_id, target_channel)
                    return True
                except (FloodWaitError, ChatAdminRequiredError, ChatWriteForbiddenError):
                    # 限流或明确缺少发帖权限时，下载重传也无法解决问题。
                    raise
                except Exception as direct_send_exc:
                    if not _has_downloadable_media(message):
                        raise
                    logger.warning(
                        "直传媒体对象失败，改为下载重传: msg_id=%s target=%s reason=%s",
                        message_id,
                        target_channel,
                        str(direct_send_exc),
                    )
                    fallback_settings = replace(runtime_settings, md5_mutation_enabled=False)
                    return await self._copy_media_messages_by_download(
                        messages=[message],
                        target_channel=target_channel,
                        runtime_settings=fallback_settings,
                        on_error=on_error,
                    )
            except FloodWaitError as flood:
                logger.warning(
                    "复制发送触发 FloodWait: msg_id=%s target=%s wait=%ss",
                    message_id,
                    target_channel,
                    int(flood.seconds),
                )
                if attempt == 1 and on_error is not None:
                    on_error(flood)
                await asyncio.sleep(int(flood.seconds) + 1)
            except Exception as exc:
                if on_error is not None:
                    on_error(exc)
                logger.warning("复制发送失败: msg_id=%s target=%s reason=%s", message_id, target_channel, str(exc))
                return False
        return False

    async def clone_message_no_reference(
        self,
        message: Message,
        target_channel: int,
        source_chat_id: int | None = None,
        raise_on_send_error: bool = False,
        source_group_id: int | None = None,
    ) -> bool:
        if not self.is_cloneable(message):
            return False

        runtime_settings = await self._load_runtime_settings(source_group_id)
        source_id = int(source_chat_id or getattr(message, "chat_id", 0) or 0)
        send_error: Exception | None = None

        def capture_error(exc: Exception) -> None:
            nonlocal send_error
            send_error = exc

        if source_id and not runtime_settings.md5_mutation_enabled:
            forwarded = await self._forward_ids_no_reference(
                source_chat_id=source_id,
                target_channel=target_channel,
                message_ids=[int(message.id)],
                on_error=capture_error,
            )
            if forwarded:
                return True

        copied = await self._copy_single_message(
            message,
            target_channel,
            runtime_settings=runtime_settings,
            on_error=capture_error,
        )
        if copied:
            return True

        if raise_on_send_error and send_error is not None:
            raise send_error
        return False

    async def _collect_media_group_messages(
        self,
        source_chat_id: int,
        topic_id: int,
        reference_message: Message,
        lower_bound_id: int | None = None,
        upper_bound_id: int | None = None,
        search_window: int = 80,
    ) -> list[Message]:
        grouped_id = getattr(reference_message, "grouped_id", None)
        if not grouped_id:
            return [reference_message]
        if not self.in_topic(reference_message, topic_id):
            return []

        min_id = max(0, int(reference_message.id) - search_window)
        max_id = int(reference_message.id) + search_window
        if lower_bound_id is not None:
            min_id = max(min_id, int(lower_bound_id) - 1)
        if upper_bound_id is not None:
            max_id = min(max_id, int(upper_bound_id) + 1)
        collected: dict[int, Message] = {int(reference_message.id): reference_message}
        try:
            async for msg in self.telegram.user_client.iter_messages(
                source_chat_id,
                min_id=min_id,
                max_id=max_id,
                limit=search_window * 4,
            ):
                if getattr(msg, "grouped_id", None) != grouped_id:
                    continue
                collected[int(msg.id)] = msg
        except Exception as exc:
            logger.warning(
                "收集相册消息失败，使用已收集结果继续: source=%s grouped_id=%s ref_msg_id=%s reason=%s",
                source_chat_id,
                int(grouped_id),
                int(reference_message.id),
                str(exc),
            )

        if len(collected) <= 1:
            try:
                scanned = 0
                found_any = False
                fallback_kwargs: dict[str, Any] = {"limit": 1200}
                if lower_bound_id is not None:
                    fallback_kwargs["min_id"] = max(0, int(lower_bound_id) - 1)
                if upper_bound_id is not None:
                    fallback_kwargs["max_id"] = int(upper_bound_id) + 1
                async for msg in self.telegram.user_client.iter_messages(
                    source_chat_id,
                    **fallback_kwargs,
                ):
                    scanned += 1
                    if getattr(msg, "grouped_id", None) != grouped_id:
                        if found_any and scanned >= 200:
                            break
                        continue
                    found_any = True
                    collected[int(msg.id)] = msg
            except Exception as exc:
                logger.warning("扩大范围收集相册失败: source=%s grouped_id=%s reason=%s", source_chat_id, int(grouped_id), str(exc))

        filtered: list[Message] = []
        for msg in collected.values():
            msg_id = int(msg.id)
            if lower_bound_id is not None and msg_id < int(lower_bound_id):
                continue
            if upper_bound_id is not None and msg_id > int(upper_bound_id):
                continue
            if not self.in_topic(msg, topic_id):
                continue
            filtered.append(msg)
        return sorted(filtered, key=lambda x: int(x.id))

    async def _clone_media_group_no_reference(
        self,
        messages: list[Message],
        source_chat_id: int,
        target_channel: int,
        runtime_settings: CloneRuntimeSettings,
        on_error: Callable[[Exception], None],
    ) -> int:
        if not messages:
            return 0

        if runtime_settings.md5_mutation_enabled or self._publisher(target_channel) is not self.telegram:
            ok = await self._copy_media_messages_by_download(
                messages=messages,
                target_channel=target_channel,
                runtime_settings=runtime_settings,
                on_error=on_error,
            )
            return len(messages) if ok else 0

        ids = [int(msg.id) for msg in messages]
        forwarded = await self._forward_ids_no_reference(
            source_chat_id=source_chat_id,
            target_channel=target_channel,
            message_ids=ids,
        )
        if forwarded:
            logger.info(
                "相册无引用整组转发成功: source=%s target=%s count=%s grouped_ids=%s",
                source_chat_id,
                target_channel,
                len(messages),
                sorted({int(getattr(m, 'grouped_id', 0) or 0) for m in messages}),
            )
            return len(messages)

        logger.warning("相册整组转发失败，改为逐条处理: source=%s target=%s ids=%s", source_chat_id, target_channel, ids)
        success = 0
        for msg in messages:
            single_forwarded = await self._forward_ids_no_reference(
                source_chat_id=source_chat_id,
                target_channel=target_channel,
                message_ids=[int(msg.id)],
            )
            if single_forwarded:
                success += 1
                await asyncio.sleep(0.03)
                continue

            ok = await self._copy_single_message(msg, target_channel, runtime_settings, on_error=on_error)
            if ok:
                success += 1
            await asyncio.sleep(0.03)
        logger.info("相册逐条处理完成: source=%s target=%s success=%s total=%s", source_chat_id, target_channel, success, len(messages))
        return success

    async def _iter_history_units(
        self,
        source_chat_id: int,
        topic_id: int,
        effective_start_message_id: int,
        source_group_id: int | None = None,
        end_message_id: int | None = None,
    ):
        recent_groups: OrderedDict[int, None] = OrderedDict()
        upper_bound_id = int(end_message_id) if end_message_id and int(end_message_id) > 0 else None
        lower_bound_id = int(effective_start_message_id) + 1
        iter_kwargs: dict[str, Any] = {
            "reverse": True,
            "min_id": effective_start_message_id,
        }
        if upper_bound_id is not None:
            iter_kwargs["max_id"] = upper_bound_id + 1
        messages_iter = self.telegram.user_client.iter_messages(
            source_chat_id,
            **iter_kwargs,
        )
        try:
            async for message in messages_iter:
                current_message_id = int(getattr(message, "id", 0) or 0)
                if current_message_id <= int(effective_start_message_id):
                    continue
                if upper_bound_id is not None and current_message_id > upper_bound_id:
                    break
                if not self.in_topic(message, topic_id):
                    continue

                runtime_settings = await self._load_runtime_settings(source_group_id)
                grouped_id = getattr(message, "grouped_id", None)
                if grouped_id:
                    grouped_id = int(grouped_id)
                    if grouped_id in recent_groups:
                        continue
                    recent_groups[grouped_id] = None
                    if len(recent_groups) > MAX_TRACKED_ALBUM_GROUPS:
                        recent_groups.popitem(last=False)

                    group_messages = await self._collect_media_group_messages(
                        source_chat_id=source_chat_id,
                        topic_id=topic_id,
                        reference_message=message,
                        lower_bound_id=lower_bound_id,
                        upper_bound_id=upper_bound_id,
                    )
                    if not group_messages:
                        raise RuntimeError(
                            f"相册消息收集失败: source={source_chat_id} topic={topic_id} grouped_id={grouped_id} ref_msg_id={current_message_id}"
                        )

                    cloneable_messages = [m for m in group_messages if self.is_cloneable(m)]
                    yield HistoryCloneUnit(
                        messages=cloneable_messages,
                        checkpoint_message_id=max(int(m.id) for m in group_messages),
                        total_count=len(group_messages),
                        skipped_count=len(group_messages) - len(cloneable_messages),
                        runtime_settings=runtime_settings,
                        needs_prefetch_download=runtime_settings.md5_mutation_enabled and any(
                            _has_downloadable_media(item) for item in cloneable_messages
                        ),
                    )
                else:
                    cloneable_messages = [message] if self.is_cloneable(message) else []
                    yield HistoryCloneUnit(
                        messages=cloneable_messages,
                        checkpoint_message_id=current_message_id,
                        total_count=1,
                        skipped_count=0 if cloneable_messages else 1,
                        runtime_settings=runtime_settings,
                        needs_prefetch_download=runtime_settings.md5_mutation_enabled and _has_downloadable_media(message),
                    )
        finally:
            aclose_messages = getattr(messages_iter, "aclose", None)
            if callable(aclose_messages):
                try:
                    await aclose_messages()
                except Exception:
                    pass

    async def _prepare_history_unit(self, unit: HistoryCloneUnit) -> HistoryCloneUnit:
        if not unit.needs_prefetch_download or not unit.messages:
            return unit

        temp_dir_obj = self._create_temp_dir()
        unit.temp_dir_obj = temp_dir_obj
        try:
            for index, message in enumerate(unit.messages):
                if not _has_downloadable_media(message):
                    continue
                prepared_item = await self._download_media_item(
                    message=message,
                    temp_root=temp_dir_obj.name,
                    item_index=index,
                    runtime_settings=unit.runtime_settings,
                )
                unit.prepared_media_items.append(prepared_item)
            return unit
        except BaseException:
            temp_dir_obj.cleanup()
            unit.temp_dir_obj = None
            raise

    async def _mutate_media_file(
        self,
        file_path: str,
        mime_type: str | None,
        work_dir: str,
    ) -> str:
        async with self._mutation_limiter.slot():
            loop = asyncio.get_running_loop()
            future = loop.run_in_executor(
                None,
                mutate_media_file_md5,
                file_path,
                mime_type,
                work_dir,
            )
            try:
                return await asyncio.shield(future)
            except asyncio.CancelledError:
                # 取消时等待处理线程（含 ffmpeg 子进程）结束后再交给上层清理目录。
                await asyncio.gather(future, return_exceptions=True)
                raise

    async def _download_media_item(
        self,
        message: Message,
        temp_root: str,
        item_index: int,
        runtime_settings: CloneRuntimeSettings,
    ) -> PreparedMediaItem:
        item_dir = Path(temp_root) / f"item_{item_index + 1}_{int(getattr(message, 'id', 0) or 0)}"
        item_dir.mkdir(parents=True, exist_ok=True)
        is_photo = self._is_photo_message(message)

        file_path = await self.telegram.user_client.download_media(message, file=str(item_dir))
        if not file_path:
            raise RuntimeError(f"下载媒体失败: msg_id={int(getattr(message, 'id', 0) or 0)}")
        file_path = str(file_path)

        thumb_path: str | None = None
        if not is_photo:
            try:
                downloaded_thumb = await self.telegram.user_client.download_media(
                    message,
                    file=str(item_dir),
                    thumb=-1,
                )
                if downloaded_thumb and str(downloaded_thumb) != file_path:
                    thumb_path = str(downloaded_thumb)
            except Exception:
                thumb_path = None

        document = getattr(getattr(message, "media", None), "document", None)
        mime_type = str(getattr(document, "mime_type", "") or "").strip() or None
        if mime_type is None:
            mime_type = mimetypes.guess_type(file_path)[0]
        if runtime_settings.md5_mutation_enabled:
            mutated_path = await self._mutate_media_file(
                file_path,
                mime_type,
                str(item_dir),
            )
            if mutated_path != file_path:
                try:
                    Path(file_path).unlink(missing_ok=True)
                except OSError as exc:
                    logger.warning("删除已改写媒体原件失败: path=%s reason=%s", file_path, exc)
            file_path = mutated_path

        return PreparedMediaItem(
            message=message,
            file_path=file_path,
            thumb_path=thumb_path,
            mime_type=mime_type,
            attributes=self._clone_document_attributes(document),
            is_photo=is_photo,
            supports_streaming=bool(getattr(message, "video", False)),
            caption=(getattr(message, "message", None) or getattr(message, "text", None)) or None,
            caption_entities=getattr(message, "entities", None),
        )

    @staticmethod
    def _clone_document_attributes(document: Any) -> list[Any]:
        if not document or not getattr(document, "attributes", None):
            return []
        return [copy.copy(attr) for attr in list(document.attributes)]

    @staticmethod
    def _is_photo_message(message: Message) -> bool:
        if getattr(message, "photo", None):
            return True
        media = getattr(message, "media", None)
        return bool(getattr(media, "photo", None))

    async def _copy_media_messages_by_download(
        self,
        messages: list[Message],
        target_channel: int,
        runtime_settings: CloneRuntimeSettings,
        on_error: Callable[[Exception], None] | None = None,
    ) -> bool:
        async with self._transfer_limiter.slot():
            temp_dir_obj = self._create_temp_dir()
            try:
                prepared_items: list[PreparedMediaItem] = []
                for index, message in enumerate(messages):
                    prepared_items.append(
                        await self._download_media_item(
                            message=message,
                            temp_root=temp_dir_obj.name,
                            item_index=index,
                            runtime_settings=runtime_settings,
                        )
                    )
                return await self._send_prepared_media_items(
                    prepared_items=prepared_items,
                    target_channel=target_channel,
                    upload_connections=runtime_settings.upload_connections,
                    on_error=on_error,
                )
            except Exception as exc:
                if on_error is not None:
                    on_error(exc)
                logger.warning(
                    "下载上传失败: msg_ids=%s target=%s reason=%s",
                    [int(getattr(message, 'id', 0) or 0) for message in messages],
                    target_channel,
                    str(exc),
                )
                return False
            finally:
                temp_dir_obj.cleanup()

    async def _send_prepared_media_items(
        self,
        prepared_items: list[PreparedMediaItem],
        target_channel: int,
        upload_connections: int | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> bool:
        if not prepared_items:
            return False

        message_ids = [int(getattr(item.message, "id", 0) or 0) for item in prepared_items]
        for attempt in range(2):
            try:
                client = await self._sending_client(target_channel)
                media_inputs = []
                for item in prepared_items:
                    media_inputs.append(
                        await self._build_input_media(item, upload_connections, client=client)
                    )

                if len(media_inputs) == 1:
                    item = prepared_items[0]
                    await client.send_file(
                        entity=target_channel,
                        file=media_inputs[0],
                        caption=item.caption,
                        formatting_entities=item.caption_entities,
                    )
                else:
                    await client.send_file(
                        entity=target_channel,
                        file=media_inputs,
                        caption=[item.caption or "" for item in prepared_items],
                        formatting_entities=[item.caption_entities or [] for item in prepared_items],
                    )
                logger.info(
                    "媒体复制成功(下载重传): ids=%s target=%s count=%s",
                    message_ids,
                    target_channel,
                    len(prepared_items),
                )
                return True
            except FloodWaitError as flood:
                logger.warning(
                    "下载上传触发 FloodWait: ids=%s target=%s wait=%ss",
                    message_ids,
                    target_channel,
                    int(flood.seconds),
                )
                if attempt == 1 and on_error is not None:
                    on_error(flood)
                await asyncio.sleep(int(flood.seconds) + 1)
            except Exception as exc:
                if on_error is not None:
                    on_error(exc)
                logger.warning("下载上传发送失败: ids=%s target=%s reason=%s", message_ids, target_channel, str(exc))
                return False
        return False

    async def _build_input_media(
        self,
        item: PreparedMediaItem,
        upload_connections: int | None = None,
        *,
        client,
    ):
        uploaded_file = await fast_upload_file(
            client,
            item.file_path,
            connections=upload_connections,
        )
        if item.is_photo:
            return InputMediaUploadedPhoto(file=uploaded_file)

        thumb_uploaded = None
        if item.thumb_path:
            thumb_uploaded = await client.upload_file(item.thumb_path)

        attributes = self._normalize_document_attributes(item.attributes, item.supports_streaming)
        mime_type = item.mime_type or mimetypes.guess_type(item.file_path)[0] or "application/octet-stream"
        return InputMediaUploadedDocument(
            file=uploaded_file,
            thumb=thumb_uploaded,
            mime_type=mime_type,
            attributes=attributes,
        )

    @staticmethod
    def _normalize_document_attributes(attributes: list[Any], supports_streaming: bool) -> list[Any]:
        normalized: list[Any] = [copy.copy(attr) for attr in attributes]
        if supports_streaming:
            for attr in normalized:
                if isinstance(attr, DocumentAttributeVideo):
                    attr.supports_streaming = True
        return normalized

    async def _consume_history_unit(
        self,
        unit: HistoryCloneUnit,
        source_chat_id: int,
        target_channel: int,
        on_error: Callable[[Exception], None],
    ) -> int:
        try:
            if not unit.messages:
                return 0

            if unit.prepared_media_items:
                ok = await self._send_prepared_media_items(
                    prepared_items=unit.prepared_media_items,
                    target_channel=target_channel,
                    upload_connections=unit.runtime_settings.upload_connections,
                    on_error=on_error,
                )
            elif len(unit.messages) > 1:
                ok_count = await self._clone_media_group_no_reference(
                    messages=unit.messages,
                    source_chat_id=source_chat_id,
                    target_channel=target_channel,
                    runtime_settings=unit.runtime_settings,
                    on_error=on_error,
                )
                return ok_count
            else:
                ok = await self._copy_single_message(
                    unit.messages[0],
                    target_channel,
                    runtime_settings=unit.runtime_settings,
                    on_error=on_error,
                )

            return len(unit.messages) if ok else 0
        finally:
            if unit.temp_dir_obj is not None:
                unit.temp_dir_obj.cleanup()
                unit.temp_dir_obj = None

    async def clone_topic_history(
        self,
        source_chat_id: int,
        topic_id: int,
        target_channel: int,
        start_message_id: int | None = None,
        end_message_id: int | None = None,
        progress_hook: Callable[[int], Awaitable[None]] | None = None,
        should_stop: Callable[[], Awaitable[bool]] | None = None,
        source_group_id: int | None = None,
        checkpoint_every_unit: bool = False,
    ) -> dict[str, Any]:
        total = 0
        cloned = 0
        skipped = 0
        requested_start_message_id = int(start_message_id or 0)
        effective_start_message_id = max(requested_start_message_id, int(topic_id))
        effective_end_message_id = (
            int(end_message_id)
            if end_message_id is not None and int(end_message_id) > 0
            else None
        )
        checkpoint_message_id = effective_start_message_id
        pending_checkpoint_count = 0
        processed_units = 0
        last_persisted_checkpoint_message_id: int | None = None
        pending_units: deque[HistoryCloneUnit] = deque()
        pending_tasks: deque[asyncio.Task[HistoryCloneUnit]] = deque()

        logger.info(
            "开始克隆话题历史: source=%s topic=%s target=%s request_start=%s effective_start=%s end=%s",
            source_chat_id,
            topic_id,
            target_channel,
            requested_start_message_id,
            effective_start_message_id,
            effective_end_message_id,
        )

        if (
            effective_end_message_id is not None
            and effective_start_message_id >= effective_end_message_id
        ):
            logger.info(
                "克隆话题历史范围为空: source=%s topic=%s effective_start=%s end=%s",
                source_chat_id,
                topic_id,
                effective_start_message_id,
                effective_end_message_id,
            )
            return {
                "total": 0,
                "cloned": 0,
                "skipped": 0,
                "started_min_id": effective_start_message_id,
                "last_cloned_message_id": requested_start_message_id,
            }

        async def finish_prepared_unit(prepared_unit: HistoryCloneUnit) -> None:
            nonlocal cloned, skipped, total, checkpoint_message_id, pending_checkpoint_count, processed_units, last_persisted_checkpoint_message_id
            total += prepared_unit.total_count
            skipped += prepared_unit.skipped_count
            errors: list[Exception] = []
            ok_count = await self._consume_history_unit(prepared_unit, source_chat_id, target_channel, errors.append)
            if ok_count != prepared_unit.cloneable_count:
                unit_type = "相册" if len(prepared_unit.messages) > 1 else "单条"
                cause = errors[0] if errors else None
                message_ids = ", ".join(str(message.id) for message in prepared_unit.messages)
                raise RuntimeError(
                    f"{unit_type}克隆失败：{_history_failure_reason(cause)}。"
                    f"源群 {source_chat_id}，话题 {topic_id}，消息 {message_ids}，"
                    f"目标频道 {target_channel}，成功 {ok_count}/{prepared_unit.cloneable_count}"
                ) from cause
            cloned += ok_count
            checkpoint_message_id = prepared_unit.checkpoint_message_id
            processed_units += 1

            if progress_hook:
                if checkpoint_every_unit:
                    await progress_hook(checkpoint_message_id)
                    last_persisted_checkpoint_message_id = checkpoint_message_id
                    pending_checkpoint_count = 0
                else:
                    pending_checkpoint_count += 1
                    if pending_checkpoint_count >= 5:
                        await progress_hook(checkpoint_message_id)
                        last_persisted_checkpoint_message_id = checkpoint_message_id
                        pending_checkpoint_count = 0

            if processed_units % 20 == 0:
                logger.info(
                    "克隆进度: source=%s topic=%s target=%s processed_units=%s cloned=%s skipped=%s checkpoint=%s",
                    source_chat_id,
                    topic_id,
                    target_channel,
                    processed_units,
                    cloned,
                    skipped,
                    checkpoint_message_id,
                )

        async def consume_next_pending() -> None:
            unit = pending_units.popleft()
            task = pending_tasks.popleft()
            try:
                prepared_unit = await task
            except BaseException:
                if unit.temp_dir_obj is not None:
                    unit.temp_dir_obj.cleanup()
                    unit.temp_dir_obj = None
                raise
            await finish_prepared_unit(prepared_unit)

        async def wait_for_download_capacity() -> None:
            while (
                pending_tasks
                and len(pending_tasks) >= self._history_download_limit
            ):
                if should_stop and await should_stop():
                    raise RuntimeError("任务已手动停止")
                first_task = pending_tasks[0]
                if first_task.done():
                    await consume_next_pending()
                    await asyncio.sleep(0.03)
                    continue
                self._history_limit_event.clear()
                if len(pending_tasks) < self._history_download_limit:
                    break
                event_waiter = asyncio.create_task(self._history_limit_event.wait())
                try:
                    await asyncio.wait(
                        {first_task, event_waiter},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                finally:
                    if not event_waiter.done():
                        event_waiter.cancel()
                    await asyncio.gather(event_waiter, return_exceptions=True)

        history_units_iter = self._iter_history_units(
            source_chat_id=source_chat_id,
            topic_id=topic_id,
            effective_start_message_id=effective_start_message_id,
            source_group_id=source_group_id,
            end_message_id=effective_end_message_id,
        )
        try:
            async for unit in history_units_iter:
                if should_stop and await should_stop():
                    raise RuntimeError("任务已手动停止")

                if not unit.needs_prefetch_download:
                    while pending_tasks:
                        if should_stop and await should_stop():
                            raise RuntimeError("任务已手动停止")
                        await consume_next_pending()
                        await asyncio.sleep(0.03)
                    if should_stop and await should_stop():
                        raise RuntimeError("任务已手动停止")
                    await finish_prepared_unit(unit)
                    await asyncio.sleep(0.03)
                    continue

                await wait_for_download_capacity()
                if should_stop and await should_stop():
                    raise RuntimeError("任务已手动停止")

                task = asyncio.create_task(self._prepare_history_unit(unit))
                pending_units.append(unit)
                pending_tasks.append(task)

            while pending_tasks:
                if should_stop and await should_stop():
                    raise RuntimeError("任务已手动停止")
                await consume_next_pending()
                await asyncio.sleep(0.03)
        except BaseException:
            if (
                progress_hook
                and processed_units > 0
                and checkpoint_message_id != last_persisted_checkpoint_message_id
            ):
                try:
                    await progress_hook(checkpoint_message_id)
                    last_persisted_checkpoint_message_id = checkpoint_message_id
                except Exception as hook_exc:
                    logger.warning(
                        "异常退出前保存克隆断点失败: source=%s topic=%s checkpoint=%s reason=%s",
                        source_chat_id,
                        topic_id,
                        checkpoint_message_id,
                        hook_exc,
                    )
            raise
        finally:
            try:
                aclose_history = getattr(history_units_iter, "aclose", None)
                if callable(aclose_history):
                    await aclose_history()
            except Exception:
                pass
            for task in pending_tasks:
                task.cancel()
            if pending_tasks:
                await asyncio.gather(*pending_tasks, return_exceptions=True)
            for unit in pending_units:
                if unit.temp_dir_obj is not None:
                    unit.temp_dir_obj.cleanup()
                    unit.temp_dir_obj = None

        if (
            progress_hook
            and checkpoint_message_id > 0
            and checkpoint_message_id != last_persisted_checkpoint_message_id
        ):
            await progress_hook(checkpoint_message_id)

        logger.info(
            "克隆话题历史完成: source=%s topic=%s target=%s total=%s cloned=%s skipped=%s checkpoint=%s",
            source_chat_id,
            topic_id,
            target_channel,
            total,
            cloned,
            skipped,
            checkpoint_message_id,
        )

        return {
            "total": total,
            "cloned": cloned,
            "skipped": skipped,
            "started_min_id": effective_start_message_id,
            "last_cloned_message_id": checkpoint_message_id,
        }
