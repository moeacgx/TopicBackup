"""独立消费持久化任务。即使进程在远端写入后退出，重启仍复用原请求。"""

import asyncio
import json
import logging
import time
import uuid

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
            payload = json.loads(job["payload"])
            # 成功但部分跳过或延迟的请求已经完成，重新计算增量需使用新编号。
            if job["status"] in ("partial", "deferred"):
                payload["request_id"] = uuid.uuid4().hex
            await self.db._execute(
                """UPDATE folder_jobs SET status='pending', attempts=0, due=0, detail='',
                   notice_due=NULL, payload=?, updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                (json.dumps(payload), job_id),
            )

    async def prepare(self, job, payload):
        group_id = job["source_group_id"]
        if not await self.current(job):
            return False
        if job["kind"] == "link":
            return True
        valid = set(await self.service.valid_ids(group_id))
        if job["kind"] == "folder":
            return valid.issuperset(payload["chats"])
        add = [channel for channel in payload["add"] if channel in valid]
        remove = payload["remove"]
        if remove:
            # 同一频道可能被多个话题或同一文件夹的其他任务组共用。
            bound = await self.db._fetch_one(
                """SELECT 1 FROM topic_bindings b JOIN folder_config c USING(source_group_id)
                   WHERE c.service_id=? AND c.user_id=? AND c.folder_id=? AND c.enabled=1
                     AND b.active=1 AND b.failed_at IS NULL AND b.channel_chat_id=? LIMIT 1""",
                (job["service_id"], payload["user_id"], job["folder_id"], remove[0]),
            )
            if bound:
                remove = []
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
        folder_path = f"/folders/{job['folder_id']}"
        path = {"folder": "/folders", "link": folder_path + "/links"}.get(job["kind"], folder_path + "/sync")
        try:
            client = await self.service.client(job["service_id"])
            result = await client.request(path, payload)
            if job["kind"] == "folder" and (type(result.get("folder_id")) is not int or result["folder_id"] <= 0):
                raise FolderError("服务未返回文件夹编号", True)
            if job["kind"] == "link" and not result.get("slug"):
                raise FolderError("服务未返回分享链接标识", True)
            if job["kind"] not in ("folder", "link"):
                fields = ("added", "removed", "skipped_ids", "deferred_ids")
                if any(not isinstance(result.get(key), list) for key in fields):
                    raise FolderError("增量同步结果不完整，请核对服务响应", True)
            if payload.get("invite_slug") and result.get("invite_url_unchanged") is not True:
                raise FolderError("固定链接已变化，请核对原链接")
        except FolderError as exc:
            status = "retry" if exc.retryable and job["attempts"] < 7 else "failed"
            await self.finish(job, status, str(exc))
            return
        summary = {k: result[k] for k in ("folder_id", "slug", "url", "added", "removed", "link_added",
                                           "link_removed", "skipped_ids", "deferred_ids") if k in result}
        skipped = result.get("skipped_ids", [])
        deferred = result.get("deferred_ids", [])
        if skipped and job["kind"] not in ("folder", "link"):
            await self.finish(job, "partial", f"无法加入的频道 {skipped}", summary)
        elif deferred:
            await self.finish(job, "deferred", f"保留最后一个频道 {deferred}，待补移除", summary)
        else:
            detail = f"已跳过 {skipped}" if skipped else ""
            await self.finish(job, "done", detail, summary)
        if payload.get("remove") and not deferred and not set(payload["remove"]).intersection(skipped):
            await self.retire_removals(job, payload["remove"])

    async def retire_removals(self, job, removed):
        # 恢复完成时已补移除，先前的失效任务即使延迟或超时也无需再发。
        rows = await self.db._fetch_all(
            """SELECT id, payload FROM folder_jobs WHERE source_group_id=? AND revision=? AND id<?
               AND kind='invalid' AND status IN ('retry','deferred','failed','pending')""",
            (job["source_group_id"], job["revision"], job["id"]),
        )
        for row in rows:
            if json.loads(row["payload"])["remove"] == removed:
                await self.db._execute(
                    """UPDATE folder_jobs SET status='done', detail='已补移除', notice_due=NULL,
                       updated_at=CURRENT_TIMESTAMP WHERE id=?""", (row["id"],),
                )

    async def finish(self, job, status, detail, result=None):
        now = int(time.time())
        due = now + min(900, 10 * 2 ** job["attempts"]) if status == "retry" else 0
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
