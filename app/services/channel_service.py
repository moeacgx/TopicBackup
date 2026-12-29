import asyncio
import json
import logging
from collections import defaultdict
from pathlib import Path
import re
import time
from datetime import datetime, timezone
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest

from telethon import errors as tg_errors
from telethon import functions
from telethon.tl import types as tl_types
from telethon.tl.types import Channel
from telethon.utils import get_peer_id

from app.db import Database
from app.services.bounded_client import fail_on_flood_wait
from app.services.channel_owners import ChannelOwners, public_channel, terms_restricted
from app.services.channel_usernames import (
    UsernameRuleError,
    describe_username_error,
    normalize_username_rule,
    render_username_candidate,
    topic_username_rule,
)
from app.services.notification_messages import channel_probe_message
from app.services.telegram_accounts import AccountIssue
from app.services.telegram_links import extract_public_username
from app.services.telegram_manager import TelegramManager

logger = logging.getLogger(__name__)


def is_channel_permission_error(error: Exception | str | None) -> bool:
    """兼容 Bot API 描述、实时发送异常和旧版保存的中文探测结果。"""
    text = f"{type(error).__name__} {error or ''}".lower()
    return not is_channel_unavailable_error(error) and any(marker in text for marker in (
        "chat_restricted", "chatrestrictederror", "chat_write_forbidden", "chatwriteforbiddenerror",
        "chat_admin_required", "chatadminrequirederror", "channel_private", "channelprivateerror",
        "not enough rights", "have no rights", "can't send messages", "forbidden",
        "you can't write in this chat", "you are restricted in this chat", "private channel",
        "the chat is restricted", "you lack permission", "chat admin privileges are required",
        "chat not found", "bot was kicked", "not a member of the channel chat",
        "bot 不在该频道", "bot 在该频道没有发言权限", "bot 在该频道无访问权限",
    ))


def is_channel_unavailable_error(error: Exception | str | None) -> bool:
    # 发帖失败也可能只是发送者没有权限，只有频道本身明确失效才允许自动换绑。
    text = f"{type(error).__name__} {error or ''}".lower()
    return any(marker in text for marker in (
        "channelinvaliderror", "channel_invalid", "channelpublicgroupnaerror", "channel_public_group_na",
        "channel was deleted", "chat was deleted", "channel has been deleted",
        "violates the telegram terms of service", "violated telegram's terms of service",
        "channel was banned", "channel has been banned", "channel_deleted", "频道因违反服务条款被限制",
    ))


class ChannelService:
    def __init__(self, db: Database, telegram: TelegramManager, *, owners: ChannelOwners | None = None):
        self.db = db
        self.telegram = telegram
        self.owners = owners
        self._pending_channel_usernames: dict[int, dict[str, Any]] = {}
        self._standby_checks: dict[int, tuple[float, str]] = {}
        # 不同话题可能同时选中同一备用频道，资料同步和取用需要与自动换绑互斥。
        self.standby_locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._dialogs_checked_at = {}

    def publisher(self, chat_id: int) -> TelegramManager:
        return self.owners.accounts.publisher(chat_id) if self.owners else self.telegram

    def mark_handover_ready(self, chat_id: int) -> None:
        self._standby_checks[chat_id] = (time.monotonic(), "")

    def forget_channel(self, chat_id: int) -> None:
        self._standby_checks.pop(chat_id, None)
        self._pending_channel_usernames.pop(chat_id, None)

    async def user_channel(self, client, chat_id: int) -> Channel:
        """私有频道没有公开用户名，只能用当前用户自己的会话取得访问凭据。"""
        try:
            channel = await client.get_entity(chat_id)
        except ValueError:
            # 首次登录可能没有实体缓存。完整遍历后短时间内避免为每个缺失频道重复拉取。
            checked = self._dialogs_checked_at.get(client)
            if checked and time.monotonic() - checked < 60:
                raise
            async for dialog in client.iter_dialogs():
                if dialog.id == chat_id:
                    channel = dialog.entity
                    break
            else:
                self._dialogs_checked_at[client] = time.monotonic()
                raise
        if not isinstance(channel, Channel) or not channel.broadcast or get_peer_id(channel) != chat_id:
            raise ValueError("当前用户无法访问目标频道")
        return channel

    async def user_post_issue(self, chat_id: int) -> str:
        """发布号能读取公开频道，也可能尚未加入或没有发帖权限。"""
        actor = "发布号" if self.owners and chat_id in self.owners.accounts.channels else "主账号"
        try:
            with fail_on_flood_wait():
                async with asyncio.timeout(20), self.publisher(chat_id).user_session() as client:
                    channel = await self.user_channel(client, chat_id)
        except AccountIssue as exc:
            return str(exc)
        except (ValueError, tg_errors.UserNotParticipantError, tg_errors.ChannelPrivateError):
            return f"{actor}未加入或无法访问该频道，请先加入并授予发布消息权限"
        if channel.left:
            return f"{actor}尚未加入该频道，请先加入并授予发布消息权限"
        if not channel.creator and not (channel.admin_rights and channel.admin_rights.post_messages):
            return f"{actor}已加入，请授予发布消息权限"
        return ""

    async def _standby_issue(self, chat_id: int) -> str:
        """Bot 负责探测及改资料，登录的用户负责历史克隆和实时发帖。"""
        actor = "Bot"
        try:
            with fail_on_flood_wait():
                async with asyncio.timeout(20):
                    bot_channel = await self.telegram.bot_client.get_entity(chat_id)
                    if getattr(bot_channel, "left", False):
                        return "请先将 Bot 加入频道并设为管理员"
                    rights = getattr(bot_channel, "admin_rights", None)
                    if not getattr(bot_channel, "creator", False):
                        if not rights or not rights.post_messages:
                            return "请授予 Bot 发布消息权限"
                        if not rights.change_info:
                            return "请授予 Bot 修改频道信息权限"
            actor = "发布号" if self.owners and chat_id in self.owners.accounts.channels else "主账号"
            issue = await self.user_post_issue(chat_id)
            if issue:
                return issue
        except (TimeoutError, ConnectionError):
            return f"{actor}权限检查超时，请稍后重试"
        except tg_errors.FloodWaitError:
            return f"{actor}请求过于频繁，请稍后重试"
        except Exception as exc:
            message = self._friendly_channel_access_error(exc, actor)
            if message and message != str(exc).strip():
                return message
            return f"请确认{actor}已加入该频道并具有管理员权限"
        await self.db.mark_channel_last_seen(
            chat_id, title=bot_channel.title, username=extract_public_username(bot_channel),
            username_checked=True,
        )
        return ""

    async def _record_standby_check(self, chat_id: int, issue: str) -> None:
        await self.db.set_standby_ready(chat_id, ready=not issue)
        self._standby_checks[chat_id] = (time.monotonic(), issue)

    async def check_selected_standby(self, chat_id: int) -> tuple[bool, str | None]:
        if not any(row["chat_id"] == chat_id for row in await self.list_standby()):
            return False, "该备用频道已被占用、移除或权限待核对，请重新选择"
        issue = await self._standby_issue(chat_id)
        if not issue:
            ok, error = await self.check_channel_access(chat_id)
            if ok:
                return True, None
            issue = f"发帖探测失败：{error}"
        await self._record_standby_check(chat_id, issue)
        return False, issue

    async def next_ready_standby(self, should_stop) -> int | None:
        for row in await self.db.list_standby_channels(include_pending=True):
            chat_id = int(row["chat_id"])
            if self.standby_locks[chat_id].locked():
                continue
            checked_at, issue = self._standby_checks.get(chat_id, (0, ""))
            # 等待备用频道的任务每两秒都会被领取，避免反复探测同一个受限频道。
            if issue and time.monotonic() - checked_at < 60:
                continue
            if await should_stop():
                return None
            issue = await self._standby_issue(chat_id)
            if not issue:
                if await should_stop():
                    return None
                # 仅在准备取用时沿用绑定的发送探测，刷新备用池不向频道发消息。
                ok, error = await self.check_channel_access(chat_id)
                if ok:
                    await self.db.set_standby_ready(chat_id, ready=True)
                    self._standby_checks.pop(chat_id, None)
                    return chat_id
                issue = f"发帖探测失败：{error}"
            await self._record_standby_check(chat_id, issue)
            logger.warning("跳过备用频道，保留在池中: channel=%s reason=%s", chat_id, issue)
            if self.is_transient_probe_error_text(issue):
                break
        return None

    async def refresh_standby_channels(self) -> dict[str, Any]:
        if not await self.telegram.is_bot_authorized():
            self._standby_checks.clear()
            return {
                "scanned_channels": 0,
                "discovered": 0,
                "checked_permissions": 0,
                "skipped_permission_checks": 0,
                "standby_count": 0,
                "warning": "Bot 未登录，无法校验备用频道权限",
            }

        standby_channels = await self.db.list_standby_channels(include_pending=True)
        managed_pool = self.owners and any(row['chat_id'] in self.owners.accounts.channels for row in standby_channels)
        if standby_channels and not managed_pool and not await self.telegram.is_user_authorized():
            self._standby_checks.clear()
            return {
                "scanned_channels": 0,
                "standby_count": 0,
                "warning": "请先登录 Telegram 用户账号，再检查备用频道权限",
            }
        self._dialogs_checked_at.clear()
        for row in standby_channels:
            chat_id = int(row["chat_id"])
            issue = await self._standby_issue(chat_id)
            checked_at, previous = self._standby_checks.get(chat_id, (0, ""))
            # 只读权限检查无法推翻刚发生的实际发帖失败。
            if not issue and previous.startswith("发帖探测失败") and time.monotonic() - checked_at < 60:
                continue
            await self._record_standby_check(chat_id, issue)

        current = await self.list_standby(include_pending=True)
        ready = sum(row["is_standby"] == 1 for row in current)
        return {
            "scanned_channels": len(standby_channels),
            "discovered": len(current),
            "removed": 0,
            "checked_permissions": len(standby_channels),
            "skipped_permission_checks": 0,
            "standby_count": ready,
            "blocked": len(current) - ready,
        }

    async def add_standby_channels_batch(self, refs_text: str) -> dict[str, Any]:
        if not await self.telegram.is_bot_authorized():
            raise RuntimeError("Bot 未登录，无法添加备用频道")
        await self.telegram.ensure_bot_connected()

        refs = [line.strip() for line in (refs_text or "").splitlines() if line.strip()]
        if not refs:
            return {
                "ok": True,
                "added": 0,
                "updated": 0,
                "failed": [],
                "standby_count": len(await self.db.list_standby_channels()),
            }

        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        added = 0
        updated = 0
        failed: list[dict[str, str]] = []
        visited: set[str] = set()

        for ref in refs:
            if ref in visited:
                continue
            visited.add(ref)

            try:
                entity = await self.telegram.resolve_chat(ref, prefer_user=False)
                if not isinstance(entity, Channel) or not getattr(entity, "broadcast", False):
                    raise ValueError("仅支持频道，且必须是 Bot 可访问的频道")

                chat_id = int(get_peer_id(entity))
                self.publisher(chat_id)
                title = (getattr(entity, "title", None) or str(chat_id)).strip()
                username = extract_public_username(entity)
                if not entity.creator and not entity.admin_rights:
                    raise ValueError("Bot 不是该频道管理员，请先在 Telegram 里设置 Bot 为管理员")

                active_bindings = await self.db.get_binding_by_channel(chat_id)
                if active_bindings:
                    raise ValueError("频道已绑定话题，不能作为备用频道")
                issue = await self._standby_issue(chat_id)
                existed = await self.db.get_channel(chat_id)
                saved = await self.db.upsert_channel(
                    chat_id=chat_id,
                    title=title,
                    is_standby=not issue,
                    pending_standby=bool(issue),
                    admin_check_at=now_iso,
                    username=username or None,
                    username_checked=True,
                )
                if not saved["is_standby"] or saved["in_use"]:
                    raise ValueError("频道已被占用，请刷新后核对")
                self._standby_checks[chat_id] = (time.monotonic(), issue)
                if issue:
                    failed.append({"ref": ref, "error": f"已列为待核对，{issue}"})
                elif existed:
                    updated += 1
                else:
                    added += 1
            except Exception as exc:
                failed.append({"ref": ref, "error": str(exc)})

        return {
            "ok": True,
            "added": added,
            "updated": updated,
            "failed": failed,
            "standby_count": len(await self.db.list_standby_channels()),
        }

    async def remove_standby_channel(self, chat_id: int) -> dict[str, Any]:
        channel_row = await self.db.get_channel(chat_id)
        if not channel_row:
            return {
                "ok": False,
                "removed": False,
                "error": f"频道不存在: {chat_id}",
            }

        active_bindings = await self.db.get_binding_by_channel(chat_id)
        if active_bindings or int(channel_row.get("in_use", 0)) == 1:
            return {
                "ok": False,
                "removed": False,
                "error": f"频道 {chat_id} 正在绑定使用，不能从备用池删除",
            }

        if int(channel_row.get("is_standby", 0)) not in (1, 2):
            return {
                "ok": False,
                "removed": False,
                "error": f"频道 {chat_id} 不在备用池",
            }

        await self.db.delete_channel(chat_id)
        self._standby_checks.pop(chat_id, None)
        return {
            "ok": True,
            "removed": True,
            "chat_id": chat_id,
            "standby_count": len(await self.db.list_standby_channels()),
        }

    async def remove_standby_channels_batch(self, chat_ids: list[int]) -> dict[str, Any]:
        removed = 0
        failed: list[dict[str, Any]] = []
        seen: set[int] = set()

        for raw_id in chat_ids:
            chat_id = int(raw_id)
            if chat_id in seen:
                continue
            seen.add(chat_id)
            result = await self.remove_standby_channel(chat_id)
            if result.get("ok"):
                removed += 1
            else:
                failed.append(
                    {
                        "chat_id": chat_id,
                        "error": str(result.get("error") or "删除失败"),
                    }
                )

        return {
            "ok": True,
            "removed": removed,
            "failed": failed,
            "standby_count": len(await self.db.list_standby_channels()),
        }

    async def clear_standby_channels(self) -> dict[str, Any]:
        channels_before = await self.db.list_channels()
        count = sum(1 for row in channels_before if int(row.get("in_use", 0)) == 0)
        if count > 0:
            await self.db.clear_standby_channels()
        self._standby_checks.clear()
        return {
            "ok": True,
            "cleared": count,
            "standby_count": len(await self.db.list_standby_channels()),
        }

    @staticmethod
    def _is_not_modified_error(exc: Exception) -> bool:
        low = str(exc).lower()
        return (
            "not modified" in low
            or "wasn't modified" in low
            or "chat_not_modified" in low
        )

    @staticmethod
    def _friendly_channel_profile_error(exc: Exception, action: str) -> str:
        text = str(exc).strip()
        low = text.lower()
        if isinstance(exc, tg_errors.ChatAdminRequiredError) or "chatadminrequirederror" in low:
            return f"Bot 不是该频道管理员，无法更新频道{action}"
        if "chat_restricted" in low:
            return f"频道受限，无法更新频道{action}"
        if "channelprivateerror" in low or isinstance(exc, tg_errors.ChannelPrivateError):
            return f"频道不可访问，无法更新频道{action}"
        if "not enough rights" in low or "have no rights" in low:
            return f"Bot 权限不足，无法更新频道{action}"
        return text or f"更新频道{action}失败"

    def _resolve_topic_avatar_file(self, avatar_path: str | None) -> Path | None:
        name = str(avatar_path or "").strip()
        if not name:
            return None
        safe_name = Path(name).name
        if safe_name != name:
            return None
        return Path(self.telegram.settings.topic_avatar_dir) / safe_name

    async def rename_channel(self, channel_chat_id: int, new_title: str) -> None:
        entity = await self.telegram.bot_client.get_entity(channel_chat_id)
        try:
            await self.telegram.bot_client(
                functions.channels.EditTitleRequest(
                    channel=entity,
                    title=(new_title or "未命名话题")[:128],
                )
            )
        except Exception as exc:
            if not self._is_not_modified_error(exc):
                raise RuntimeError(self._friendly_channel_profile_error(exc, "标题")) from exc
        await self.db.mark_channel_last_seen(channel_chat_id, title=(new_title or "未命名话题")[:128])

    async def set_channel_avatar(self, channel_chat_id: int, avatar_path: str) -> None:
        avatar_file = self._resolve_topic_avatar_file(avatar_path)
        if avatar_file is None or not avatar_file.exists():
            raise RuntimeError("频道头像文件不存在，请重新上传")

        raw_bytes = await asyncio.to_thread(avatar_file.read_bytes)
        if not raw_bytes:
            raise RuntimeError("频道头像文件为空，请重新上传")

        entity = await self.telegram.bot_client.get_entity(channel_chat_id)
        try:
            uploaded = await self.telegram.bot_client.upload_file(raw_bytes, file_name=avatar_file.name)
            await self.telegram.bot_client(
                functions.channels.EditPhotoRequest(
                    channel=entity,
                    photo=tl_types.InputChatUploadedPhoto(file=uploaded),
                )
            )
        except Exception as exc:
            if not self._is_not_modified_error(exc):
                raise RuntimeError(self._friendly_channel_profile_error(exc, "头像")) from exc

    async def apply_topic_profile(
        self,
        channel_chat_id: int,
        topic_title: str,
        topic_avatar_path: str | None = None,
        *,
        recovery_queue_id: int | None = None,
    ) -> dict[str, bool]:
        await self.rename_channel(channel_chat_id, topic_title)
        avatar_applied = False
        if str(topic_avatar_path or "").strip():
            await self.set_channel_avatar(channel_chat_id, topic_avatar_path)
            avatar_applied = True
        if recovery_queue_id is not None:
            await self.db.mark_recovery_profile_applied(recovery_queue_id, channel_chat_id)
        return {"title_applied": True, "avatar_applied": avatar_applied}

    async def _persist_channel_username(self, channel_chat_id: int, username: str) -> None:
        updater = getattr(self.db, "set_channel_username", None)
        if callable(updater):
            await updater(channel_chat_id, username)
            return
        marker = getattr(self.db, "mark_channel_last_seen", None)
        if callable(marker):
            await marker(channel_chat_id, username=username, username_checked=True)
            return
        raise RuntimeError("数据库不支持保存频道用户名")

    @staticmethod
    def _stopped_username_result(
        previous_username: str,
        attempts: int,
    ) -> dict[str, Any]:
        return {
            "attempted": bool(attempts),
            "ok": False,
            "changed": False,
            "skipped": False,
            "stopped": True,
            "username": previous_username or None,
            "previous_username": previous_username or None,
            "attempts": attempts,
            "reason_code": "stopped",
            "message": "任务已停止，未继续修改频道用户名",
            "local_saved": True,
            "storage_error": "",
        }

    def _remember_pending_username(
        self,
        channel_chat_id: int,
        rule: dict[str, Any],
        result: dict[str, Any],
    ) -> dict[str, Any]:
        self._pending_channel_usernames[int(channel_chat_id)] = {
            "rule": dict(rule),
            "result": dict(result),
        }
        return result

    async def sync_confirmed_channel_username(
        self,
        channel_chat_id: int,
        username: str,
    ) -> dict[str, Any]:
        """Telegram 已确认改名但本地写入失败时，仅补写数据库，不再次请求改名。"""
        normalized = str(username or "").strip().lstrip("@")
        if not normalized:
            return {
                "ok": False,
                "local_saved": False,
                "storage_error": "缺少已确认的频道用户名",
            }
        try:
            await self._persist_channel_username(channel_chat_id, normalized)
        except Exception as exc:
            logger.warning(
                "补写已确认频道用户名失败: channel=%s username=@%s reason=%s",
                channel_chat_id,
                normalized,
                exc,
            )
            return {
                "ok": False,
                "local_saved": False,
                "storage_error": str(exc),
            }
        self._pending_channel_usernames.pop(int(channel_chat_id), None)
        return {"ok": True, "local_saved": True, "storage_error": ""}

    async def set_channel_username(
        self,
        channel_chat_id: int,
        rule: dict[str, Any],
        *,
        current_username: str | None = None,
        base_seconds: int | None = None,
        first_candidate: str | None = None,
        channel_entity: Any | None = None,
        should_stop: Any | None = None,
    ) -> dict[str, Any]:
        """按话题规则设置频道公开用户名；仅明确被占用时重试，其余错误立即停止。"""
        normalized_rule = normalize_username_rule(
            enabled=bool((rule or {}).get("enabled")),
            pattern=(rule or {}).get("pattern"),
            retries=(rule or {}).get("retries"),
        )
        previous_username = str(current_username or "").strip().lstrip("@")
        if not previous_username and first_candidate is None:
            getter = getattr(self.db, "get_channel", None)
            if callable(getter):
                row = await getter(channel_chat_id)
                previous_username = str((row or {}).get("username") or "").strip().lstrip("@")

        pending_entry = self._pending_channel_usernames.get(int(channel_chat_id))
        if pending_entry and pending_entry.get("rule") == normalized_rule and (
            first_candidate is None or pending_entry["result"].get("username") == first_candidate
        ):
            pending_result = dict(pending_entry.get("result") or {})
            sync_result = await self.sync_confirmed_channel_username(
                channel_chat_id,
                str(pending_result.get("username") or ""),
            )
            if sync_result.get("ok"):
                pending_result.update(
                    local_saved=True,
                    storage_error="",
                    reason_code="",
                    message="本地频道链接已补写同步",
                )
            else:
                pending_result.update(
                    local_saved=False,
                    storage_error=str(
                        sync_result.get("storage_error")
                        or pending_result.get("storage_error")
                        or ""
                    ),
                )
            return pending_result

        if not normalized_rule["enabled"]:
            return {
                "attempted": False,
                "ok": True,
                "changed": False,
                "skipped": True,
                "username": previous_username or None,
                "previous_username": previous_username or None,
                "attempts": 0,
                "reason_code": "",
                "message": "",
                "local_saved": True,
                "storage_error": "",
            }

        options = dict(
            base_seconds=base_seconds, first_candidate=first_candidate, should_stop=should_stop,
        )
        managed = self.owners.accounts.channels.get(channel_chat_id) if self.owners else None
        if not managed:
            return await self._update_username(
                channel_chat_id, normalized_rule, previous_username, self.telegram.user_client, channel_entity, **options
            )
        receiver_id = managed['receiver_id']
        try:
            if managed['step'] != 'done':
                raise AccountIssue("频道交接尚未完成")
            async with self.owners.username_target(channel_chat_id, receiver_id) as (client, channel, ids):
                result = await self._update_username(
                    channel_chat_id, normalized_rule, extract_public_username(channel), client, channel, **options
                )
                if result['ok'] and not public_channel(channel) and channel_chat_id not in ids:
                    try:
                        await self.owners.store.record_publication(receiver_id, len(ids) + 1)
                    except Exception:
                        logger.warning("用户名已更新，接收号名额待刷新：%s", receiver_id)
                return result
        except AccountIssue as exc:
            return {
                "attempted": True, "ok": False, "changed": False, "skipped": False,
                "username": previous_username or None, "previous_username": previous_username or None,
                "attempts": 0, "reason_code": exc.code, "message": str(exc),
                "local_saved": True, "storage_error": "",
            }

    async def _update_username(
        self, channel_chat_id, normalized_rule, previous_username, user_client, channel_entity,
        *, base_seconds, first_candidate, should_stop,
    ) -> dict[str, Any]:
        base = int(base_seconds) if base_seconds is not None else int(time.time())
        channel_arg: Any = channel_entity
        if channel_arg is None:
            get_entity = getattr(user_client, "get_entity", None)
            if callable(get_entity):
                try:
                    channel_arg = await get_entity(channel_chat_id)
                except Exception:
                    channel_arg = channel_chat_id
            else:
                channel_arg = channel_chat_id

        tried: set[str] = set()
        attempts = 0
        max_retries = int(normalized_rule["retries"])
        for attempt in range(max_retries + 1):
            if should_stop is not None and await should_stop():
                return self._stopped_username_result(previous_username, attempts)
            try:
                if attempt == 0 and first_candidate is not None:
                    candidate = first_candidate
                else:
                    candidate = render_username_candidate(
                        normalized_rule,
                        seconds=base + attempt,
                        avoid=tried,
                    )
            except UsernameRuleError as exc:
                message = str(exc) or "用户名规则无效"
                logger.warning(
                    "自动设置用户名生成候选失败: channel=%s attempt=%s reason=%s",
                    channel_chat_id,
                    attempt + 1,
                    message,
                )
                return {
                    "attempted": bool(attempts),
                    "ok": False,
                    "changed": False,
                    "skipped": False,
                    "username": previous_username or None,
                    "previous_username": previous_username or None,
                    "attempts": attempts,
                    "reason_code": "invalid",
                    "message": f"用户名候选生成失败：{message}",
                    "local_saved": True,
                    "storage_error": "",
                }

            tried.add(candidate)
            attempts += 1
            try:
                with fail_on_flood_wait():
                    rpc_result = await user_client(
                        functions.channels.UpdateUsernameRequest(
                            channel=channel_arg,
                            username=candidate,
                        )
                    )
            except Exception as exc:
                reason_code, reason_text = describe_username_error(exc)
                if reason_code == "not_modified":
                    try:
                        await self._persist_channel_username(channel_chat_id, candidate)
                    except Exception as persist_exc:
                        logger.warning(
                            "频道用户名已是目标值但保存记录失败: channel=%s username=@%s reason=%s",
                            channel_chat_id,
                            candidate,
                            persist_exc,
                        )
                        result = {
                            "attempted": True,
                            "ok": True,
                            "changed": candidate != previous_username,
                            "skipped": False,
                            "username": candidate,
                            "previous_username": previous_username or None,
                            "attempts": attempts,
                            "reason_code": "storage_failed",
                            "message": f"Telegram 已确认频道用户名为 @{candidate}，但保存本地频道链接失败：{persist_exc}",
                            "local_saved": False,
                            "storage_error": str(persist_exc),
                            "candidate": candidate,
                        }
                        return self._remember_pending_username(
                            channel_chat_id,
                            normalized_rule,
                            result,
                        )
                    self._pending_channel_usernames.pop(int(channel_chat_id), None)
                    return {
                        "attempted": True,
                        "ok": True,
                        "changed": candidate != previous_username,
                        "skipped": False,
                        "username": candidate,
                        "previous_username": previous_username or None,
                        "attempts": attempts,
                        "reason_code": "",
                        "message": "频道用户名已是目标值",
                        "local_saved": True,
                        "storage_error": "",
                    }

                if reason_code == "occupied" and attempt < max_retries:
                    logger.info(
                        "自动设置用户名遇到重名，改用下一个候选: channel=%s username=@%s attempt=%s/%s",
                        channel_chat_id,
                        candidate,
                        attempt + 1,
                        max_retries + 1,
                    )
                    continue

                if reason_code == "occupied":
                    reason_text = (
                        f"用户名 @{candidate} 已被占用，额外重试 {max_retries} 次后仍失败"
                    )
                logger.warning(
                    "自动设置用户名失败: channel=%s attempt=%s code=%s reason=%s",
                    channel_chat_id,
                    attempts,
                    reason_code,
                    reason_text,
                )
                return {
                    "attempted": True,
                    "ok": False,
                    "changed": False,
                    "skipped": False,
                    "username": previous_username or None,
                    "previous_username": previous_username or None,
                    "attempts": attempts,
                    "reason_code": reason_code,
                    "message": reason_text,
                    "candidate": candidate,
                    "local_saved": True,
                    "storage_error": "",
                }

            if rpc_result is False:
                return {
                    "attempted": True,
                    "ok": False,
                    "changed": False,
                    "skipped": False,
                    "username": previous_username or None,
                    "previous_username": previous_username or None,
                    "attempts": attempts,
                    "reason_code": "not_confirmed",
                    "message": f"Telegram 未确认频道用户名 @{candidate} 的修改（返回 False），已保留原记录",
                    "candidate": candidate,
                    "local_saved": True,
                    "storage_error": "",
                }

            try:
                await self._persist_channel_username(channel_chat_id, candidate)
            except Exception as exc:
                logger.exception(
                    "频道用户名已更新但保存数据库失败: channel=%s username=@%s",
                    channel_chat_id,
                    candidate,
                )
                result = {
                    "attempted": True,
                    "ok": True,
                    "changed": candidate != previous_username,
                    "skipped": False,
                    "username": candidate,
                    "previous_username": previous_username or None,
                    "attempts": attempts,
                    "reason_code": "storage_failed",
                    "message": f"Telegram 已确认频道用户名改为 @{candidate}，但保存本地频道链接失败：{exc}",
                    "local_saved": False,
                    "storage_error": str(exc),
                    "candidate": candidate,
                }
                return self._remember_pending_username(
                    channel_chat_id,
                    normalized_rule,
                    result,
                )
            changed = candidate != previous_username
            self._pending_channel_usernames.pop(int(channel_chat_id), None)
            logger.info(
                "频道用户名设置成功: channel=%s username=@%s changed=%s attempts=%s",
                channel_chat_id,
                candidate,
                changed,
                attempts,
            )
            return {
                "attempted": True,
                "ok": True,
                "changed": changed,
                "skipped": False,
                "username": candidate,
                "previous_username": previous_username or None,
                "attempts": attempts,
                "reason_code": "",
                "message": "频道用户名已是目标值" if not changed else f"频道用户名已更新为 @{candidate}",
                "local_saved": True,
                "storage_error": "",
            }

        return {
            "attempted": True,
            "ok": False,
            "changed": False,
            "skipped": False,
            "username": previous_username or None,
            "previous_username": previous_username or None,
            "attempts": attempts,
            "reason_code": "occupied",
            "message": "候选用户名已用尽",
            "local_saved": True,
            "storage_error": "",
        }

    async def apply_auto_username(
        self,
        topic: dict[str, Any] | None,
        channel_chat_id: int,
        *,
        current_username: str | None = None,
        channel_entity: Any | None = None,
        should_stop: Any | None = None,
    ) -> dict[str, Any]:
        rule = topic_username_rule(topic)
        if not rule["enabled"]:
            return {
                "attempted": False,
                "ok": True,
                "changed": False,
                "skipped": True,
                "username": current_username or None,
                "previous_username": current_username or None,
                "attempts": 0,
                "reason_code": "",
                "message": "",
                "local_saved": True,
                "storage_error": "",
            }
        return await self.set_channel_username(
            channel_chat_id,
            rule,
            current_username=current_username,
            channel_entity=channel_entity,
            should_stop=should_stop,
        )

    @staticmethod
    def _friendly_channel_access_error(exc: Exception, actor: str) -> str:
        text = str(exc).strip()
        low = text.lower()
        if isinstance(exc, tg_errors.UserNotParticipantError) or (
            "not a member of the specified megagroup or channel" in low
            and "getparticipantrequest" in low
        ):
            return f"{actor}不在该频道里，请先加入频道并确保具备管理员权限"
        if isinstance(exc, tg_errors.ChatAdminRequiredError) or "chatadminrequirederror" in low:
            return f"{actor}不是该频道管理员，请先授予管理员权限后再绑定"
        if isinstance(exc, tg_errors.ChannelPrivateError) or "channelprivateerror" in low:
            return f"该频道当前不可访问，请确认 {actor} 仍在频道中且具备访问权限"
        if isinstance(exc, tg_errors.ChannelInvalidError) or "channelinvaliderror" in low:
            return "频道无效，请检查频道 ID/@用户名/链接是否正确"
        if "could not find the input entity for peerchannel" in low:
            return f"{actor}当前会话未找到该频道实体缓存，请先在 Telegram 客户端打开该频道后重试"
        if "auth key unregistered" in low or "unauthorized" in low:
            return f"{actor}未登录，无法校验该频道权限"
        return text

    @staticmethod
    def _friendly_bot_probe_error(exc: Exception) -> str:
        text = str(exc).strip()
        low = text.lower()
        if is_channel_unavailable_error(exc):
            return text
        if "chat_restricted" in low:
            return "Bot 在该频道发送受限（CHAT_RESTRICTED），请核对管理员的发布消息权限"
        if "bot token" in low and "未配置" in low:
            return "BOT_TOKEN 未配置，无法执行频道探测"
        if "chat not found" in low or "bot was kicked" in low or "not a member of the channel chat" in low:
            return "Bot 不在该频道里，或已被移出频道"
        if "not enough rights" in low or "have no rights" in low or "can't send messages" in low:
            return "Bot 在该频道没有发言权限"
        if "forbidden" in low:
            return "Bot 在该频道无访问权限"
        if "too many requests" in low or "retry after" in low:
            return "Bot 请求过于频繁，请稍后重试"
        if "timed out" in low or "timeout" in low:
            return "Bot 探测请求超时，请稍后重试"
        if "temporary failure" in low or "temporarily unavailable" in low:
            return "Bot 探测网络临时异常，请稍后重试"
        return text

    @staticmethod
    def _extract_retry_after_seconds(exc: Exception) -> int:
        text = str(exc).lower()
        matched = re.search(r"retry after\s+(\d+)", text)
        if not matched:
            return 0
        try:
            return int(matched.group(1))
        except Exception:
            return 0

    @staticmethod
    def is_transient_probe_error_text(error_text: str | None) -> bool:
        low = str(error_text or "").lower()
        if not low:
            return False
        transient_keywords = (
            "retry after",
            "too many requests",
            "请求过于频繁",
            "超时",
            "网络临时异常",
            "timed out",
            "timeout",
            "temporary failure",
            "temporarily unavailable",
            "service unavailable",
            "bad gateway",
            "gateway timeout",
            "connection reset",
            "network is unreachable",
            "name or service not known",
            "http 429",
            "http 502",
            "http 503",
            "http 504",
        )
        return any(word in low for word in transient_keywords)

    @staticmethod
    def _extract_bot_api_http_error(http_exc: urlerror.HTTPError) -> str:
        status_code = int(getattr(http_exc, "code", 0) or 0)
        reason = str(getattr(http_exc, "reason", "") or "").strip()
        try:
            raw = http_exc.read().decode("utf-8", errors="ignore")
            payload = json.loads(raw)
            description = str(payload.get("description") or "").strip()
            retry_after = int(((payload.get("parameters") or {}).get("retry_after") or 0))
            if description:
                if retry_after > 0 and "retry after" not in description.lower():
                    return f"{description} (retry after {retry_after})"
                return description
        except Exception:
            pass

        if status_code and reason:
            return f"HTTP {status_code}: {reason}"
        if status_code:
            return f"HTTP {status_code}"
        return str(http_exc)

    async def _bot_api_request(
        self,
        method: str,
        payload: dict[str, Any],
        timeout_seconds: int = 12,
    ) -> Any:
        return await asyncio.to_thread(
            self._bot_api_request_sync,
            method,
            payload,
            timeout_seconds,
        )

    def _bot_api_request_sync(
        self,
        method: str,
        payload: dict[str, Any],
        timeout_seconds: int,
    ) -> Any:
        bot_token = str(self.telegram.settings.bot_token or "").strip()
        if not bot_token:
            raise RuntimeError("BOT_TOKEN 未配置")

        api_url = f"https://api.telegram.org/bot{bot_token}/{method}"
        body = json.dumps(payload).encode("utf-8")
        req = urlrequest.Request(
            api_url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlrequest.urlopen(req, timeout=timeout_seconds) as resp:
                raw = resp.read().decode("utf-8")
        except urlerror.HTTPError as http_exc:
            raise RuntimeError(self._extract_bot_api_http_error(http_exc)) from http_exc
        except urlerror.URLError as net_exc:
            reason = str(getattr(net_exc, "reason", "") or "").strip()
            raise RuntimeError(reason or "Bot 接口网络请求失败") from net_exc
        data = json.loads(raw)
        if not data.get("ok"):
            raise RuntimeError(data.get("description") or f"Bot 接口调用失败（{method}）")
        return data.get("result")

    async def _delete_probe_message_with_retry(
        self,
        channel_chat_id: int,
        message_id: int,
    ) -> None:
        if message_id <= 0:
            return
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                await self._bot_api_request(
                    "deleteMessage",
                    {
                        "chat_id": int(channel_chat_id),
                        "message_id": message_id,
                    },
                    timeout_seconds=10,
                )
                return
            except tg_errors.FloodWaitError as delete_flood:
                last_exc = delete_flood
                wait_seconds = int(getattr(delete_flood, "seconds", 0) or 0)
                logger.warning(
                    "探测消息删除触发 FloodWait，等待 %ss 后重试: channel=%s",
                    wait_seconds,
                    channel_chat_id,
                )
                if wait_seconds > 0:
                    await asyncio.sleep(wait_seconds + 1)
                else:
                    await asyncio.sleep(2)
            except Exception as delete_exc:
                last_exc = delete_exc
                wait_seconds = self._extract_retry_after_seconds(delete_exc)
                if wait_seconds > 0:
                    logger.warning(
                        "探测消息删除触发限流，等待 %ss 后重试: channel=%s",
                        wait_seconds,
                        channel_chat_id,
                    )
                    await asyncio.sleep(min(wait_seconds, 15) + 1)
                elif attempt == 0:
                    await asyncio.sleep(2)

        logger.warning(
            "探测消息删除失败，准备延迟清理: channel=%s reason=%s",
            channel_chat_id,
            last_exc,
        )

        async def _delayed_cleanup() -> None:
            await asyncio.sleep(20)
            try:
                await self._bot_api_request(
                    "deleteMessage",
                    {
                        "chat_id": int(channel_chat_id),
                        "message_id": message_id,
                    },
                    timeout_seconds=10,
                )
                logger.info(
                    "探测消息延迟清理成功: channel=%s message_id=%s",
                    channel_chat_id,
                    message_id,
                )
            except Exception as delete_exc:
                logger.warning(
                    "探测消息延迟清理失败: channel=%s reason=%s",
                    channel_chat_id,
                    delete_exc,
                )

        asyncio.create_task(_delayed_cleanup())

    async def _probe_bot_send_then_delete(
        self,
        channel_chat_id: int,
    ) -> tuple[bool, str | None, str | None, str | None]:
        for attempt in range(2):
            try:
                probe_text = channel_probe_message(datetime.now(timezone.utc).isoformat(timespec="seconds"))
                probe_message = await self._bot_api_request(
                    "sendMessage",
                    {
                        "chat_id": int(channel_chat_id),
                        "text": probe_text,
                        "disable_notification": True,
                        "disable_web_page_preview": True,
                        "allow_sending_without_reply": True,
                    },
                )
                message_id = int((probe_message or {}).get("message_id") or 0)
                chat_title = str((((probe_message or {}).get("chat") or {}).get("title") or "")).strip()
                chat_username = str((((probe_message or {}).get("chat") or {}).get("username") or "")).strip().lstrip("@")
                await self._delete_probe_message_with_retry(channel_chat_id, message_id)
                title = chat_title or str(channel_chat_id)
                return True, title, chat_username or None, None
            except Exception as exc:
                wait_seconds = self._extract_retry_after_seconds(exc)
                if attempt == 0 and 0 < wait_seconds <= 15:
                    logger.warning(
                        "发送探测消息触发 FloodWait，等待 %ss 后重试: channel=%s",
                        wait_seconds,
                        channel_chat_id,
                    )
                    await asyncio.sleep(wait_seconds + 1)
                    continue
                if wait_seconds > 0:
                    return False, None, None, f"Bot 请求过于频繁，请 {max(wait_seconds, 1)} 秒后重试"
                return False, None, None, self._friendly_bot_probe_error(exc)
        return False, None, None, "Bot 发送探测消息失败"

    async def _has_terms_restriction(self, chat_id: int) -> bool:
        # Bot 发帖受限时，只认 Telegram 明确给出的全平台违规限制。
        try:
            with fail_on_flood_wait():
                async with asyncio.timeout(10), self.publisher(chat_id).user_session() as client:
                    channel = await client.get_entity(chat_id)
                    return terms_restricted(channel)
        except Exception as exc:
            logger.debug("未能核对频道限制: channel=%s error=%s", chat_id, type(exc).__name__)
            return False

    async def check_channel_access(self, channel_chat_id: int) -> tuple[bool, str | None]:
        # 用户要求：以 Bot 实发测试消息+立即删除来判定频道是否可用。
        bot_ok, bot_title, bot_username, bot_error = await self._probe_bot_send_then_delete(channel_chat_id)
        if not bot_ok:
            if is_channel_permission_error(bot_error) and await self._has_terms_restriction(channel_chat_id):
                return False, "频道因违反服务条款被限制"
            return False, bot_error or "Bot 无法访问目标频道"

        if bot_title or bot_username:
            await self.db.mark_channel_last_seen(
                channel_chat_id,
                title=bot_title,
                username=bot_username,
                username_checked=True,
            )
        else:
            await self.db.mark_channel_last_seen(channel_chat_id)

        return True, None

    async def list_channels(self) -> list[dict[str, Any]]:
        rows = await self.db.list_channels()
        for row in rows:
            row["is_standby"] = int(row["is_standby"] == 1)
        return rows

    async def list_standby(self, *, include_pending: bool = False) -> list[dict[str, Any]]:
        rows = await self.db.list_standby_channels(include_pending=include_pending)
        for row in rows:
            managed = self.owners.accounts.channels.get(row["chat_id"]) if self.owners else None
            if managed:
                row["job_id"] = managed["id"]
                row["receiver_id"] = managed["receiver_id"]
                row["publisher_id"] = managed["publisher_id"]
            check = self._standby_checks.get(int(row["chat_id"]))
            row["standby_issue"] = check[1] if check else None
            row["is_standby"] = int(row["is_standby"] == 1 and row["standby_issue"] == "")
        return rows if include_pending else [row for row in rows if row["is_standby"]]
