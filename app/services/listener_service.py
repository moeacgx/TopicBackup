import logging

from telethon import events

from app.db import Database
from app.services.clone_service import CloneService
from app.services.channel_usernames import topic_lock_guard
from app.services.channel_service import is_channel_permission_error, is_channel_unavailable_error
from app.services.notification_messages import channel_invalid_notice
from app.services.telegram_manager import TelegramManager

logger = logging.getLogger(__name__)


class ListenerService:
    def __init__(self, db: Database, telegram: TelegramManager, clone_service: CloneService):
        self.db = db
        self.telegram = telegram
        self.clone_service = clone_service
        self._registered = False
        self._handler_ref = None
        self._handler_client = None
        self._recreate_hook = self._on_user_client_recreated

    def _attach_to_client(self, client) -> None:
        if (
            self._handler_ref is not None
            and self._handler_client is not None
            and self._handler_client is not client
        ):
            try:
                self._handler_client.remove_event_handler(self._handler_ref)
            except Exception:
                pass

        async def _handler(event):
            await self.on_new_message(event)

        client.add_event_handler(_handler, events.NewMessage())
        self._handler_ref = _handler
        self._handler_client = client

    def _on_user_client_recreated(self, client) -> None:
        if self._registered:
            self._attach_to_client(client)

    async def start(self) -> None:
        if self._registered:
            return
        self._attach_to_client(self.telegram.user_client)
        self.telegram.add_user_client_hook(self._recreate_hook)
        self._registered = True

    async def stop(self) -> None:
        if not self._registered:
            return
        if self._handler_ref is not None and self._handler_client is not None:
            try:
                self._handler_client.remove_event_handler(self._handler_ref)
            except Exception:
                pass
        self.telegram.remove_user_client_hook(self._recreate_hook)
        self._handler_ref = None
        self._handler_client = None
        self._registered = False

    async def on_new_message(self, event) -> None:
        try:
            chat_id = int(event.chat_id or 0)
            if chat_id == 0:
                return

            source_group = await self.db.get_source_group_by_chat_id(chat_id)
            if not source_group or int(source_group.get("enabled", 0)) != 1:
                return

            message = event.message
            topic_id = self.clone_service.extract_topic_id(message)
            if topic_id is None:
                topic_id = int(getattr(message, "id", 0) or 0)
            if topic_id == 0:
                return

            source_group_id = int(source_group["id"])
            topic_id = int(topic_id)

            topic = await self.db.get_topic(source_group_id, topic_id)
            if not topic or int(topic.get("enabled", 0)) != 1:
                return

            binding = await self.db.get_binding(source_group_id, topic_id)
            if not binding or int(binding.get("active", 0)) != 1:
                return

            try:
                cloned = await self.clone_service.clone_message_no_reference(
                    message=message,
                    target_channel=int(binding["channel_chat_id"]),
                    raise_on_send_error=True,
                    source_group_id=source_group_id,
                )
                if not cloned:
                    logger.info(
                        "消息不可克隆，已跳过: source_group_id=%s topic_id=%s msg_id=%s",
                        source_group_id,
                        topic_id,
                        getattr(message, "id", 0),
                    )
            except Exception as exc:
                if not is_channel_unavailable_error(exc):
                    if is_channel_permission_error(exc):
                        logger.warning(
                            "实时克隆发送受限，请核对用户账号发帖权限: channel=%s message_id=%s reason=%s",
                            binding["channel_chat_id"], getattr(message, "id", None), exc,
                        )
                        return
                    raise
                async with topic_lock_guard(self.db, source_group_id, topic_id):
                    current_binding = await self.db.get_binding(
                        source_group_id,
                        topic_id,
                    )
                    expected_revision = str(binding.get("binding_revision") or "")
                    current_revision = str(
                        (current_binding or {}).get("binding_revision") or ""
                    )
                    if (
                        not current_binding
                        or int(current_binding.get("active") or 0) != 1
                        or int(current_binding.get("channel_chat_id") or 0)
                        != int(binding["channel_chat_id"])
                        or (
                            expected_revision
                            and current_revision != expected_revision
                        )
                    ):
                        logger.info(
                            "实时克隆发现绑定已变化，忽略过期失效结果: source_group_id=%s topic_id=%s old_channel=%s",
                            source_group_id,
                            topic_id,
                            binding["channel_chat_id"],
                        )
                        return
                    await self.db.add_banned_channel(
                        source_group_id=source_group_id,
                        topic_id=topic_id,
                        channel_chat_id=int(binding["channel_chat_id"]),
                        reason=str(exc),
                    )
                    # 记录失效会更新绑定生命周期与 revision，入队校验使用更新后的 revision。
                    after_ban_binding = await self.db.get_binding(
                        source_group_id,
                        topic_id,
                    )
                    after_ban_revision = str(
                        (after_ban_binding or {}).get("binding_revision") or ""
                    )
                    if (
                        not after_ban_binding
                        or int(after_ban_binding.get("active") or 0) != 1
                        or int(after_ban_binding.get("channel_chat_id") or 0)
                        != int(binding["channel_chat_id"])
                    ):
                        logger.info(
                            "记录失效后绑定已变化，跳过过期恢复任务: source_group_id=%s topic_id=%s old_channel=%s",
                            source_group_id,
                            topic_id,
                            binding["channel_chat_id"],
                        )
                        return
                    enqueue_checked = getattr(
                        self.db,
                        "enqueue_recovery_if_binding_active",
                        None,
                    )
                    if callable(enqueue_checked):
                        queue_id, created = await enqueue_checked(
                            source_group_id=source_group_id,
                            topic_id=topic_id,
                            old_channel_chat_id=int(binding["channel_chat_id"]),
                            reason=str(exc),
                            expected_binding_revision=after_ban_revision or None,
                        )
                    else:
                        queue_id, created = await self.db.enqueue_recovery_with_status(
                            source_group_id=source_group_id,
                            topic_id=topic_id,
                            old_channel_chat_id=int(binding["channel_chat_id"]),
                            reason=str(exc),
                        )
                    if queue_id is None:
                        logger.info(
                            "实时监听入队时绑定已变化，跳过过期恢复任务: source_group_id=%s topic_id=%s old_channel=%s",
                            source_group_id,
                            topic_id,
                            binding["channel_chat_id"],
                        )
                        return
                    if not created:
                        logger.info(
                            "监听到失效频道但恢复任务已存在，跳过重复通知: source_group_id=%s topic_id=%s channel=%s queue_id=%s",
                            source_group_id,
                            topic_id,
                            binding["channel_chat_id"],
                            queue_id,
                        )
                        return
                channel_row = await self.db.get_channel(int(binding["channel_chat_id"]))
                channel_title = str((channel_row or {}).get("title") or binding["channel_chat_id"])
                await self.telegram.send_notification(
                    channel_invalid_notice(
                        trigger="实时克隆",
                        source_title=source_group.get("title", source_group_id),
                        source_group_id=source_group_id,
                        source_chat_id=source_group.get("chat_id"),
                        source_username=source_group.get("username"),
                        topic_title=topic.get("title", topic_id),
                        topic_id=topic_id,
                        channel_title=channel_title,
                        channel_chat_id=binding["channel_chat_id"],
                        channel_username=(channel_row or {}).get("username"),
                        queue_id=queue_id,
                        reason=str(exc),
                    )
                )

        except Exception as exc:
            logger.exception("实时监听处理失败: %s", exc)
