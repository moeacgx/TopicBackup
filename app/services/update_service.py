import asyncio
import json
import logging
import os
import platform
import re
import shutil
import stat
import threading
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from urllib import error as url_error
from urllib import request as url_request

from app.config import Settings
from app.db import Database
from app.services.app_restart_service import AppRestartService
from app.services.notification_messages import update_available_notice
from app.services.telegram_manager import TelegramManager

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class GitHubReleaseAsset:
    name: str
    browser_download_url: str
    size: int


@dataclass(slots=True)
class GitHubReleaseInfo:
    tag_name: str
    html_url: str
    body: str
    published_at: str
    assets: list[GitHubReleaseAsset]


class UpdateService:
    IMAGE_ROLLBACK_MARKER = ".image_version"
    KEY_LAST_RELEASE_TAG = "update.last_release_tag"
    KEY_LAST_CHECK_AT = "update.last_check_at"
    KEY_LAST_ERROR = "update.last_error"
    KEY_LAST_APPLY_ERROR = "update.last_apply_error"
    KEY_LAST_NOTIFIED_TAG = "update.last_notified_tag"
    KEY_LAST_NOTIFIED_AT = "update.last_notified_at"
    KEY_LAST_TRIGGER_AT = "update.last_trigger_at"
    KEY_LAST_APPLIED_TAG = "update.last_applied_tag"

    def __init__(
        self,
        db: Database,
        settings: Settings,
        telegram: TelegramManager,
        restart_service: AppRestartService | None = None,
        operation_guard: asyncio.Lock | None = None,
    ):
        self.db = db
        self.settings = settings
        self.telegram = telegram
        self.restart_service = restart_service or AppRestartService()
        self._operation_guard = operation_guard or asyncio.Lock()
        self._status_cache: dict[str, object] | None = None
        self._status_cache_at = 0.0
        self._status_lock = asyncio.Lock()
        self._apply_lock = asyncio.Lock()
        self._progress_lock = threading.Lock()
        self._progress = self._idle_progress()

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    @staticmethod
    def _idle_progress() -> dict[str, object]:
        return {
            "active": False,
            "stage": "idle",
            "message": "暂无进行中的更新任务",
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "percent": 0,
            "updated_at": None,
        }

    def _set_progress(
        self,
        stage: str,
        message: str,
        *,
        active: bool = False,
        downloaded_bytes: int = 0,
        total_bytes: int = 0,
        percent: int | None = None,
    ) -> None:
        if percent is None:
            percent = int(downloaded_bytes * 100 / total_bytes) if total_bytes > 0 else 0
        progress = {
            "active": bool(active),
            "stage": str(stage),
            "message": str(message),
            "downloaded_bytes": max(0, int(downloaded_bytes)),
            "total_bytes": max(0, int(total_bytes)),
            "percent": max(0, min(100, int(percent))),
            "updated_at": self._now(),
        }
        with self._progress_lock:
            self._progress = progress

    def get_progress(self) -> dict[str, object]:
        with self._progress_lock:
            return dict(self._progress)

    @staticmethod
    def _normalize_tag(value: str | None) -> str:
        return str(value or "").strip().lower().lstrip("v")

    @classmethod
    def _parse_version_tuple(cls, value: str | None) -> tuple[int, ...] | None:
        normalized = cls._normalize_tag(value)
        if not normalized or not normalized[:1].isdigit():
            return None
        parts = re.findall(r"\d+", normalized)
        if not parts:
            return None
        return tuple(int(part) for part in parts[:4])

    @classmethod
    def _has_newer_version(cls, current_version: str, latest_tag: str) -> bool:
        current_tuple = cls._parse_version_tuple(current_version)
        latest_tuple = cls._parse_version_tuple(latest_tag)
        if current_tuple is not None and latest_tuple is not None:
            width = max(len(current_tuple), len(latest_tuple))
            current_padded = current_tuple + (0,) * (width - len(current_tuple))
            latest_padded = latest_tuple + (0,) * (width - len(latest_tuple))
            return latest_padded > current_padded
        return cls._normalize_tag(current_version) != cls._normalize_tag(latest_tag)

    @staticmethod
    def _is_running_in_docker() -> bool:
        if os.path.exists("/.dockerenv"):
            return True
        for path in ("/proc/1/cgroup", "/proc/self/cgroup"):
            try:
                text = Path(path).read_text(encoding="utf-8")
            except Exception:
                continue
            lowered = text.lower()
            if any(token in lowered for token in ("docker", "containerd", "kubepods")):
                return True
        return False

    def _status_cache_ttl_seconds(self) -> int:
        return min(max(int(self.settings.update_check_interval_seconds), 30), 300)

    def _build_headers(self, *, accept: str) -> dict[str, str]:
        headers = {
            "Accept": accept,
            "User-Agent": "TopicBackup",
        }
        token = (self.settings.update_github_token or "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _fetch_latest_release_sync(self, repository: str, timeout_seconds: int) -> GitHubReleaseInfo | None:
        url = f"https://api.github.com/repos/{repository}/releases/latest"
        req = url_request.Request(
            url,
            headers=self._build_headers(accept="application/vnd.github+json"),
            method="GET",
        )
        try:
            with url_request.urlopen(req, timeout=timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except url_error.HTTPError as exc:
            if int(exc.code) == 404:
                return None
            body = exc.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"GitHub Release 查询失败（HTTP {exc.code}）：{body[:200]}") from exc
        except Exception as exc:
            raise RuntimeError(f"GitHub Release 查询失败：{exc}") from exc

        assets: list[GitHubReleaseAsset] = []
        for item in payload.get("assets", []):
            assets.append(
                GitHubReleaseAsset(
                    name=str(item.get("name") or "").strip(),
                    browser_download_url=str(item.get("browser_download_url") or "").strip(),
                    size=int(item.get("size") or 0),
                )
            )

        return GitHubReleaseInfo(
            tag_name=str(payload.get("tag_name") or "").strip(),
            html_url=str(payload.get("html_url") or "").strip(),
            body=str(payload.get("body") or "").strip(),
            published_at=str(payload.get("published_at") or "").strip(),
            assets=assets,
        )

    def _download_asset_sync(
        self,
        asset_url: str,
        destination: Path,
        timeout_seconds: int,
        *,
        expected_size: int = 0,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        req = url_request.Request(
            asset_url,
            headers=self._build_headers(accept="application/octet-stream"),
            method="GET",
        )
        try:
            with url_request.urlopen(req, timeout=timeout_seconds) as response, destination.open("wb") as file_obj:
                content_length = str(response.headers.get("Content-Length") or "").strip()
                total_bytes = int(content_length) if content_length.isdigit() else 0
                if expected_size > 0:
                    total_bytes = expected_size
                downloaded = 0
                if progress_callback:
                    progress_callback(downloaded, total_bytes)
                while True:
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    file_obj.write(chunk)
                    downloaded += len(chunk)
                    if progress_callback:
                        progress_callback(downloaded, total_bytes)
        except Exception as exc:
            raise RuntimeError(f"下载更新包失败：{exc}") from exc

        if expected_size > 0 and downloaded != expected_size:
            raise RuntimeError(
                f"更新包大小校验失败：期望 {expected_size} 字节，实际下载 {downloaded} 字节"
            )

    def _resolve_asset_arch(self) -> tuple[str | None, str]:
        machine = platform.machine().lower()
        if machine in {"x86_64", "amd64"}:
            return "linux-x64", machine
        if machine in {"aarch64", "arm64"}:
            return "linux-arm64", machine
        return None, machine

    def _pick_asset(self, assets: list[GitHubReleaseAsset]) -> tuple[GitHubReleaseAsset | None, str]:
        arch_label, machine = self._resolve_asset_arch()
        if not arch_label:
            return None, machine
        prefix = (self.settings.self_update_asset_prefix or "topicbackup").strip().lower()
        exact_name = f"{prefix}-{arch_label}.zip"
        for asset in assets:
            if asset.name.strip().lower() == exact_name:
                return asset, arch_label
        for asset in assets:
            normalized = asset.name.strip().lower()
            if normalized.endswith(".zip") and arch_label in normalized and prefix in normalized:
                return asset, arch_label
        return None, arch_label

    def _resolve_work_paths(self) -> tuple[Path, Path, Path, Path]:
        work_root = Path(self.settings.self_update_work_dir).expanduser()
        if not work_root.is_absolute():
            work_root = Path.cwd() / work_root
        workspace_dir = work_root / "workspace"
        current_dir = work_root / "current"
        backup_dir = work_root / "previous"
        return work_root, workspace_dir, current_dir, backup_dir

    def _executable_name(self) -> str:
        return self.settings.self_update_executable_name.strip() or "topicbackup"

    @staticmethod
    def _read_version_file(directory: Path) -> str:
        try:
            return (directory / "VERSION").read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _can_rollback(self) -> bool:
        try:
            _work_root, _workspace_dir, _current_dir, backup_dir = self._resolve_work_paths()
            if not backup_dir.is_dir():
                return False
            return (
                (backup_dir / self._executable_name()).is_file()
                or (backup_dir / self.IMAGE_ROLLBACK_MARKER).is_file()
            )
        except Exception:
            return False

    def _rollback_version(self) -> str:
        try:
            _work_root, _workspace_dir, _current_dir, backup_dir = self._resolve_work_paths()
            return self._read_version_file(backup_dir)
        except Exception:
            return ""

    @staticmethod
    def _unwrap_stage_dir(stage_dir: Path) -> Path:
        children = [item for item in stage_dir.iterdir() if item.name != "__MACOSX"]
        if len(children) == 1 and children[0].is_dir():
            return children[0]
        return stage_dir

    @staticmethod
    def _safe_extract_zip(package_path: Path, stage_dir: Path) -> None:
        stage_root = stage_dir.resolve()
        with zipfile.ZipFile(package_path, "r") as archive:
            for info in archive.infolist():
                mode = (info.external_attr >> 16) & 0o170000
                if stat.S_ISLNK(mode):
                    raise RuntimeError(f"更新包包含不允许的符号链接：{info.filename}")
                target_path = (stage_dir / info.filename).resolve()
                if target_path != stage_root and stage_root not in target_path.parents:
                    raise RuntimeError(f"更新包包含非法路径：{info.filename}")
            archive.extractall(stage_dir)

    @staticmethod
    def _promote_current_directory(source_dir: Path, current_dir: Path, backup_dir: Path) -> None:
        moved_current = False
        try:
            if current_dir.exists():
                if backup_dir.exists():
                    shutil.rmtree(backup_dir, ignore_errors=True)
                current_dir.rename(backup_dir)
                moved_current = True
            source_dir.rename(current_dir)
        except Exception:
            if moved_current and backup_dir.exists() and not current_dir.exists():
                backup_dir.rename(current_dir)
            raise

    @classmethod
    def _restore_previous_directory(cls, current_dir: Path, backup_dir: Path, workspace_dir: Path) -> None:
        workspace_dir.mkdir(parents=True, exist_ok=True)
        failed_dir = workspace_dir / f"failed-{int(time.time())}"
        moved_current = False
        try:
            if current_dir.exists():
                current_dir.rename(failed_dir)
                moved_current = True
            if (backup_dir / cls.IMAGE_ROLLBACK_MARKER).is_file():
                # 首次更新前运行的是镜像内置版本：回退时移除 current，由入口脚本重新启动镜像版本。
                shutil.rmtree(backup_dir, ignore_errors=True)
            else:
                backup_dir.rename(current_dir)
        except Exception:
            if moved_current and failed_dir.exists() and not current_dir.exists():
                failed_dir.rename(current_dir)
            raise
        if failed_dir.exists():
            shutil.rmtree(failed_dir, ignore_errors=True)

    def _validate_update_executable(self, promote_source: Path) -> Path:
        executable_name = self._executable_name()
        executable_path = promote_source / executable_name
        if not executable_path.exists() or executable_path.is_symlink():
            raise RuntimeError(f"更新包结构无效：缺少普通可执行文件 {executable_name}")
        try:
            file_stat = executable_path.stat()
        except OSError as exc:
            raise RuntimeError(f"更新包可执行文件无法读取：{exc}") from exc
        if not stat.S_ISREG(file_stat.st_mode):
            raise RuntimeError(f"更新包结构无效：{executable_name} 不是普通文件")
        if file_stat.st_size <= 0:
            raise RuntimeError(f"更新包结构无效：{executable_name} 为空文件")
        # PyInstaller 6+ onedir 默认将资源放在 _internal，旧版本/扁平布局则直接放在根目录。
        internal_dir = promote_source / "_internal"
        runtime_root = internal_dir if internal_dir.is_dir() else promote_source
        for required_dir in ("app/static", "app/templates"):
            if not (runtime_root / required_dir).is_dir():
                raise RuntimeError(f"更新包结构无效：缺少运行目录 {required_dir}")
        try:
            with executable_path.open("rb") as file_obj:
                header = file_obj.read(64)
        except OSError as exc:
            raise RuntimeError(f"更新包可执行文件无法读取：{exc}") from exc
        if header.startswith(b"#!"):
            return executable_path
        if not header.startswith(b"\x7fELF"):
            raise RuntimeError("更新包可执行文件格式无效：不是 ELF 可执行文件")
        if len(header) < 20:
            raise RuntimeError("更新包可执行文件格式无效：ELF 头不完整")
        arch_label, _machine = self._resolve_asset_arch()
        expected_machine = {"linux-x64": 0x3E, "linux-arm64": 0xB7}.get(arch_label or "")
        if expected_machine:
            actual_machine = int.from_bytes(header[18:20], "little")
            if actual_machine != expected_machine:
                raise RuntimeError(f"更新包可执行文件架构不匹配：期望 {arch_label}")
        return executable_path

    def _apply_release_sync(
        self,
        *,
        latest_tag: str,
        asset_name: str,
        asset_url: str,
        expected_size: int = 0,
        stage_callback: Callable[[str, int, int], None] | None = None,
    ) -> None:
        _work_root, workspace_dir, current_dir, backup_dir = self._resolve_work_paths()
        workspace_dir.mkdir(parents=True, exist_ok=True)

        timestamp = int(time.time())
        package_path = workspace_dir / f"pkg-{timestamp}-{asset_name}"
        stage_dir = workspace_dir / f"stage-{timestamp}"
        promote_source = stage_dir

        def on_download(downloaded: int, total: int) -> None:
            if stage_callback:
                stage_callback("downloading", downloaded, total)

        try:
            self._download_asset_sync(
                asset_url,
                package_path,
                int(self.settings.update_http_timeout_seconds),
                expected_size=expected_size,
                progress_callback=on_download,
            )
            if stage_callback:
                stage_callback("extracting", expected_size, expected_size)
            stage_dir.mkdir(parents=True, exist_ok=True)
            try:
                self._safe_extract_zip(package_path, stage_dir)
            except zipfile.BadZipFile as exc:
                raise RuntimeError(f"更新包不是有效的 zip 文件：{exc}") from exc

            promote_source = self._unwrap_stage_dir(stage_dir)
            executable_path = self._validate_update_executable(promote_source)
            executable_path.chmod(executable_path.stat().st_mode | stat.S_IEXEC)
            (promote_source / "VERSION").write_text(f"{latest_tag}\n", encoding="utf-8")
            if not current_dir.exists() and not backup_dir.exists():
                backup_dir.mkdir(parents=True, exist_ok=True)
                image_version = (self.settings.app_version or "dev").strip() or "dev"
                (backup_dir / self.IMAGE_ROLLBACK_MARKER).write_text(image_version, encoding="utf-8")
                (backup_dir / "VERSION").write_text(f"{image_version}\n", encoding="utf-8")
            if stage_callback:
                stage_callback("installing", expected_size, expected_size)
            self._promote_current_directory(promote_source, current_dir, backup_dir)
        finally:
            if package_path.exists():
                package_path.unlink(missing_ok=True)
            if stage_dir.exists():
                shutil.rmtree(stage_dir, ignore_errors=True)

    async def _check_status_core(self, *, send_notify: bool) -> dict[str, object]:
        now = self._now()
        current_version = (self.settings.app_version or "dev").strip() or "dev"
        is_docker = self._is_running_in_docker()
        repository = (self.settings.update_repo or "").strip()

        base: dict[str, object] = {
            "ok": True,
            "enabled": bool(self.settings.self_update_enabled),
            "current_version": current_version,
            "repository": repository,
            "is_docker": is_docker,
            "docker_only": bool(self.settings.self_update_docker_only),
            "restart_requested": bool(self.restart_service.restart_requested),
            "last_error": await self.db.get_setting(self.KEY_LAST_ERROR),
            "last_apply_error": await self.db.get_setting(self.KEY_LAST_APPLY_ERROR),
            "last_check_at": await self.db.get_setting(self.KEY_LAST_CHECK_AT),
            "last_notified_at": await self.db.get_setting(self.KEY_LAST_NOTIFIED_AT),
            "last_trigger_at": await self.db.get_setting(self.KEY_LAST_TRIGGER_AT),
            "last_applied_tag": await self.db.get_setting(self.KEY_LAST_APPLIED_TAG),
        }

        if not self.settings.self_update_enabled:
            await self.db.set_setting(self.KEY_LAST_ERROR, "")
            await self.db.set_setting(self.KEY_LAST_CHECK_AT, now)
            base.update(
                {
                    "has_update": False,
                    "update_available": False,
                    "can_apply": False,
                    "blocked_reason": "自动更新功能未启用",
                    "message": "自动更新功能未启用",
                    "last_check_at": now,
                    "last_error": "",
                }
            )
            return base

        if not repository or "/" not in repository:
            error = "UPDATE_REPO 配置无效，应为 owner/repo"
            await self.db.set_setting(self.KEY_LAST_ERROR, error)
            await self.db.set_setting(self.KEY_LAST_CHECK_AT, now)
            base.update(
                {
                    "ok": False,
                    "error": error,
                    "has_update": False,
                    "update_available": False,
                    "can_apply": False,
                    "last_check_at": now,
                    "last_error": error,
                }
            )
            return base

        try:
            release = await asyncio.to_thread(
                self._fetch_latest_release_sync,
                repository,
                int(self.settings.update_http_timeout_seconds),
            )
        except Exception as exc:
            error = f"更新检查失败：{exc}"
            await self.db.set_setting(self.KEY_LAST_ERROR, error[:500])
            await self.db.set_setting(self.KEY_LAST_CHECK_AT, now)
            base.update(
                {
                    "ok": False,
                    "error": error,
                    "has_update": False,
                    "update_available": False,
                    "can_apply": False,
                    "last_check_at": now,
                    "last_error": error[:500],
                }
            )
            return base

        if release is None or not release.tag_name:
            error = "仓库未找到可用 Release，无法执行面板内更新"
            await self.db.set_setting(self.KEY_LAST_ERROR, error)
            await self.db.set_setting(self.KEY_LAST_CHECK_AT, now)
            base.update(
                {
                    "ok": False,
                    "error": error,
                    "has_update": False,
                    "update_available": False,
                    "can_apply": False,
                    "last_check_at": now,
                    "last_error": error,
                }
            )
            return base

        asset, arch_label = self._pick_asset(release.assets)
        has_update = self._has_newer_version(current_version, release.tag_name)
        message = ""
        blocked_reason = ""
        if not has_update:
            message = "当前已是最新版本"
            blocked_reason = message
        elif self.settings.self_update_docker_only and not is_docker:
            blocked_reason = "当前仅支持 Docker 容器内执行自更新"
            message = blocked_reason
        elif asset is None:
            blocked_reason = f"未找到匹配当前架构的更新包（架构：{arch_label}）"
            message = blocked_reason

        can_apply = has_update and not blocked_reason

        notified = False
        if send_notify and has_update and self.settings.update_notify_enabled:
            last_notified_tag = await self.db.get_setting(self.KEY_LAST_NOTIFIED_TAG)
            if last_notified_tag != release.tag_name:
                sent = await self.telegram.send_notification(
                    update_available_notice(
                        current_version=current_version,
                        latest_tag=release.tag_name,
                        repository=repository,
                        release_url=release.html_url,
                        notes=release.body,
                    )
                )
                if sent is False:
                    logger.warning("新版本通知发送失败，不记录已通知状态，等待下次重试")
                else:
                    await self.db.set_setting(self.KEY_LAST_NOTIFIED_TAG, release.tag_name)
                    await self.db.set_setting(self.KEY_LAST_NOTIFIED_AT, now)
                    notified = True

        await self.db.set_setting(self.KEY_LAST_RELEASE_TAG, release.tag_name)
        await self.db.set_setting(self.KEY_LAST_ERROR, "")
        await self.db.set_setting(self.KEY_LAST_CHECK_AT, now)

        base.update(
            {
                "has_update": has_update,
                "update_available": has_update,
                "can_apply": can_apply,
                "blocked_reason": blocked_reason or None,
                "message": message or None,
                "latest_tag": release.tag_name,
                "release_url": release.html_url,
                "published_at": release.published_at,
                "notes": release.body,
                "asset_name": asset.name if asset else None,
                "asset_download_url": asset.browser_download_url if asset else None,
                "asset_size_bytes": asset.size if asset else None,
                "arch": arch_label,
                "notified": notified,
                "notify_enabled": bool(self.settings.update_notify_enabled),
                "last_check_at": now,
                "last_error": "",
            }
        )
        return base

    def _decorate_status(self, status: dict[str, object]) -> dict[str, object]:
        decorated = dict(status)
        decorated["progress"] = self.get_progress()
        decorated["can_rollback"] = self._can_rollback()
        decorated["rollback_version"] = self._rollback_version()
        return decorated

    async def _load_status(self, *, force_refresh: bool, send_notify: bool) -> dict[str, object]:
        ttl_seconds = self._status_cache_ttl_seconds()
        if not force_refresh and self._status_cache is not None and (time.monotonic() - self._status_cache_at) < ttl_seconds:
            return self._decorate_status(self._status_cache)

        async with self._status_lock:
            if not force_refresh and self._status_cache is not None and (time.monotonic() - self._status_cache_at) < ttl_seconds:
                return self._decorate_status(self._status_cache)
            status = await self._check_status_core(send_notify=send_notify)
            self._status_cache = dict(status)
            self._status_cache_at = time.monotonic()
            return self._decorate_status(status)

    def _invalidate_status_cache(self) -> None:
        self._status_cache = None
        self._status_cache_at = 0.0

    async def get_status(self) -> dict[str, object]:
        return await self._load_status(force_refresh=False, send_notify=False)

    async def check_and_notify(self) -> dict[str, object]:
        return await self._load_status(force_refresh=True, send_notify=True)

    def _stage_callback(self, expected_size: int) -> Callable[[str, int, int], None]:
        def callback(stage: str, downloaded: int, total: int) -> None:
            if stage == "downloading":
                self._set_progress(
                    "downloading",
                    "正在下载更新包...",
                    active=True,
                    downloaded_bytes=downloaded,
                    total_bytes=total or expected_size,
                )
            elif stage == "extracting":
                self._set_progress(
                    "extracting",
                    "正在解压并校验更新包...",
                    active=True,
                    downloaded_bytes=expected_size,
                    total_bytes=expected_size,
                    percent=100,
                )
            elif stage == "installing":
                self._set_progress(
                    "installing",
                    "正在部署新版本...",
                    active=True,
                    downloaded_bytes=expected_size,
                    total_bytes=expected_size,
                    percent=100,
                )

        return callback

    async def confirm_and_trigger_update(self) -> dict[str, object]:
        if self._apply_lock.locked():
            raise RuntimeError("已有更新任务正在执行，请稍后再试")
        async with self._apply_lock:
            await self._acquire_operation_guard("更新")
            release_guard = True
            try:
                result = await self._confirm_and_trigger_update_locked()
                if result.get("triggered"):
                    release_guard = False
                return result
            finally:
                if release_guard:
                    self._operation_guard.release()

    async def _acquire_operation_guard(self, action: str) -> None:
        if self._operation_guard.locked():
            raise RuntimeError(f"当前有恢复任务正在执行，请等待完成后再{action}")
        await self._operation_guard.acquire()
        try:
            running_jobs = await self.db.count_running_recovery_jobs()
            if running_jobs > 0:
                raise RuntimeError(f"当前有 {running_jobs} 个恢复任务正在执行，请等待完成后再{action}")
        except Exception:
            self._operation_guard.release()
            raise

    async def _confirm_and_trigger_update_locked(self) -> dict[str, object]:
        status = await self._load_status(force_refresh=True, send_notify=False)
        if not bool(status.get("ok")):
            raise RuntimeError(str(status.get("error") or "更新检查失败"))

        if not bool(status.get("has_update")):
            return {
                "ok": True,
                "triggered": False,
                "current_version": status.get("current_version"),
                "latest_tag": status.get("latest_tag") or status.get("current_version"),
                "message": status.get("message") or "当前已是最新版本",
            }

        if not bool(status.get("can_apply")):
            raise RuntimeError(str(status.get("blocked_reason") or "当前环境不允许执行自更新"))

        latest_tag = str(status.get("latest_tag") or "").strip()
        asset_name = str(status.get("asset_name") or "").strip()
        asset_url = str(status.get("asset_download_url") or "").strip()
        expected_size = int(status.get("asset_size_bytes") or 0)
        if not latest_tag or not asset_name or not asset_url:
            raise RuntimeError("缺少可用更新包信息，无法执行更新")

        self._set_progress(
            "preparing",
            "正在准备下载更新包...",
            active=True,
            total_bytes=expected_size,
        )
        try:
            await asyncio.to_thread(
                self._apply_release_sync,
                latest_tag=latest_tag,
                asset_name=asset_name,
                asset_url=asset_url,
                expected_size=expected_size,
                stage_callback=self._stage_callback(expected_size),
            )
        except Exception as exc:
            error = str(exc) or "更新失败"
            self._set_progress("failed", f"更新失败：{error}", active=False)
            await self.db.set_setting(self.KEY_LAST_APPLY_ERROR, error[:1000])
            await self.db.set_setting(self.KEY_LAST_ERROR, error[:500])
            self._invalidate_status_cache()
            raise

        now = self._now()
        self._set_progress(
            "restarting",
            "更新已部署，正在重启应用...",
            active=True,
            downloaded_bytes=expected_size,
            total_bytes=expected_size,
            percent=100,
        )
        await self.db.set_setting(self.KEY_LAST_APPLIED_TAG, latest_tag)
        await self.db.set_setting(self.KEY_LAST_TRIGGER_AT, now)
        await self.db.set_setting(self.KEY_LAST_APPLY_ERROR, "")
        await self.db.set_setting(self.KEY_LAST_ERROR, "")
        self._invalidate_status_cache()
        self.restart_service.request_restart(
            int(self.settings.self_update_restart_delay_seconds),
            f"self-update {latest_tag}",
        )

        return {
            "ok": True,
            "triggered": True,
            "current_version": status.get("current_version"),
            "latest_tag": latest_tag,
            "asset_name": asset_name,
            "restart_requested": bool(self.restart_service.restart_requested),
            "confirmed_at": now,
        }

    async def rollback_and_restart(self) -> dict[str, object]:
        if self._apply_lock.locked():
            raise RuntimeError("已有更新任务正在执行，请稍后再试")
        async with self._apply_lock:
            await self._acquire_operation_guard("回退")
            release_guard = True
            try:
                result = await self._rollback_and_restart_locked()
                if result.get("triggered"):
                    release_guard = False
                return result
            finally:
                if release_guard:
                    self._operation_guard.release()

    async def _rollback_and_restart_locked(self) -> dict[str, object]:
        if not self.settings.self_update_enabled:
            raise RuntimeError("自动更新功能未启用，无法回退")
        if self.settings.self_update_docker_only and not self._is_running_in_docker():
            raise RuntimeError("当前仅支持 Docker 容器内执行自更新回退")

        _work_root, workspace_dir, current_dir, backup_dir = self._resolve_work_paths()
        executable_name = self._executable_name()
        is_image_backup = (backup_dir / self.IMAGE_ROLLBACK_MARKER).is_file()
        if not backup_dir.is_dir() or not (is_image_backup or (backup_dir / executable_name).is_file()):
            raise RuntimeError("没有可回退的上一版本")
        rollback_version = self._read_version_file(backup_dir) or "上一版本"

        self._set_progress("rollback", f"正在回退到 {rollback_version}...", active=True, percent=100)
        try:
            await asyncio.to_thread(
                self._restore_previous_directory,
                current_dir,
                backup_dir,
                workspace_dir,
            )
        except Exception as exc:
            error = str(exc) or "回退上一版本失败"
            self._set_progress("failed", f"回退失败：{error}", active=False)
            await self.db.set_setting(self.KEY_LAST_APPLY_ERROR, error[:1000])
            self._invalidate_status_cache()
            raise

        now = self._now()
        self._set_progress(
            "restarting",
            f"已回退到 {rollback_version}，正在重启应用...",
            active=True,
            downloaded_bytes=100,
            total_bytes=100,
            percent=100,
        )
        await self.db.set_setting(self.KEY_LAST_APPLIED_TAG, rollback_version)
        await self.db.set_setting(self.KEY_LAST_TRIGGER_AT, now)
        await self.db.set_setting(self.KEY_LAST_APPLY_ERROR, "")
        await self.db.set_setting(self.KEY_LAST_ERROR, "")
        self._invalidate_status_cache()
        self.restart_service.request_restart(
            int(self.settings.self_update_restart_delay_seconds),
            f"self-update rollback {rollback_version}",
        )
        return {
            "ok": True,
            "triggered": True,
            "rolled_back_to": rollback_version,
            "restart_requested": bool(self.restart_service.restart_requested),
            "rolled_back_at": now,
        }
