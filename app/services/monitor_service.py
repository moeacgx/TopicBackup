import logging
from telethon import errors as tg_errors

from app.db import Database
from app.services.channel_service import ChannelService
from app.services.channel_usernames import topic_lock_guard
from app.services.notification_messages import channel_invalid_notice
from app.services.telegram_manager import TelegramManager

logger = logging.getLogger(__name__)


def is_channel_unavailable_error(exc: Exception) -> bool:
    unavailable_errors = (
        tg_errors.ChannelPrivateError,
        tg_errors.ChannelInvalidError,
        tg_errors.ChannelPublicGroupNaError,
        tg_errors.ChatAdminRequiredError,
    )
    if isinstance(exc, unavailable_errors):
        return True

    text = str(exc).lower()
    keywords = [
        "channelprivateerror",
        "channelinvaliderror",
        "chatadminrequirederror",
        "chat_write_forbidden",
        "forbidden",
        "private channel",
        "have no rights",
        "violates the telegram terms of service",
        "couldn't be displayed on your device",
    ]
    return any(word in text for word in keywords)


class MonitorService:
    def __init__(
        self,
        db: Database,
        telegram: TelegramManager,
        channel_service: ChannelService,
        interval_seconds: int,
    ):
        self.db = db
        self.telegram = telegram
        self.channel_service = channel_service
        self.interval_seconds = interval_seconds

    async def scan_once(self) -> dict[str, int]:
        scanned = 0
        skipped_source_disabled = 0
        transient_errors = 0
        unavailable = 0
        enqueued = 0
        already_queued = 0
        bindings = await self.db.list_active_bindings()
        for binding in bindings:
            scanned += 1
            if int(binding.get("source_enabled", 0)) != 1:
                skipped_source_disabled += 1
                continue

            ok, error_text = await self.channel_service.check_channel_access(
                int(binding["channel_chat_id"])
            )
            if ok:
                continue

            if self.channel_service.is_transient_probe_error_text(error_text):
                transient_errors += 1
                logger.warning(
                    "巡检遇到临时错误，跳过失效判定: source_group_id=%s topic_id=%s channel=%s reason=%s",
                    binding["source_group_id"],
                    binding["topic_id"],
                    binding["channel_chat_id"],
                    error_text or "临时错误",
                )
                continue

            unavailable += 1
            source_group_id = int(binding["source_group_id"])
            topic_id = int(binding["topic_id"])
            old_channel_chat_id = int(binding["channel_chat_id"])
            async with topic_lock_guard(self.db, source_group_id, topic_id):
                binding_getter = getattr(self.db, "get_binding", None)
                current_binding = (
                    await binding_getter(source_group_id, topic_id)
                    if callable(binding_getter)
                    else binding
                )
                expected_revision = str(binding.get("binding_revision") or "")
                current_revision = str(
                    (current_binding or {}).get("binding_revision") or ""
                )
                if (
                    not current_binding
                    or int(current_binding.get("active") or 0) != 1
                    or int(current_binding.get("channel_chat_id") or 0)
                    != old_channel_chat_id
                    or (
                        expected_revision
                        and current_revision != expected_revision
                    )
                ):
                    logger.info(
                        "巡检发现绑定已变化，忽略过期失效结果: source_group_id=%s topic_id=%s old_channel=%s",
                        source_group_id,
                        topic_id,
                        old_channel_chat_id,
                    )
                    continue
                await self.db.add_banned_channel(
                    source_group_id=source_group_id,
                    topic_id=topic_id,
                    channel_chat_id=old_channel_chat_id,
                    reason=error_text or "频道不可访问",
                )
                # 记录失效会更新绑定生命周期与 revision，入队校验使用更新后的 revision。
                after_ban_binding = (
                    await binding_getter(source_group_id, topic_id)
                    if callable(binding_getter)
                    else current_binding
                )
                after_ban_revision = str(
                    (after_ban_binding or {}).get("binding_revision") or ""
                )
                if (
                    not after_ban_binding
                    or int(after_ban_binding.get("active") or 0) != 1
                    or int(after_ban_binding.get("channel_chat_id") or 0)
                    != old_channel_chat_id
                ):
                    logger.info(
                        "记录失效后绑定已变化，跳过过期恢复任务: source_group_id=%s topic_id=%s old_channel=%s",
                        source_group_id,
                        topic_id,
                        old_channel_chat_id,
                    )
                    continue
                enqueue_checked = getattr(
                    self.db,
                    "enqueue_recovery_if_binding_active",
                    None,
                )
                if callable(enqueue_checked):
                    queue_id, created = await enqueue_checked(
                        source_group_id=source_group_id,
                        topic_id=topic_id,
                        old_channel_chat_id=old_channel_chat_id,
                        reason=error_text or "频道不可访问",
                        expected_binding_revision=after_ban_revision or None,
                    )
                else:
                    queue_id, created = await self.db.enqueue_recovery_with_status(
                        source_group_id=source_group_id,
                        topic_id=topic_id,
                        old_channel_chat_id=old_channel_chat_id,
                        reason=error_text or "频道不可访问",
                    )
                if queue_id is None:
                    logger.info(
                        "失效入队时绑定已变化，跳过过期恢复任务: source_group_id=%s topic_id=%s old_channel=%s",
                        source_group_id,
                        topic_id,
                        old_channel_chat_id,
                    )
                    continue
            if not created:
                already_queued += 1
                logger.info(
                    "失效频道已在恢复队列中，跳过重复通知: source_group_id=%s topic_id=%s channel=%s queue_id=%s",
                    binding["source_group_id"],
                    binding["topic_id"],
                    binding["channel_chat_id"],
                    queue_id,
                )
                continue
            source_title = str(binding.get("source_title") or f"source_group_id={binding['source_group_id']}")
            topic_title = str(binding.get("topic_title") or f"topic_id={binding['topic_id']}")
            channel_title = str(binding.get("channel_title") or f"频道{binding['channel_chat_id']}")
            await self.telegram.send_notification(
                channel_invalid_notice(
                    trigger="定时巡检",
                    source_title=source_title,
                    source_group_id=binding["source_group_id"],
                    source_chat_id=binding.get("source_chat_id"),
                    source_username=binding.get("source_username"),
                    topic_title=topic_title,
                    topic_id=binding["topic_id"],
                    channel_title=channel_title,
                    channel_chat_id=binding["channel_chat_id"],
                    channel_username=binding.get("channel_username"),
                    queue_id=queue_id,
                    reason=error_text or "频道不可访问",
                )
            )
            enqueued += 1
            logger.warning(
                "检测到失效频道，已入队: source_group_id=%s topic_id=%s channel=%s queue_id=%s",
                binding["source_group_id"],
                binding["topic_id"],
                binding["channel_chat_id"],
                queue_id,
            )

        return {
            "scanned": scanned,
            "skipped_source_disabled": skipped_source_disabled,
            "transient_errors": transient_errors,
            "unavailable": unavailable,
            "enqueued": enqueued,
            "already_queued": already_queued,
        }
