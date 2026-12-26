import asyncio
import json
import re

from app.config import Settings
from app.db import Database

MAX_TELEGRAM_USER_ID = (1 << 52) - 1
_USER_ID_PATTERN = re.compile(r"^[1-9][0-9]{0,15}$")


def normalize_telegram_user_id(raw: object) -> str:
    """校验 Telegram 正用户数字 ID（ASCII 字符串），前后端规则保持一致。"""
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
    """合并环境变量与面板覆盖记录；启动加载一次，之后在内存中读取有效名单。"""

    STORAGE_KEY = "bot_admin.overrides"

    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings
        self._write_lock = asyncio.Lock()
        self._env_ids: set[str] = set()
        self._added: set[str] = set()
        self._revoked_env: set[str] = set()
        self._effective_ids: set[str] = set()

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

    def _load_env_ids(self) -> set[str]:
        ids: set[str] = set()
        for value in self.settings.get_admin_ids():
            canonical = self._canonical_id(value)
            if canonical:
                ids.add(canonical)
        return ids

    @staticmethod
    def _parse_id_list(value: object, field: str) -> set[str]:
        if not isinstance(value, list):
            raise ValueError(f"Bot 管理员覆盖配置字段 {field} 必须是列表")
        result: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise ValueError(f"Bot 管理员覆盖配置字段 {field} 含非法 ID")
            try:
                result.add(normalize_telegram_user_id(item))
            except ValueError as exc:
                raise ValueError(f"Bot 管理员覆盖配置字段 {field} 含非法 ID：{item}") from exc
        return result

    async def _load_overrides(self) -> tuple[set[str], set[str]]:
        raw = await self.db.get_setting(self.STORAGE_KEY)
        if raw is None or not str(raw).strip():
            return set(), set()
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("Bot 管理员覆盖配置不是有效 JSON，请检查数据库 settings 表中的 bot_admin.overrides") from exc
        if not isinstance(payload, dict):
            raise ValueError("Bot 管理员覆盖配置必须是 JSON 对象")
        added = self._parse_id_list(payload.get("added", []), "added")
        revoked_env = self._parse_id_list(payload.get("revoked_env", []), "revoked_env")
        return added, revoked_env

    async def _save_overrides(self, added: set[str], revoked_env: set[str]) -> None:
        payload = {
            "added": sorted(added, key=int),
            "revoked_env": sorted(revoked_env, key=int),
        }
        await self.db.set_setting(
            self.STORAGE_KEY,
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        )

    def _refresh_effective_ids(self) -> None:
        self._effective_ids = (self._env_ids - self._revoked_env) | self._added

    async def load(self) -> None:
        """启动时读取一次环境变量与数据库覆盖记录；配置损坏时直接报错。"""
        env_ids = self._load_env_ids()
        added, revoked_env = await self._load_overrides()
        self._env_ids = env_ids
        self._added = added
        self._revoked_env = revoked_env
        self._refresh_effective_ids()

    def _snapshot(self) -> dict[str, object]:
        admins = []
        for user_id in sorted(self._effective_ids, key=int):
            from_env = user_id in self._env_ids and user_id not in self._revoked_env
            from_panel = user_id in self._added
            admins.append(
                {
                    "user_id": user_id,
                    "source": "env" if from_env else "panel",
                    "from_env": from_env,
                    "from_panel": from_panel,
                }
            )
        return {"admins": admins, "count": len(admins)}

    def list_admins(self) -> dict[str, object]:
        return self._snapshot()

    def is_admin(self, user_id: object) -> bool:
        canonical = self._canonical_id(user_id)
        return bool(canonical and canonical in self._effective_ids)

    async def add_admin(self, raw_user_id: object) -> dict[str, object]:
        user_id = normalize_telegram_user_id(raw_user_id)
        async with self._write_lock:
            if user_id in self._effective_ids:
                raise ValueError("该 Telegram 用户 ID 已是 Bot 管理员")
            new_added = set(self._added)
            new_revoked_env = set(self._revoked_env)
            if user_id in self._env_ids:
                new_revoked_env.discard(user_id)
            else:
                new_added.add(user_id)
            await self._save_overrides(new_added, new_revoked_env)
            self._added = new_added
            self._revoked_env = new_revoked_env
            self._refresh_effective_ids()
            source = "env" if user_id in self._env_ids and user_id not in new_revoked_env else "panel"
            return {"user_id": user_id, "source": source, **self._snapshot()}

    async def remove_admin(self, raw_user_id: object) -> dict[str, object]:
        user_id = normalize_telegram_user_id(raw_user_id)
        async with self._write_lock:
            was_admin = user_id in self._effective_ids
            new_added = set(self._added)
            new_added.discard(user_id)
            new_revoked_env = set(self._revoked_env)
            if user_id in self._env_ids:
                new_revoked_env.add(user_id)
            if new_added != self._added or new_revoked_env != self._revoked_env:
                await self._save_overrides(new_added, new_revoked_env)
                self._added = new_added
                self._revoked_env = new_revoked_env
                self._refresh_effective_ids()
            return {"user_id": user_id, "removed": was_admin, **self._snapshot()}
