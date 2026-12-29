"""独立消费持久化任务。即使进程在远端写入后退出，重启仍复用原请求。"""

import asyncio
import json
import logging
import time
import uuid

from app.folder_sync_store import INSERT_JOB, applicable_changes, valid_ids
from app.services.folder_api import FolderError

logger = logging.getLogger(__name__)


class FolderSyncWorker:
    def __init__(self, service, telegram):
        self.service = service
        self.db = service.db
        self.telegram = telegram

    async def run(self):
        while True:
            try:
                async with self.service.lock:
                    job = await self.db._fetch_one(
                        """SELECT * FROM folder_jobs WHERE status IN ('pending','retry') AND due<=?
                           ORDER BY id LIMIT 1""", (int(time.time()),),
                    )
                    if job:
                        await self.process(job)
                await self.notify()
                if not job:
                    await asyncio.sleep(1)
            except Exception:
                logger.exception("文件夹同步队列处理异常")
                await asyncio.sleep(5)

    async def current(self, job):
        # 新建文件夹或链接可以早于首次保存任务组配置。
        match = await self.db._fetch_one(
            """SELECT 1 FROM source_groups g CROSS JOIN folder_service s
               LEFT JOIN folder_config c ON c.source_group_id=g.id
               WHERE g.id=? AND s.service_id=? AND COALESCE(c.revision, '')=?""",
            (job["source_group_id"], job["service_id"], job["revision"]),
        )
        return bool(match)

    async def retry(self, group_id, job_id):
        async with self.service.lock:
            job = await self.db._fetch_one(
                "SELECT * FROM folder_jobs WHERE id=? AND source_group_id=?", (job_id, group_id),
            )
            if not job or not await self.current(job):
                raise FolderError("原配置已变更，请刷新核对")
            if job["status"] not in ("failed", "retry", "partial", "deferred"):
                raise FolderError("该任务无需重试")
            await self._requeue(job)

    async def _requeue(self, job):
        payload = json.loads(job["payload"])
        # 成功但部分跳过或延迟的请求已经完成，重新计算增量需使用新编号。
        if job["status"] in ("partial", "deferred"):
            payload["request_id"] = uuid.uuid4().hex
            payload.pop("archive_ids", None)
        await self.db._execute(
            """UPDATE folder_jobs SET status='pending', attempts=0, due=0, detail='',
               notice_due=NULL, payload=?, updated_at=CURRENT_TIMESTAMP WHERE id=?""",
            (json.dumps(payload), job["id"]),
        )

    async def prepare(self, job, payload):
        group_id = job["source_group_id"]
        if not await self.current(job):
            return False
        if job["kind"] == "link":
            return True
        if job["kind"] == "folder":
            return set(await valid_ids(self.db, group_id)).issuperset(payload["chats"])
        add, remove = await applicable_changes(self.db, job, payload)
        if not add and not remove:
            return False
        if add != payload["add"] or remove != payload["remove"]:
            # 只有仍然适用的部分可以发出，不能用旧编号发送改变后的请求体。
            payload.update(add=add, remove=remove, request_id=uuid.uuid4().hex)
            await self.db._execute("UPDATE folder_jobs SET payload=? WHERE id=?", (json.dumps(payload), job["id"]))
        return True

    async def process(self, job):
        payload = json.loads(job["payload"])
        if not await self.prepare(job, payload):
            await self.finish(job, "obsolete", "配置或频道绑定已变化")
            return
        try:
            client = await self.service.client(job["service_id"])
            result = await client.write(job, payload)
            if job["kind"] == "folder" and (type(result.get("folder_id")) is not int or result["folder_id"] <= 0):
                raise FolderError("服务未返回文件夹编号", True)
            if job["kind"] == "link" and not result.get("slug"):
                raise FolderError("服务未返回分享链接标识", True)
            if job["kind"] not in ("folder", "link", "archive"):
                fields = ("added", "removed", "skipped_ids", "deferred_ids")
                if any(not isinstance(result.get(key), list) for key in fields):
                    raise FolderError("增量同步结果不完整，请核对服务响应", True)
            if payload.get("invite_slug") and result.get("invite_url_unchanged") is not True:
                raise FolderError("固定链接已变化，请核对原链接")
        except FolderError as exc:
            status = "retry" if exc.retryable and job["attempts"] < 7 else "failed"
            await self.finish(job, status, str(exc), retry_after=exc.retry_after)
            return
        except Exception as exc:
            # 单个异常请求不能一直占据队首，面板可核对后手动重试。
            await self.finish(job, "failed", f"同步请求异常（{type(exc).__name__}）")
            return
        if job["kind"] == "archive":
            if result["archived"]:
                await self.finish(job, "done", "", result)
            else:
                await self.finish(job, "obsolete", "频道已从文件夹移除，已跳过归档")
            return
        summary = {k: result[k] for k in ("folder_id", "slug", "url", "added", "removed", "link_added",
                                           "link_removed", "link_skipped_ids", "skipped_ids", "deferred_ids") if k in result}
        # 归档从同步队列单独执行，失败时只重试归档，不阻塞失效频道转存。
        archive_ids = [key for key in payload.get("archive_ids", []) if key in payload["add"]]
        if archive_ids:
            await self.enqueue_followup(job, "archive", job["id"], job["folder_id"], payload, archive_ids)
        if result.get("link_skipped_ids"):
            await self.finish(
                job, "partial",
                f"频道 {result['link_skipped_ids']} 已在文件夹中，未加入固定链接。请核对主账号的邀请用户权限后重试。",
                summary,
            )
            return
        skipped = result.get("skipped_ids", [])
        deferred = result.get("deferred_ids", [])
        if payload.get("remove") and not deferred and not set(payload["remove"]).intersection(skipped):
            # 原文件夹和启用的固定链接已清理。先持久化后续任务，再结束移除任务。
            if job["kind"] == "invalid":
                await self.enqueue_collection(job, job["id"], payload["remove"])
            await self.retire_removals(job, payload["remove"])
        if skipped and job["kind"] not in ("folder", "link"):
            reason = "未能转存到失效频道文件夹" if job["kind"] == "collect" else "无法加入的频道"
            await self.finish(job, "partial", f"{reason} {skipped}", summary)
        elif deferred:
            await self.finish(job, "deferred", f"保留最后一个频道 {deferred}，待补移除", summary)
        else:
            detail = f"已跳过 {skipped}" if skipped else ""
            await self.finish(job, "done", detail, summary)
        if job["kind"] in ("bind", "completed") and payload["add"] and not skipped and not deferred:
            # 手动改绑或连续换绑可能没有携带最早的旧 ID。新频道就绪后再核对同配置下延迟的失效项。
            waiting = await self.db._fetch_all(
                """SELECT id, payload, status FROM folder_jobs WHERE source_group_id=? AND revision=?
                   AND kind='invalid' AND status='deferred' AND id<?""",
                (job["source_group_id"], job["revision"], job["id"]),
            )
            for row in waiting:
                await self._requeue(row)

    async def enqueue_collection(self, job, invalid_job_id, removed):
        config = await self.service.config(job["source_group_id"])
        if not config or config["revision"] != job["revision"] or not config["invalid_folder_id"]:
            return
        await self.enqueue_followup(job, "collect", invalid_job_id, config["invalid_folder_id"], config, removed)

    async def enqueue_followup(self, job, kind, source_id, folder_id, identity, channels):
        payload = {
            "account": identity["account"], "user_id": identity["user_id"],
            "request_id": uuid.uuid4().hex, "add": channels, "remove": [],
        }
        await self.db._execute(INSERT_JOB, (
            job["source_group_id"], job["service_id"], job["revision"], f"{kind}:{source_id}",
            kind, folder_id, json.dumps(payload),
        ))

    async def retire_removals(self, job, removed):
        # 恢复完成时已补移除，先前的失效任务即使延迟或超时也无需再发。
        rows = await self.db._fetch_all(
            """SELECT id, payload FROM folder_jobs WHERE source_group_id=? AND revision=? AND id<?
               AND kind='invalid' AND status IN ('retry','deferred','failed','pending')""",
            (job["source_group_id"], job["revision"], job["id"]),
        )
        for row in rows:
            if json.loads(row["payload"])["remove"] == removed:
                await self.enqueue_collection(job, row["id"], removed)
                await self.db._execute(
                    """UPDATE folder_jobs SET status='done', detail='已补移除', notice_due=NULL,
                       updated_at=CURRENT_TIMESTAMP WHERE id=?""", (row["id"],),
                )

    async def finish(self, job, status, detail, result=None, *, retry_after=0):
        now = int(time.time())
        delay = max(retry_after, min(900, 10 * 2 ** job["attempts"]))
        due = now + delay if status == "retry" else 0
        notice = None
        if status in ("failed", "partial"):
            config = await self.service.config(job["source_group_id"])
            if config and config["notify_failure"]:
                notice = now
        await self.db._execute(
            """UPDATE folder_jobs SET status=?, detail=?, attempts=attempts+1, due=?,
               notice_due=?, result=?, updated_at=CURRENT_TIMESTAMP WHERE id=?""",
            (status, detail, due, notice, json.dumps(result or {}), job["id"]),
        )

    async def notify(self):
        job = await self.db._fetch_one(
            """SELECT j.*, s.title FROM folder_jobs j JOIN source_groups s ON s.id=j.source_group_id
               WHERE notice_due<=? ORDER BY notice_due LIMIT 1""", (int(time.time()),),
        )
        if not job:
            return
        next_notice = None
        config = await self.service.config(job["source_group_id"])
        if config and config["notify_failure"] and await self.current(job):
            next_notice = int(time.time()) + 600
        await self.db._execute("UPDATE folder_jobs SET notice_due=? WHERE id=?", (next_notice, job["id"]))
        if next_notice and await self.telegram.send_notification(
            f"文件夹同步失败 · {job['title']}（任务 #{job['id']}）\n{job['detail']}\n请在任务组的文件夹同步中核对并重试。"
        ):
            await self.db._execute("UPDATE folder_jobs SET notice_due=NULL WHERE id=?", (job["id"],))
