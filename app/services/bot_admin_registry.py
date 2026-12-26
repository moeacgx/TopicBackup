import asyncio
import json
import logging
import re

from app.config import Settings
from app.db import Database

logger = logging.getLogger(__name__)

MAX_TELEGRAM_USER_ID = (1 << 52) - 1
_USER_ID_PATTERN = re.compile(r"^[1-9]\d{0,15}$")


def normalize_telegram_user_id(raw: object) -> str:
    """校验 Telegram 正用户数字 ID（字符串），前后端规则保持一致。"""
    if not isinstance(raw, str):
        raise ValueError("Telegram 用户 ID 必须是纯数字字符串")
    text = raw.strip()
    if not _USER_ID_PATTERN.fullmatch(text):
        raise ValueError("Telegram 用户 ID 必须是正整数，不能包含符号、小数点、科学计数法或其他字符")
    value = int(text)
    if value > MAX_TELEGRAM_USER_ID:
        raise ValueError(f"Telegram 用户 ID 不能超过 {MAX_TELEGRAM_USER_ID}")
    return str(value)


class BotAdminRegistry:
    """合并环境变量 ADMIN_IDS 与面板增删结果，并以原子 JSON 保存面板覆盖记录。"""

    STORAGE_KEY = "bot_admin.overrides"

    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings
        self._lock = asyncio.Lock()

    @staticmethod
    def _canonical_id(value: object) -> str | None:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            if 0 < value <= MAX_TELEGRAM_USER_ID:
                return str(value)
            return None
        if isinstance(value, str):
            try:
                return normalize_telegram_user_id(value)
            except ValueError:
                return None
        return None

    def _env_ids(self) -> set[str]:
        ids: set[str] = set()
        getter = getattr(self.settings, "get_admin_ids", None)
        if callable(getter):
            try:
                raw_ids = getter()
            except Exception:
                logger.exception("读取环境变量 ADMIN_IDS 失败")
                raw_ids = ()
        else:
            raw_ids = re.split(r"[\s,;]+", str(getattr(self.settings, "admin_ids", "") or ""))
        for item in raw_ids:
            canonical = self._canonical_id(item)
            if canonical:
                ids.add(canonical)
        return ids

    @staticmethod
    def _parse_id_set(value: object) -> set[str]:
        result: set[str] = set()
        if not isinstance(value, list):
            return result
        for item in value:
            if not isinstance(item, str):
                continue
            try:
                result.add(normalize_telegram_user_id(item))
            except ValueError:
                continue
        return result

    async def _load_overrides(self) -> tuple[set[str], set[str]]:
        raw = await self.db.get_setting(self.STORAGE_KEY)
        if not raw:
            return set(), set()
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            logger.warning("Bot 管理员覆盖配置不是有效 JSON，按空覆盖处理")
            return set(), set()
        if not isinstance(payload, dict):
            logger.warning("Bot 管理员覆盖配置格式异常，按空覆盖处理")
            return set(), set()
        return (
            self._parse_id_set(payload.get("added")),
            self._parse_id_set(payload.get("revoked_env")),
        )

    async def _save_overrides(self, added: set[str], revoked_env: set[str]) -> None:
        payload = {
            "added": sorted(added, key=int),
            "revoked_env": sorted(revoked_env, key=int),
        }
        await self.db.set_setting(
            self.STORAGE_KEY,
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        )

    @staticmethod
    def _build_snapshot(
        env_ids: set[str],
        added: set[str],
        revoked_env: set[str],
    ) -> dict[str, object]:
        active = (env_ids - revoked_env) | added
        admins = []
        for user_id in sorted(active, key=int):
            from_env = user_id in env_ids and user_id not in revoked_env
            from_panel = user_id in added
            admins.append(
                {
                    "user_id": user_id,
                    "source": "env" if from_env else "panel",
                    "from_env": from_env,
                    "from_panel": from_panel,
                }
            )
        return {"admins": admins, "count": len(admins)}

    async def list_admins(self) -> dict[str, object]:
        async with self._lock:
            env_ids = self._env_ids()
            added, revoked_env = await self._load_overrides()
            return self._build_snapshot(env_ids, added, revoked_env)

    async def is_admin(self, user_id: object) -> bool:
        canonical = self._canonical_id(user_id)
        if not canonical:
            return False
        async with self._lock:
            env_ids = self._env_ids()
            added, revoked_env = await self._load_overrides()
            return canonical in ((env_ids - revoked_env) | added)

    async def add_admin(self, raw_user_id: object) -> dict[str, object]:
        user_id = normalize_telegram_user_id(raw_user_id)
        async with self._lock:
            env_ids = self._env_ids()
            added, revoked_env = await self._load_overrides()
            active = (env_ids - revoked_env) | added
            if user_id in active:
                raise ValueError("该 Telegram 用户 ID 已是 Bot 管理员")
            new_added = set(added)
            new_revoked_env = set(revoked_env)
            if user_id in env_ids:
                new_revoked_env.discard(user_id)
                source = "env"
            else:
                new_added.add(user_id)
                source = "panel"
            await self._save_overrides(new_added, new_revoked_env)
            snapshot = self._build_snapshot(env_ids, new_added, new_revoked_env)
            return {"user_id": user_id, "source": source, **snapshot}

    async def remove_admin(self, raw_user_id: object) -> dict[str, object]:
        user_id = normalize_telegram_user_id(raw_user_id)
        async with self._lock:
            env_ids = self._env_ids()
            added, revoked_env = await self._load_overrides()
            active = (env_ids - revoked_env) | added
            was_admin = user_id in active
            new_added = set(added)
            new_revoked_env = set(revoked_env)
            new_added.discard(user_id)
            if user_id in env_ids:
                new_revoked_env.add(user_id)
            changed = new_added != added or new_revoked_env != revoked_env
            if changed:
                await self._save_overrides(new_added, new_revoked_env)
            snapshot = self._build_snapshot(env_ids, new_added, new_revoked_env)
            return {"user_id": user_id, "removed": was_admin, **snapshot}
