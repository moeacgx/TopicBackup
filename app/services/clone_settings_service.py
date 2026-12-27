import asyncio
import inspect
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, replace
from typing import Any

from app.db import Database

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CloneRuntimeSettings:
    md5_mutation_enabled: bool = False
    download_group_concurrency: int = 2
    realtime_retransfer_concurrency: int = 2
    md5_mutation_concurrency: int = 1
    upload_connections: int = 4
    temp_cleanup_hours: int = 24

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


class CloneSettingsService:
    KEY_MD5_MUTATION_ENABLED = "clone.md5_mutation_enabled"
    KEY_DOWNLOAD_GROUP_CONCURRENCY = "clone.download_group_concurrency"
    KEY_REALTIME_RETRANSFER_CONCURRENCY = "clone.realtime_retransfer_concurrency"
    KEY_MD5_MUTATION_CONCURRENCY = "clone.md5_mutation_concurrency"
    KEY_UPLOAD_CONNECTIONS = "clone.upload_connections"
    KEY_TEMP_CLEANUP_HOURS = "clone.temp_cleanup_hours"
    KEY_PERFORMANCE_PROFILE = "clone.performance_profile"

    DEFAULT_MD5_MUTATION_ENABLED = False
    DEFAULT_DOWNLOAD_GROUP_CONCURRENCY = 2
    DEFAULT_REALTIME_RETRANSFER_CONCURRENCY = 2
    DEFAULT_MD5_MUTATION_CONCURRENCY = 1
    DEFAULT_UPLOAD_CONNECTIONS = 4
    DEFAULT_TEMP_CLEANUP_HOURS = 24
    DEFAULT_PERFORMANCE_PROFILE = "balanced"

    MIN_DOWNLOAD_GROUP_CONCURRENCY = 1
    MAX_DOWNLOAD_GROUP_CONCURRENCY = 5
    MIN_REALTIME_RETRANSFER_CONCURRENCY = 1
    MAX_REALTIME_RETRANSFER_CONCURRENCY = 6
    MIN_MD5_MUTATION_CONCURRENCY = 1
    MAX_MD5_MUTATION_CONCURRENCY = 3
    MIN_UPLOAD_CONNECTIONS = 1
    MAX_UPLOAD_CONNECTIONS = 8
    MIN_TEMP_CLEANUP_HOURS = 1
    MAX_TEMP_CLEANUP_HOURS = 72

    PERFORMANCE_PROFILE_ORDER = ("saving", "balanced", "high", "full")
    PERFORMANCE_PROFILES: dict[str, dict[str, Any]] = {
        "saving": {"label": "节省", "values": (1, 1, 1, 1)},
        "balanced": {"label": "均衡", "values": (2, 2, 1, 4)},
        "high": {"label": "高性能", "values": (4, 4, 2, 6)},
        "full": {"label": "满速", "values": (5, 6, 3, 8)},
    }
    PERFORMANCE_VALUE_KEYS = (
        "history_download",
        "realtime_retransfer",
        "md5_mutation",
        "upload_connections",
    )
    SNAPSHOT_KEYS = (
        KEY_MD5_MUTATION_ENABLED,
        KEY_DOWNLOAD_GROUP_CONCURRENCY,
        KEY_REALTIME_RETRANSFER_CONCURRENCY,
        KEY_MD5_MUTATION_CONCURRENCY,
        KEY_UPLOAD_CONNECTIONS,
        KEY_TEMP_CLEANUP_HOURS,
        KEY_PERFORMANCE_PROFILE,
    )

    def __init__(self, db: Database):
        self.db = db
        self._update_lock = asyncio.Lock()
        self._update_listeners: list[
            Callable[[CloneRuntimeSettings], Any | Awaitable[Any]]
        ] = []

    def add_update_listener(
        self,
        callback: Callable[[CloneRuntimeSettings], Any | Awaitable[Any]],
    ) -> None:
        if callback not in self._update_listeners:
            self._update_listeners.append(callback)

    async def _notify_update_listeners(self, runtime: CloneRuntimeSettings) -> None:
        for listener in list(self._update_listeners):
            try:
                result = listener(runtime)
                if inspect.isawaitable(result):
                    await result
            except Exception:
                logger.exception("性能设置更新回调失败")

    @classmethod
    def _parse_bool(cls, value: str | None, default: bool) -> bool:
        if value is None:
            return bool(default)
        low = str(value).strip().lower()
        if low in {"1", "true", "yes", "on"}:
            return True
        if low in {"0", "false", "no", "off"}:
            return False
        return bool(default)

    @classmethod
    def _default_upload_connections(cls) -> int:
        raw = str(os.environ.get("FAST_TELETHON_CONNECTIONS") or "").strip()
        if not raw:
            return cls.DEFAULT_UPLOAD_CONNECTIONS
        try:
            value = int(raw)
        except ValueError:
            return cls.DEFAULT_UPLOAD_CONNECTIONS
        if value <= 0:
            return cls.DEFAULT_UPLOAD_CONNECTIONS
        return max(cls.MIN_UPLOAD_CONNECTIONS, min(value, cls.MAX_UPLOAD_CONNECTIONS))

    @classmethod
    def _validate_int(
        cls,
        value: Any,
        minimum: int,
        maximum: int,
        message: str,
    ) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(message)
        if not (minimum <= value <= maximum):
            raise ValueError(message)
        return value

    @classmethod
    def validate_download_group_concurrency(cls, value: int) -> int:
        return cls._validate_int(
            value,
            cls.MIN_DOWNLOAD_GROUP_CONCURRENCY,
            cls.MAX_DOWNLOAD_GROUP_CONCURRENCY,
            f"历史下载并发必须是 {cls.MIN_DOWNLOAD_GROUP_CONCURRENCY} 到 "
            f"{cls.MAX_DOWNLOAD_GROUP_CONCURRENCY} 之间的整数",
        )

    @classmethod
    def validate_realtime_retransfer_concurrency(cls, value: int) -> int:
        return cls._validate_int(
            value,
            cls.MIN_REALTIME_RETRANSFER_CONCURRENCY,
            cls.MAX_REALTIME_RETRANSFER_CONCURRENCY,
            f"实时重传并发必须是 {cls.MIN_REALTIME_RETRANSFER_CONCURRENCY} 到 "
            f"{cls.MAX_REALTIME_RETRANSFER_CONCURRENCY} 之间的整数",
        )

    @classmethod
    def validate_md5_mutation_concurrency(cls, value: int) -> int:
        return cls._validate_int(
            value,
            cls.MIN_MD5_MUTATION_CONCURRENCY,
            cls.MAX_MD5_MUTATION_CONCURRENCY,
            f"MD5 改写并发必须是 {cls.MIN_MD5_MUTATION_CONCURRENCY} 到 "
            f"{cls.MAX_MD5_MUTATION_CONCURRENCY} 之间的整数",
        )

    @classmethod
    def validate_upload_connections(cls, value: int) -> int:
        return cls._validate_int(
            value,
            cls.MIN_UPLOAD_CONNECTIONS,
            cls.MAX_UPLOAD_CONNECTIONS,
            f"单文件上传连接数必须是 {cls.MIN_UPLOAD_CONNECTIONS} 到 "
            f"{cls.MAX_UPLOAD_CONNECTIONS} 之间的整数",
        )

    @classmethod
    def validate_temp_cleanup_hours(cls, value: int) -> int:
        return cls._validate_int(
            value,
            cls.MIN_TEMP_CLEANUP_HOURS,
            cls.MAX_TEMP_CLEANUP_HOURS,
            f"异常残留清理时间必须是 {cls.MIN_TEMP_CLEANUP_HOURS} 到 "
            f"{cls.MAX_TEMP_CLEANUP_HOURS} 小时之间的整数",
        )

    @classmethod
    def _parse_download_group_concurrency(cls, value: str | None) -> int:
        if value is None:
            return cls.DEFAULT_DOWNLOAD_GROUP_CONCURRENCY
        try:
            return cls.validate_download_group_concurrency(int(value))
        except Exception:
            return cls.DEFAULT_DOWNLOAD_GROUP_CONCURRENCY

    @classmethod
    def _parse_realtime_retransfer_concurrency(cls, value: str | None) -> int:
        if value is None:
            return cls.DEFAULT_REALTIME_RETRANSFER_CONCURRENCY
        try:
            return cls.validate_realtime_retransfer_concurrency(int(value))
        except Exception:
            return cls.DEFAULT_REALTIME_RETRANSFER_CONCURRENCY

    @classmethod
    def _parse_md5_mutation_concurrency(cls, value: str | None) -> int:
        if value is None:
            return cls.DEFAULT_MD5_MUTATION_CONCURRENCY
        try:
            return cls.validate_md5_mutation_concurrency(int(value))
        except Exception:
            return cls.DEFAULT_MD5_MUTATION_CONCURRENCY

    @classmethod
    def _parse_upload_connections(cls, value: str | None) -> int:
        default = cls._default_upload_connections()
        if value is None:
            return default
        try:
            return cls.validate_upload_connections(int(value))
        except Exception:
            return default

    @classmethod
    def _parse_temp_cleanup_hours(cls, value: str | None) -> int:
        if value is None:
            return cls.DEFAULT_TEMP_CLEANUP_HOURS
        try:
            return cls.validate_temp_cleanup_hours(int(value))
        except Exception:
            return cls.DEFAULT_TEMP_CLEANUP_HOURS

    @classmethod
    def _normalize_profile_key(cls, value: str | None) -> str:
        key = str(value or "").strip().lower()
        if key in cls.PERFORMANCE_PROFILES:
            return key
        return cls.DEFAULT_PERFORMANCE_PROFILE

    @classmethod
    def validate_performance_values(cls, values: dict[str, Any]) -> tuple[int, int, int, int]:
        if not isinstance(values, dict):
            raise ValueError("性能参数格式无效")
        missing = [key for key in cls.PERFORMANCE_VALUE_KEYS if key not in values]
        if missing:
            raise ValueError("性能参数不完整")
        return (
            cls.validate_download_group_concurrency(values["history_download"]),
            cls.validate_realtime_retransfer_concurrency(values["realtime_retransfer"]),
            cls.validate_md5_mutation_concurrency(values["md5_mutation"]),
            cls.validate_upload_connections(values["upload_connections"]),
        )

    async def _read_raw_settings(self) -> dict[str, str | None]:
        loader = getattr(self.db, "get_settings_map", None)
        if callable(loader):
            raw = await loader(self.SNAPSHOT_KEYS)
            return {key: raw.get(key) for key in self.SNAPSHOT_KEYS}
        raw: dict[str, str | None] = {}
        for key in self.SNAPSHOT_KEYS:
            raw[key] = await self.db.get_setting(key)
        return raw

    async def _write_raw_settings(self, values: dict[str, str]) -> None:
        if not values:
            return
        writer = getattr(self.db, "set_settings", None)
        if callable(writer):
            await writer(values)
            return
        for key, value in values.items():
            await self.db.set_setting(key, value)

    def _parse_runtime_snapshot(self, raw: dict[str, str | None]) -> CloneRuntimeSettings:
        return CloneRuntimeSettings(
            md5_mutation_enabled=self._parse_bool(
                raw.get(self.KEY_MD5_MUTATION_ENABLED),
                self.DEFAULT_MD5_MUTATION_ENABLED,
            ),
            download_group_concurrency=self._parse_download_group_concurrency(
                raw.get(self.KEY_DOWNLOAD_GROUP_CONCURRENCY)
            ),
            realtime_retransfer_concurrency=self._parse_realtime_retransfer_concurrency(
                raw.get(self.KEY_REALTIME_RETRANSFER_CONCURRENCY)
            ),
            md5_mutation_concurrency=self._parse_md5_mutation_concurrency(
                raw.get(self.KEY_MD5_MUTATION_CONCURRENCY)
            ),
            upload_connections=self._parse_upload_connections(
                raw.get(self.KEY_UPLOAD_CONNECTIONS)
            ),
            temp_cleanup_hours=self._parse_temp_cleanup_hours(
                raw.get(self.KEY_TEMP_CLEANUP_HOURS)
            ),
        )

    async def _get_snapshot(self) -> tuple[CloneRuntimeSettings, str]:
        raw = await self._read_raw_settings()
        runtime = self._parse_runtime_snapshot(raw)
        profile = self._normalize_profile_key(raw.get(self.KEY_PERFORMANCE_PROFILE))
        return runtime, profile

    async def get_settings(self) -> CloneRuntimeSettings:
        runtime, _ = await self._get_snapshot()
        return runtime

    async def get_effective_settings(self, source_group_id: int | None = None) -> CloneRuntimeSettings:
        base = await self.get_settings()
        if not source_group_id:
            return base
        override = await self.db.get_source_group_md5_override(int(source_group_id))
        if override is None:
            return base
        return replace(base, md5_mutation_enabled=bool(override))

    async def update_settings(
        self,
        *,
        md5_mutation_enabled: bool | None = None,
        download_group_concurrency: int | None = None,
        realtime_retransfer_concurrency: int | None = None,
        md5_mutation_concurrency: int | None = None,
        upload_connections: int | None = None,
        temp_cleanup_hours: int | None = None,
        performance_profile: str | None = None,
    ) -> CloneRuntimeSettings:
        updates: dict[str, str] = {}
        if md5_mutation_enabled is not None:
            if not isinstance(md5_mutation_enabled, bool):
                raise ValueError("MD5 开关必须是布尔值")
            updates[self.KEY_MD5_MUTATION_ENABLED] = (
                "1" if md5_mutation_enabled else "0"
            )
        if download_group_concurrency is not None:
            updates[self.KEY_DOWNLOAD_GROUP_CONCURRENCY] = str(
                self.validate_download_group_concurrency(download_group_concurrency)
            )
        if realtime_retransfer_concurrency is not None:
            updates[self.KEY_REALTIME_RETRANSFER_CONCURRENCY] = str(
                self.validate_realtime_retransfer_concurrency(
                    realtime_retransfer_concurrency
                )
            )
        if md5_mutation_concurrency is not None:
            updates[self.KEY_MD5_MUTATION_CONCURRENCY] = str(
                self.validate_md5_mutation_concurrency(md5_mutation_concurrency)
            )
        if upload_connections is not None:
            updates[self.KEY_UPLOAD_CONNECTIONS] = str(
                self.validate_upload_connections(upload_connections)
            )
        if temp_cleanup_hours is not None:
            updates[self.KEY_TEMP_CLEANUP_HOURS] = str(
                self.validate_temp_cleanup_hours(temp_cleanup_hours)
            )
        if performance_profile is not None:
            profile_key = str(performance_profile).strip().lower()
            if profile_key not in self.PERFORMANCE_PROFILES:
                raise ValueError("性能档位无效，仅支持 saving/balanced/high/full")
            updates[self.KEY_PERFORMANCE_PROFILE] = profile_key

        async with self._update_lock:
            if updates:
                await self._write_raw_settings(updates)
            runtime, _ = await self._get_snapshot()
            if updates:
                await self._notify_update_listeners(runtime)
            return runtime

    async def get_performance_config(self) -> dict[str, Any]:
        runtime, base_profile = await self._get_snapshot()
        values = (
            runtime.download_group_concurrency,
            runtime.realtime_retransfer_concurrency,
            runtime.md5_mutation_concurrency,
            runtime.upload_connections,
        )
        expected_values = self.PERFORMANCE_PROFILES[base_profile]["values"]
        profile = base_profile if values == expected_values else "custom"
        profiles = [
            {
                "key": key,
                "label": self.PERFORMANCE_PROFILES[key]["label"],
                "values": {
                    value_key: value
                    for value_key, value in zip(
                        self.PERFORMANCE_VALUE_KEYS,
                        self.PERFORMANCE_PROFILES[key]["values"],
                    )
                },
            }
            for key in self.PERFORMANCE_PROFILE_ORDER
        ]
        return {
            "profile": profile,
            "base_profile": base_profile,
            "values": {
                key: value for key, value in zip(self.PERFORMANCE_VALUE_KEYS, values)
            },
            "cleanup_hours": runtime.temp_cleanup_hours,
            "md5_mutation_enabled": runtime.md5_mutation_enabled,
            "profiles": profiles,
        }

    async def update_performance_config(
        self,
        *,
        values: dict[str, Any] | None = None,
        cleanup_hours: Any = None,
        md5_mutation_enabled: Any = None,
        base_profile: Any = None,
    ) -> dict[str, Any]:
        settings_updates: dict[str, Any] = {}
        if values is not None:
            if not isinstance(values, dict) or not values:
                raise ValueError("性能参数格式无效")
            value_validators: dict[str, tuple[str, Callable[[Any], int]]] = {
                "history_download": (
                    "download_group_concurrency",
                    self.validate_download_group_concurrency,
                ),
                "realtime_retransfer": (
                    "realtime_retransfer_concurrency",
                    self.validate_realtime_retransfer_concurrency,
                ),
                "md5_mutation": (
                    "md5_mutation_concurrency",
                    self.validate_md5_mutation_concurrency,
                ),
                "upload_connections": (
                    "upload_connections",
                    self.validate_upload_connections,
                ),
            }
            for key, raw_value in values.items():
                if key not in value_validators:
                    raise ValueError(f"未知性能参数：{key}")
                field_name, validator = value_validators[key]
                settings_updates[field_name] = validator(raw_value)
        if cleanup_hours is not None:
            settings_updates["temp_cleanup_hours"] = self.validate_temp_cleanup_hours(
                cleanup_hours
            )
        if md5_mutation_enabled is not None:
            if not isinstance(md5_mutation_enabled, bool):
                raise ValueError("MD5 开关必须是布尔值")
            settings_updates["md5_mutation_enabled"] = md5_mutation_enabled
        if base_profile is not None:
            profile_key = str(base_profile or "").strip().lower()
            if profile_key not in self.PERFORMANCE_PROFILES:
                raise ValueError("性能档位无效，仅支持 saving/balanced/high/full")
            settings_updates["performance_profile"] = profile_key
        if settings_updates:
            await self.update_settings(**settings_updates)
        return await self.get_performance_config()
