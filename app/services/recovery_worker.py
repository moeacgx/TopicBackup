import asyncio
import json
import logging
from dataclasses import dataclass

from app.config import Settings
from app.db import Database, RecoveryConflictError
from app.services.channel_service import ChannelService, is_channel_permission_error
from app.services.channel_usernames import topic_lock_guard, topic_username_rule
from app.services.clone_service import CloneService
from app.services.notification_messages import (
    recovery_completed_notice,
    recovery_failed_notice,
    recovery_stopped_notice,
)
from app.services.recovery_ranges import (
    clone_bounds_for_job,
    is_fixed_backfill_job,
    recovery_range_text,
)
from app.services.telegram_links import extract_public_username
from app.services.telegram_manager import TelegramManager

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class RecoveryRunResult:
    processed: bool
    outcome: str
    queue_id: int | None = None
    message: str = ""


class RecoveryWorker:
    def __init__(
        self,
        db: Database,
        telegram: TelegramManager,
        clone_service: CloneService,
        channel_service: ChannelService,
        settings: Settings,
        operation_guard: asyncio.Lock | None = None,
    ):
        self.db = db
        self.telegram = telegram
        self.clone_service = clone_service
        self.channel_service = channel_service
        self.settings = settings
        self._operation_guard = operation_guard or asyncio.Lock()
        # 单实例内全局串行锁：确保恢复任务严格按队列一个一个执行。
        self._run_lock = asyncio.Lock()

    async def _get_channel_identity(self, channel_chat_id: int) -> tuple[str, str]:
        row = await self.db.get_channel(channel_chat_id)
        title = str((row or {}).get("title") or "").strip()
        username = str((row or {}).get("username") or "").strip().lstrip("@")
        if title:
            return title, username
        try:
            entity = await self.telegram.bot_client.get_entity(channel_chat_id)
            return (
                str(getattr(entity, "title", channel_chat_id)),
                extract_public_username(entity) or username,
            )
        except Exception:
            return str(channel_chat_id), username

    @staticmethod
    def _parse_username_result(value: object) -> dict | None:
        if isinstance(value, dict):
            return value
        if not isinstance(value, str) or not value.strip():
            return None
        try:
            parsed = json.loads(value)
        except Exception:
            return None
        return parsed if isinstance(parsed, dict) else None

    async def _apply_auto_username_safely(
        self, topic: dict, channel_chat_id: int, should_stop
    ) -> dict:
        try:
            return await self.channel_service.apply_auto_username(
                topic, channel_chat_id, should_stop=should_stop
            )
        except Exception as exc:
            logger.exception("自动恢复换绑设置频道用户名异常: channel=%s", channel_chat_id)
            return {
                "attempted": True,
                "ok": False,
                "changed": False,
                "reason_code": "other",
                "message": f"修改频道用户名失败：{exc}",
            }

    async def run_once(self, queue_id: int | None = None) -> bool:
        result = await self.run_once_detailed(queue_id)
        return result.processed

    async def run_once_detailed(self, queue_id: int | None = None) -> RecoveryRunResult:
        async with self._operation_guard:
            return await self._run_once_with_lock(queue_id)

    async def _run_once_with_lock(self, queue_id: int | None = None) -> RecoveryRunResult:
        async with self._run_lock:
            if queue_id is None:
                job = await self.db.claim_next_recovery()
            else:
                job = await self.db.claim_recovery_by_id(queue_id)
            if not job:
                return RecoveryRunResult(False, "none", queue_id, "没有可处理的恢复任务")

            queue_id = int(job["id"])
            range_text = recovery_range_text(job)
            source_group: dict | None = None
            topic: dict | None = None
            username_result: dict | None = self._parse_username_result(
                job.get("username_result")
            )
            username_required = bool(int(job.get("username_required") or 0))
            completed = False
            try:
                source_group_id = int(job["source_group_id"])
                topic_id = int(job["topic_id"])
                old_channel_id = int(job["old_channel_chat_id"])
                start_message_id, end_message_id = clone_bounds_for_job(job)
                had_checkpoint = int(job.get("last_cloned_message_id") or 0) > 0
                checkpoint_every_unit = is_fixed_backfill_job(job)

                source_group = await self.db.get_source_group_by_id(source_group_id)
                if not source_group:
                    raise RuntimeError("任务组不存在")
                source_title = str(source_group.get("title") or source_group_id)

                async def recovery_stop_requested() -> bool:
                    return await self.db.is_recovery_stop_requested(queue_id)

                async with topic_lock_guard(self.db, source_group_id, topic_id):
                    if await recovery_stop_requested():
                        raise RuntimeError("任务已手动停止")
                    # 话题资料、头像和用户名规则必须在话题锁内读取，避免沿用用户在等待锁期间已关闭的旧规则。
                    topic = await self.db.get_topic(source_group_id, topic_id)
                    if not topic:
                        raise RuntimeError("话题不存在")
                    topic_title = str(topic.get("title") or topic_id)

                    assigned_channel = job.get("new_channel_chat_id")
                    expected_channel_id = int(assigned_channel or old_channel_id)
                    current_binding = await self.db.get_binding(source_group_id, topic_id)
                    if (
                        not current_binding
                        or not current_binding["active"]
                        or int(current_binding["channel_chat_id"]) != expected_channel_id
                    ):
                        reason = "话题绑定已变更，已停止过期恢复任务"
                        await self.db.mark_recovery_stopped(queue_id, summary=reason)
                        return RecoveryRunResult(True, "stopped", queue_id, reason)

                    new_channel_id = expected_channel_id
                    if assigned_channel:
                        # 已分配任务、旧版失败重试和手动回补也要复核主账号，避免空耗重试次数。
                        issue = await self.channel_service.user_post_issue(new_channel_id)
                        if issue:
                            reason = f"{issue}，完成后请从断点继续"
                            await self.db.mark_recovery_stopped(queue_id, summary=reason)
                            return RecoveryRunResult(True, "stopped", queue_id, reason)
                    else:
                        # 旧版可能已将发帖受限的频道排队，不能据此继续消耗备用频道。
                        if is_channel_permission_error(job.get("reason")):
                            reason = "原频道权限待核对，已停止自动换绑，请检查 Bot 和用户账号的发帖权限"
                            await self.db.mark_recovery_stopped(queue_id, summary=reason)
                            return RecoveryRunResult(True, "stopped", queue_id, reason)
                        standby_id = await self.channel_service.next_ready_standby(recovery_stop_requested)
                        if await recovery_stop_requested():
                            raise RuntimeError("任务已手动停止")
                        if standby_id is None:
                            raise RuntimeError("没有可用备用频道")

                        new_channel_id = standby_id
                        username_required = topic_username_rule(topic)["enabled"]
                        # 只替换当前话题的绑定，其他共用旧频道的话题仍须各自恢复。
                        async with self.channel_service.standby_locks[new_channel_id]:
                            await self.db.upsert_binding(
                                source_group_id=source_group_id,
                                topic_id=topic_id,
                                channel_chat_id=new_channel_id,
                                start_kind="restore",
                                standby_queue_id=queue_id,
                                username_required=username_required,
                            )

                    # 资料同步与消息断点独立，第一条消息失败后重试也无需重复上传头像。
                    if new_channel_id != old_channel_id and job.get("profile_channel_id") != new_channel_id:
                        await self.channel_service.apply_topic_profile(
                            channel_chat_id=new_channel_id,
                            topic_title=topic_title,
                            topic_avatar_path=str(topic.get("avatar_path") or ""),
                            recovery_queue_id=queue_id,
                        )

                    if await recovery_stop_requested():
                        raise RuntimeError("任务已手动停止")

                    # 资料同步成功后才处理用户名；结果持久化到任务，重试只复用或补写本地记录。
                    if username_result is None and username_required:
                        username_result = await self._apply_auto_username_safely(
                            topic,
                            new_channel_id,
                            should_stop=recovery_stop_requested,
                        )
                        if (
                            isinstance(username_result, dict)
                            and username_result.get("stopped")
                        ):
                            raise RuntimeError("任务已手动停止")
                        save_result = getattr(
                            self.db,
                            "mark_recovery_username_result",
                            None,
                        )
                        if callable(save_result):
                            await save_result(queue_id, username_result)
                    elif (
                        isinstance(username_result, dict)
                        and username_result.get("ok")
                        and username_result.get("username")
                        and username_result.get("local_saved") is False
                    ):
                        syncer = getattr(
                            self.channel_service,
                            "sync_confirmed_channel_username",
                            None,
                        )
                        if callable(syncer):
                            sync_result = await syncer(
                                new_channel_id,
                                str(username_result["username"]),
                            )
                            if sync_result.get("ok"):
                                username_result = {
                                    **username_result,
                                    "local_saved": True,
                                    "storage_error": "",
                                    "reason_code": "",
                                    "message": "本地频道链接已补写同步",
                                }
                            else:
                                username_result = {
                                    **username_result,
                                    "local_saved": False,
                                    "storage_error": str(
                                        sync_result.get("storage_error")
                                        or username_result.get("storage_error")
                                        or ""
                                    ),
                                }
                            save_result = getattr(
                                self.db,
                                "mark_recovery_username_result",
                                None,
                            )
                            if callable(save_result):
                                await save_result(queue_id, username_result)

                    old_channel_title, old_channel_username = await self._get_channel_identity(old_channel_id)
                    new_channel_title, new_channel_username = await self._get_channel_identity(new_channel_id)
                    if (
                        isinstance(username_result, dict)
                        and username_result.get("ok")
                        and username_result.get("username")
                    ):
                        new_channel_username = str(username_result["username"])

                if await recovery_stop_requested():
                    raise RuntimeError("任务已手动停止")

                async def check_should_stop() -> bool:
                    return await recovery_stop_requested()

                async def save_checkpoint(last_message_id: int) -> None:
                    await self.db.update_recovery_progress(queue_id, last_message_id)

                clone_stats = await self.clone_service.clone_topic_history(
                    source_chat_id=int(source_group["chat_id"]),
                    topic_id=topic_id,
                    target_channel=new_channel_id,
                    start_message_id=start_message_id,
                    end_message_id=end_message_id,
                    progress_hook=save_checkpoint,
                    should_stop=check_should_stop,
                    source_group_id=source_group_id,
                    checkpoint_every_unit=checkpoint_every_unit,
                )
                if await recovery_stop_requested():
                    raise RuntimeError("任务已手动停止")
                resumed_from = int(clone_stats.get("started_min_id") or start_message_id)

                progress_summary = (
                    f"断点续传自 #{resumed_from}"
                    if had_checkpoint
                    else f"范围：{range_text}"
                )
                summary = (
                    f"恢复完成：共 {clone_stats['total']} 条，成功 {clone_stats['cloned']} 条，"
                    f"跳过 {clone_stats['skipped']} 条，{progress_summary}"
                )
                last_cloned_message_id = int(clone_stats.get("last_cloned_message_id") or start_message_id)
                folder_status = await self.db.mark_recovery_done(
                    queue_id=queue_id,
                    new_channel_chat_id=new_channel_id,
                    summary=summary,
                    last_cloned_message_id=last_cloned_message_id,
                )
                completed = True
                await self.telegram.send_notification(
                    recovery_completed_notice(
                        queue_id=queue_id,
                        source_title=source_title,
                        source_group_id=source_group_id,
                        source_chat_id=source_group.get("chat_id"),
                        source_username=source_group.get("username"),
                        topic_title=topic_title,
                        topic_id=topic_id,
                        old_channel_title=old_channel_title,
                        old_channel_id=old_channel_id,
                        old_channel_username=old_channel_username,
                        new_channel_title=new_channel_title,
                        new_channel_id=new_channel_id,
                        new_channel_username=new_channel_username,
                        clone_stats=clone_stats,
                        folder_status=folder_status,
                        resumed_from=resumed_from,
                        last_message_id=last_cloned_message_id,
                        range_text=range_text,
                        checkpoint_continued=had_checkpoint,
                        username_result=username_result,
                    )
                )

                # 恢复成功后自动清理：封禁记录与已完成队列项。
                await self.db.remove_banned_channel(
                    source_group_id=source_group_id,
                    topic_id=topic_id,
                    channel_chat_id=old_channel_id,
                )
                await self.db.delete_recovery_task(queue_id)
                return RecoveryRunResult(True, "done", queue_id, "恢复任务已完成")

            except Exception as exc:
                if completed:
                    # 完成和文件夹增量已提交，通知或清理异常不能把任务退回克隆队列。
                    logger.exception("恢复完成后的通知或清理失败(queue_id=%s)", queue_id)
                    return RecoveryRunResult(True, "done", queue_id, "恢复已完成，通知或清理失败")
                error_text = str(exc)
                if ("任务已手动停止" in error_text) or (await self.db.is_recovery_stop_requested(queue_id)):
                    row = await self.db.get_recovery_by_id(queue_id)
                    last_id = int((row or {}).get("last_cloned_message_id") or 0)
                    source_title = str((source_group or {}).get("title") or job["source_group_id"])
                    topic_title = str((topic or {}).get("title") or job["topic_id"])
                    old_channel_id = int(job["old_channel_chat_id"])
                    old_channel_title = (row or {}).get("old_channel_title") or str(old_channel_id)
                    old_channel_username = (row or {}).get("old_channel_username")
                    new_channel_id = (row or {}).get("new_channel_chat_id")
                    new_channel_title = (row or {}).get("new_channel_title") if new_channel_id else None
                    new_channel_username = (row or {}).get("new_channel_username") if new_channel_id else None
                    if (
                        isinstance(username_result, dict)
                        and username_result.get("ok")
                        and username_result.get("username")
                    ):
                        new_channel_username = str(username_result["username"])
                    await self.db.mark_recovery_stopped(
                        queue_id=queue_id,
                        summary=error_text or "任务已手动停止",
                        last_cloned_message_id=last_id,
                    )
                    await self.telegram.send_notification(
                        recovery_stopped_notice(
                            queue_id=queue_id,
                            source_title=source_title,
                            source_group_id=job["source_group_id"],
                            source_chat_id=(source_group or {}).get("chat_id"),
                            source_username=(source_group or {}).get("username"),
                            topic_title=topic_title,
                            topic_id=job["topic_id"],
                            checkpoint=last_id,
                            reason=error_text,
                            old_channel_title=old_channel_title,
                            old_channel_id=old_channel_id,
                            old_channel_username=old_channel_username,
                            new_channel_title=new_channel_title,
                            new_channel_id=new_channel_id,
                            new_channel_username=new_channel_username,
                            range_text=range_text,
                            username_result=username_result,
                        )
                    )
                    return RecoveryRunResult(True, "stopped", queue_id, "恢复任务已停止")

                if "没有可用备用频道" in error_text or isinstance(exc, RecoveryConflictError):
                    await self.db.mark_recovery_waiting_standby(
                        queue_id=queue_id,
                        summary="等待补充备用频道或完善 Bot 和用户账号权限后自动继续",
                    )
                    logger.info(
                        "恢复任务等待备用频道(queue_id=%s, source_group_id=%s, topic_id=%s)",
                        queue_id,
                        job["source_group_id"],
                        job["topic_id"],
                    )
                    return RecoveryRunResult(
                        False,
                        "waiting_standby",
                        queue_id,
                        "没有可用备用频道，任务进入等待状态",
                    )

                logger.exception("恢复任务失败(queue_id=%s): %s", queue_id, exc)
                source_title = str((source_group or {}).get("title") or job["source_group_id"])
                topic_title = str((topic or {}).get("title") or job["topic_id"])
                await self.db.mark_recovery_failed(
                    queue_id=queue_id,
                    retry_count=int(job.get("retry_count", 0)),
                    error_text=error_text,
                    max_retry=self.settings.recovery_max_retry,
                )
                attempt = int(job.get("retry_count", 0)) + 1
                max_retry = int(self.settings.recovery_max_retry)
                is_final_failure = attempt >= max_retry
                if attempt < max_retry:
                    logger.warning(
                        "恢复任务失败，将自动重试(queue_id=%s, attempt=%s/%s): %s",
                        queue_id,
                        attempt,
                        max_retry,
                        error_text,
                    )
                else:
                    row = await self.db.get_recovery_by_id(queue_id)
                    old_channel_id = int(job["old_channel_chat_id"])
                    old_channel_title = (row or {}).get("old_channel_title") or str(old_channel_id)
                    old_channel_username = (row or {}).get("old_channel_username")
                    new_channel_id = (row or {}).get("new_channel_chat_id")
                    new_channel_title = (row or {}).get("new_channel_title") if new_channel_id else None
                    new_channel_username = (row or {}).get("new_channel_username") if new_channel_id else None
                    if (
                        isinstance(username_result, dict)
                        and username_result.get("ok")
                        and username_result.get("username")
                    ):
                        new_channel_username = str(username_result["username"])
                    await self.telegram.send_notification(
                        recovery_failed_notice(
                            queue_id=queue_id,
                            source_title=source_title,
                            source_group_id=job["source_group_id"],
                            source_chat_id=(source_group or {}).get("chat_id"),
                            source_username=(source_group or {}).get("username"),
                            topic_title=topic_title,
                            topic_id=job["topic_id"],
                            error_text=error_text,
                            retry_count=attempt,
                            max_retry=max_retry,
                            last_message_id=(row or job).get("last_cloned_message_id"),
                            old_channel_title=old_channel_title,
                            old_channel_id=old_channel_id,
                            old_channel_username=old_channel_username,
                            new_channel_title=new_channel_title,
                            new_channel_id=new_channel_id,
                            new_channel_username=new_channel_username,
                            range_text=range_text,
                            username_result=username_result,
                        )
                    )
                outcome = "failed_final" if is_final_failure else "failed_retry"
                message = (
                    f"恢复任务失败，已达最大重试次数（{attempt}/{max_retry}）"
                    if is_final_failure
                    else f"恢复任务失败，将自动重试（{attempt}/{max_retry}）"
                )
                return RecoveryRunResult(True, outcome, queue_id, message)
