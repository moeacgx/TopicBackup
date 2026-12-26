import os
from dataclasses import asdict, dataclass, replace
from typing import Any

from app.db import Database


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

    def __init__(self, db: Database):
        self.db = db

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

    async def get_settings(self) -> CloneRuntimeSettings:
        md5_value = await self.db.get_setting(self.KEY_MD5_MUTATION_ENABLED)
        concurrency_value = await self.db.get_setting(self.KEY_DOWNLOAD_GROUP_CONCURRENCY)
        realtime_value = await self.db.get_setting(self.KEY_REALTIME_RETRANSFER_CONCURRENCY)
        md5_concurrency_value = await self.db.get_setting(self.KEY_MD5_MUTATION_CONCURRENCY)
        upload_value = await self.db.get_setting(self.KEY_UPLOAD_CONNECTIONS)
        cleanup_value = await self.db.get_setting(self.KEY_TEMP_CLEANUP_HOURS)
        return CloneRuntimeSettings(
            md5_mutation_enabled=self._parse_bool(md5_value, self.DEFAULT_MD5_MUTATION_ENABLED),
            download_group_concurrency=self._parse_download_group_concurrency(concurrency_value),
            realtime_retransfer_concurrency=self._parse_realtime_retransfer_concurrency(realtime_value),
            md5_mutation_concurrency=self._parse_md5_mutation_concurrency(md5_concurrency_value),
            upload_connections=self._parse_upload_connections(upload_value),
            temp_cleanup_hours=self._parse_temp_cleanup_hours(cleanup_value),
        )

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
        md5_mutation_enabled: bool,
        download_group_concurrency: int,
        realtime_retransfer_concurrency: int | None = None,
        md5_mutation_concurrency: int | None = None,
        upload_connections: int | None = None,
        temp_cleanup_hours: int | None = None,
        performance_profile: str | None = None,
    ) -> CloneRuntimeSettings:
        validated_concurrency = self.validate_download_group_concurrency(download_group_concurrency)
        current = await self.get_settings()
        validated_realtime = (
            self.validate_realtime_retransfer_concurrency(realtime_retransfer_concurrency)
            if realtime_retransfer_concurrency is not None
            else current.realtime_retransfer_concurrency
        )
        validated_md5_concurrency = (
            self.validate_md5_mutation_concurrency(md5_mutation_concurrency)
            if md5_mutation_concurrency is not None
            else current.md5_mutation_concurrency
        )
        validated_upload = (
            self.validate_upload_connections(upload_connections)
            if upload_connections is not None
            else current.upload_connections
        )
        validated_cleanup = (
            self.validate_temp_cleanup_hours(temp_cleanup_hours)
            if temp_cleanup_hours is not None
            else current.temp_cleanup_hours
        )
        if performance_profile is not None:
            profile_key = str(performance_profile).strip().lower()
            if profile_key not in self.PERFORMANCE_PROFILES:
                raise ValueError("性能档位无效，仅支持 saving/balanced/high/full")
        else:
            profile_key = self._normalize_profile_key(
                await self.db.get_setting(self.KEY_PERFORMANCE_PROFILE)
            )

        await self.db.set_setting(
            self.KEY_MD5_MUTATION_ENABLED,
            "1" if bool(md5_mutation_enabled) else "0",
        )
        await self.db.set_setting(
            self.KEY_DOWNLOAD_GROUP_CONCURRENCY,
            str(validated_concurrency),
        )
        await self.db.set_setting(
            self.KEY_REALTIME_RETRANSFER_CONCURRENCY,
            str(validated_realtime),
        )
        await self.db.set_setting(
            self.KEY_MD5_MUTATION_CONCURRENCY,
            str(validated_md5_concurrency),
        )
        await self.db.set_setting(
            self.KEY_UPLOAD_CONNECTIONS,
            str(validated_upload),
        )
        await self.db.set_setting(
            self.KEY_TEMP_CLEANUP_HOURS,
            str(validated_cleanup),
        )
        await self.db.set_setting(self.KEY_PERFORMANCE_PROFILE, profile_key)
        return CloneRuntimeSettings(
            md5_mutation_enabled=bool(md5_mutation_enabled),
            download_group_concurrency=validated_concurrency,
            realtime_retransfer_concurrency=validated_realtime,
            md5_mutation_concurrency=validated_md5_concurrency,
            upload_connections=validated_upload,
            temp_cleanup_hours=validated_cleanup,
        )

    async def get_performance_config(self) -> dict[str, Any]:
        runtime = await self.get_settings()
        base_profile = self._normalize_profile_key(
            await self.db.get_setting(self.KEY_PERFORMANCE_PROFILE)
        )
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
        values: dict[str, Any],
        cleanup_hours: Any,
        md5_mutation_enabled: Any,
        base_profile: Any,
    ) -> dict[str, Any]:
        (
            history_download,
            realtime_retransfer,
            md5_mutation,
            upload_connections,
        ) = self.validate_performance_values(values)
        validated_cleanup = self.validate_temp_cleanup_hours(cleanup_hours)
        if not isinstance(md5_mutation_enabled, bool):
            raise ValueError("MD5 开关必须是布尔值")
        profile_key = str(base_profile or "").strip().lower()
        if profile_key not in self.PERFORMANCE_PROFILES:
            raise ValueError("性能档位无效，仅支持 saving/balanced/high/full")
        await self.update_settings(
            md5_mutation_enabled=md5_mutation_enabled,
            download_group_concurrency=history_download,
            realtime_retransfer_concurrency=realtime_retransfer,
            md5_mutation_concurrency=md5_mutation,
            upload_connections=upload_connections,
            temp_cleanup_hours=validated_cleanup,
            performance_profile=profile_key,
        )
        return await self.get_performance_config()
