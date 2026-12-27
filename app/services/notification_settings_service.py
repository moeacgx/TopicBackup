"""Telegram 通知目标设置：兼容环境变量，并支持面板持久化覆盖。"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Any

from app.config import Settings
from app.db import Database

logger = logging.getLogger(__name__)

MAX_CHAT_ID_ABS = 4_503_599_627_370_495
MAX_MESSAGE_THREAD_ID = 2_147_483_647
_CHAT_ID_RE = re.compile(r"-?[1-9][0-9]{0,15}")
_THREAD_ID_RE = re.compile(r"[1-9][0-9]{0,9}")


@dataclass(frozen=True, slots=True)
class NotificationTarget:
    chat_id: int | None = None
    message_thread_id: int | None = None
    source: str = "none"

    @classmethod
    def from_env(cls, settings: Settings) -> "NotificationTarget":
        if settings.notify_chat_id:
            return cls(chat_id=settings.notify_chat_id, source="env")
        return cls()

    @classmethod
    def from_panel(
        cls, *, chat_id: object, topic_enabled: bool, message_thread_id: object = ""
    ) -> "NotificationTarget":
        chat = validate_notify_chat_id(chat_id)
        thread = None
        if chat is not None and topic_enabled:
            thread = validate_notify_thread_id(message_thread_id)
            if thread is None:
                raise ValueError("开启话题模式时必须填写正整数话题 ID")
        return cls(chat_id=chat, message_thread_id=thread, source="panel")

    @property
    def enabled(self) -> bool:
        return self.chat_id is not None


def validate_notify_chat_id(raw: object) -> int | None:
    """校验通知群或频道 ID；空字符串表示明确关闭，返回 None。"""
    text = str(raw if raw is not None else "").strip()
    if not text:
        return None
    if not _CHAT_ID_RE.fullmatch(text):
        raise ValueError("请填写有效的数字 ID，保留开头的负号；留空可关闭通知")
    value = int(text)
    if abs(value) > MAX_CHAT_ID_ABS:
        raise ValueError(f"群或频道 ID 不能超过 {MAX_CHAT_ID_ABS}")
    return value


def validate_notify_thread_id(raw: object) -> int | None:
    """校验接收话题 ID；空字符串表示普通会话，返回 None。"""
    text = str(raw if raw is not None else "").strip()
    if not text:
        return None
    if not _THREAD_ID_RE.fullmatch(text):
        raise ValueError("请填写有效的正整数话题 ID")
    value = int(text)
    if value > MAX_MESSAGE_THREAD_ID:
        raise ValueError(f"接收话题 ID 不能超过 {MAX_MESSAGE_THREAD_ID}")
    return value


class NotificationSettingsService:
    """读取并持久化 Telegram 通知目标，供面板接口与发送入口共用。"""

    KEY_CHAT_ID = "notify.chat_id"
    KEY_MESSAGE_THREAD_ID = "notify.message_thread_id"
    SNAPSHOT_KEYS = (KEY_CHAT_ID, KEY_MESSAGE_THREAD_ID)

    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self._lock = asyncio.Lock()
        self._env_target = NotificationTarget.from_env(settings)
        self._target = self._env_target

    @property
    def target(self) -> NotificationTarget:
        return self._target

    def _parse_stored(self, raw: dict[str, str]) -> NotificationTarget:
        if not raw:
            return self._env_target
        # 面板同时写入两个键。目标残缺时停用，避免发往错误会话。
        try:
            chat_id = validate_notify_chat_id(raw[self.KEY_CHAT_ID])
            thread_raw = raw[self.KEY_MESSAGE_THREAD_ID]
            thread_id = validate_notify_thread_id(thread_raw)
            if thread_raw and thread_id is None:
                raise ValueError("话题 ID 无效")
        except (KeyError, ValueError) as exc:
            logger.error("已保存的 Telegram 通知目标无效，已停用通知：%s", exc)
            return NotificationTarget(source="panel")
        if chat_id is None:
            return NotificationTarget(source="panel")
        return NotificationTarget(
            chat_id=chat_id,
            message_thread_id=thread_id,
            source="panel",
        )

    async def load(self) -> NotificationTarget:
        async with self._lock:
            raw = await self.db.get_settings_map(self.SNAPSHOT_KEYS)
            self._target = self._parse_stored(raw)
            return self._target

    async def update(
        self,
        *,
        chat_id: object,
        topic_enabled: bool,
        message_thread_id: object = "",
    ) -> dict[str, Any]:
        target = NotificationTarget.from_panel(
            chat_id=chat_id, topic_enabled=topic_enabled, message_thread_id=message_thread_id
        )
        async with self._lock:
            await self.db.set_settings(
                {
                    self.KEY_CHAT_ID: str(target.chat_id or ""),
                    self.KEY_MESSAGE_THREAD_ID: str(target.message_thread_id or ""),
                }
            )
            self._target = target
            return self.to_dict()

    def to_dict(self) -> dict[str, Any]:
        target = self._target
        return {
            "enabled": target.enabled,
            "chat_id": "" if target.chat_id is None else str(target.chat_id),
            "topic_enabled": target.message_thread_id is not None,
            "message_thread_id": (
                ""
                if target.message_thread_id is None
                else str(target.message_thread_id)
            ),
            "source": target.source,
        }
