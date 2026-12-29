import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest

from app.config import Settings
from app.db import Database

logger = logging.getLogger(__name__)


class BotChannelSyncService:
    """通过 Bot API 更新实时同步 Bot 管理频道，并分发 Bot 管理交互更新。"""

    def __init__(self, db: Database, settings: Settings, *, accounts=None):
        self.db = db
        self.accounts = accounts
        self.settings = settings
        self._offset_key = "bot_updates_offset"

    async def sync_once(
        self,
        timeout_seconds: int = 20,
        admin_service: Any = None,
    ) -> dict[str, Any]:
        if not self.settings.bot_token:
            return {"ok": False, "warning": "BOT_TOKEN 未配置，跳过 Bot 频道同步"}

        offset_value = await self.db.get_setting(self._offset_key)
        if offset_value is None or str(offset_value).strip() == "":
            # 首次启动不回放历史更新，直接快进到当前最新 offset，避免旧事件回灌。
            latest = await self._fetch_updates(offset=-1, timeout_seconds=0)
            next_offset = 0
            for item in latest:
                update_id = int(item.get("update_id", 0))
                if update_id >= next_offset:
                    next_offset = update_id + 1
            await self.db.set_setting(self._offset_key, str(next_offset))
            return {"ok": True, "bootstrap": True, "received": 0, "tracked_channels": 0}

        offset = int(offset_value) if offset_value.isdigit() else 0

        updates = await self._fetch_updates(offset=offset, timeout_seconds=timeout_seconds)
        if not updates:
            return {"ok": True, "received": 0, "tracked_channels": 0}

        max_update_id = offset
        tracked_channels = 0
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

        for item in updates:
            update_id = int(item.get("update_id", 0) or 0)
            if update_id >= max_update_id:
                max_update_id = update_id + 1

            payload = item.get("my_chat_member")
            if payload:
                try:
                    if await self._handle_my_chat_member(payload, now_iso):
                        tracked_channels += 1
                except Exception as exc:
                    logger.exception("同步 Bot 管理频道失败(update_id=%s): %s", update_id, exc)
                continue

            if admin_service is not None:
                try:
                    await admin_service.handle_update(item)
                except Exception as exc:
                    logger.exception("处理 Bot 管理更新失败(update_id=%s): %s", update_id, exc)

        await self.db.set_setting(self._offset_key, str(max_update_id))
        return {
            "ok": True,
            "received": len(updates),
            "tracked_channels": tracked_channels,
        }

    async def _handle_my_chat_member(self, payload: dict[str, Any], now_iso: str) -> bool:
        chat = payload.get("chat") or {}
        if chat.get("type") != "channel":
            return False

        chat_id = int(chat.get("id", 0) or 0)
        if not chat_id:
            return False

        title = (chat.get("title") or str(chat_id)).strip()
        username = str(chat.get("username") or "").strip().lstrip("@")
        status = ((payload.get("new_chat_member") or {}).get("status") or "").lower()
        active_bindings = await self.db.get_binding_by_channel(chat_id)
        is_admin = status in {"administrator", "creator"}
        is_left = status in {"left", "kicked"}

        # 新建频道由交接任务统一入池，迟到的提权事件也不能把已移出的频道加回来。
        if is_admin and self.accounts and (
            chat_id in self.accounts.channels or chat_id in self.db.dissolving
            or await self.accounts.store.dissolved(chat_id)
        ):
            return False

        if (is_left or not is_admin) and not active_bindings:
            await self.db.delete_channel(chat_id)
            return True

        await self.db.upsert_channel(
            chat_id=chat_id,
            title=title,
            # Bot 管理员事件只能发现候选，刷新核对主账号后才允许取用。
            is_standby=False,
            pending_standby=is_admin and not active_bindings,
            in_use=bool(active_bindings),
            admin_check_at=now_iso,
            username=username or None,
            username_checked=True,
        )
        return True

    async def _fetch_updates(self, offset: int, timeout_seconds: int) -> list[dict[str, Any]]:
        return await asyncio.to_thread(
            self._fetch_updates_sync,
            offset,
            timeout_seconds,
        )

    def _fetch_updates_sync(self, offset: int, timeout_seconds: int) -> list[dict[str, Any]]:
        payload = {
            "offset": offset,
            "timeout": timeout_seconds,
            "allowed_updates": ["my_chat_member", "message", "callback_query"],
        }
        body = json.dumps(payload).encode("utf-8")
        api_url = f"https://api.telegram.org/bot{self.settings.bot_token}/getUpdates"
        req = urlrequest.Request(
            api_url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlrequest.urlopen(req, timeout=timeout_seconds + 10) as resp:
                raw = resp.read().decode("utf-8")
        except urlerror.HTTPError as exc:
            error_text = ""
            try:
                payload = json.loads(exc.read().decode("utf-8", errors="ignore"))
                error_text = str(payload.get("description") or "").strip()
            except Exception:
                error_text = ""
            if int(exc.code) == 409 or "terminated by other" in error_text.lower():
                raise RuntimeError(
                    "Bot 更新监听冲突：同一个 Bot Token 正被其他程序轮询，请停止其他轮询实例"
                ) from exc
            raise RuntimeError(error_text or f"Bot 更新监听失败（HTTP {exc.code}）") from exc
        except Exception as exc:
            raise RuntimeError(f"Bot 更新监听网络异常：{exc}") from exc
        data = json.loads(raw)
        if not data.get("ok"):
            error_text = data.get("description") or "Bot 更新监听请求失败"
            if "409" in str(error_text) or "terminated by other" in str(error_text).lower():
                raise RuntimeError("Bot 更新监听冲突：请确认没有其他进程占用该 Bot Token")
            raise RuntimeError(error_text)
        result = data.get("result") or []
        return [item for item in result if isinstance(item, dict)]
