"""面板配置、人工预览和确认。所有写操作先固化目标和请求参数。"""

import asyncio
import json
import time
import uuid

from app.folder_sync_store import INSERT_JOB, VALID_CHANNELS, sync_payload
from app.services.folder_api import FolderAPI, FolderError, normalize_root


class FolderSyncService:
    def __init__(self, db):
        self.db = db
        self.lock = asyncio.Lock()
        self.previews = {}

    async def connection(self, service_id=None):
        row = await self.db._fetch_one("SELECT * FROM folder_service WHERE id=1")
        if service_id is not None and row["service_id"] != service_id:
            raise FolderError("服务地址已变更，请重新打开设置")
        return row

    async def client(self, service_id):
        row = await self.connection(service_id)
        return FolderAPI(row["root"], row["token"])

    async def public_connection(self):
        row = await self.connection()
        return {"root": row["root"], "configured": bool(row["token"]), "service_id": row["service_id"]}

    async def configure(self, root, token, service_id, test=False):
        root = normalize_root(root)
        async with self.lock:
            saved = await self.connection(service_id)
            if root != saved["root"]:
                if not token:
                    raise FolderError("服务地址已改变，请为新地址重新输入 Token")
                service_id = uuid.uuid4().hex
            token = token or saved["token"]
            client = FolderAPI(root, token)
            if test:
                await client.request("/health")
                return {"ok": True}
            await self.db._execute(
                "UPDATE folder_service SET root=?, token=?, service_id=? WHERE id=1",
                (root, token, service_id),
            )
            return await self.public_connection()

    async def config(self, group_id):
        if not await self.db.get_source_group_by_id(group_id):
            raise FolderError("任务组已删除")
        return await self.db._fetch_one("SELECT * FROM folder_config WHERE source_group_id=?", (group_id,))

    async def group(self, group_id):
        service = await self.public_connection()
        config = await self.config(group_id)
        stale = bool(config and service["service_id"] != config["service_id"])
        revision = config["revision"] if config else ""
        jobs = await self.db._fetch_all(
            """SELECT id, kind, status, attempts, due, detail, updated_at, result, revision, service_id,
                      folder_id, payload FROM folder_jobs WHERE source_group_id=?
               AND ((service_id=? AND revision=? AND status NOT IN ('done','obsolete'))
                    OR id IN (SELECT id FROM folder_jobs WHERE source_group_id=? ORDER BY id DESC LIMIT 10))
               ORDER BY id DESC""",
            (group_id, service["service_id"], revision, group_id),
        )
        for job in jobs:
            payload = json.loads(job.pop("payload"))
            job["account"] = payload["account"]
            job["user_id"] = payload["user_id"]
            job["result"] = json.loads(job["result"]) if job["result"] else {}
            if job["status"] != "done" and (job["service_id"] != service["service_id"] or job["revision"] != revision):
                job["status"] = "obsolete"
        return {**service, "config": None if stale else config, "revision": revision,
                "stale": stale, "jobs": jobs}

    async def checked_config(self, group_id, revision):
        config = await self.config(group_id)
        if (config or {}).get("revision", "") != revision:
            raise FolderError("任务组配置已经更新，请重新打开后核对")
        return config

    async def save(self, group_id, values):
        revision = values.pop("revision")
        service_id = values["service_id"]
        account, user_id, folder_id = values["account"], values["user_id"], values["folder_id"]
        saved = await self.checked_config(group_id, revision)
        # 服务不可用时仍允许停止原有同步。
        target_keys = ("service_id", "account", "user_id", "folder_id", "invite_slug")
        same_target = saved and all(values[k] == saved[k] for k in target_keys)
        same_sync = saved and all(saved[k] == v for k, v in values.items() if k != "notify_failure")
        if not same_sync and (values["enabled"] or not same_target):
            client = await self.client(service_id)
            folders = await client.folders(account)
            if folders["user_id"] != user_id or not any(f["id"] == folder_id for f in folders["folders"]):
                raise FolderError("账号身份或文件夹已变化，请重新选择")
            if values["sync_link"] or values["invite_slug"]:
                links = await client.links(account, user_id, folder_id)
                if not any(link["slug"] == values["invite_slug"] for link in links):
                    raise FolderError("请重新选择有效的固定链接")
        async with self.lock:
            await self.connection(service_id)
            await self.checked_config(group_id, revision)
            # 通知偏好与同步目标无关，保留正在克隆、排队和重试的任务。
            if same_sync:
                await self.db._execute(
                    "UPDATE folder_config SET notify_failure=? WHERE source_group_id=?",
                    (values["notify_failure"], group_id),
                )
                return await self.group(group_id)
            await self.db._execute(
                """INSERT INTO folder_config(source_group_id, revision, service_id, account, user_id,
                       folder_id, invite_slug, enabled, remove_invalid, add_completed, sync_link, notify_failure)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(source_group_id) DO UPDATE SET revision=excluded.revision,
                       service_id=excluded.service_id, account=excluded.account, user_id=excluded.user_id,
                       folder_id=excluded.folder_id, invite_slug=excluded.invite_slug, enabled=excluded.enabled,
                       remove_invalid=excluded.remove_invalid, add_completed=excluded.add_completed,
                       sync_link=excluded.sync_link, notify_failure=excluded.notify_failure""",
                (group_id, uuid.uuid4().hex, service_id, account, user_id, folder_id, values["invite_slug"],
                 values["enabled"], values["remove_invalid"], values["add_completed"],
                 values["sync_link"], values["notify_failure"]),
            )
            return await self.group(group_id)

    async def valid_ids(self, group_id):
        rows = await self.db._fetch_all(VALID_CHANNELS, (group_id,))
        return [row["channel_chat_id"] for row in rows]

    async def preview(self, group_id, selection):
        client = await self.client(selection.service_id)
        config = await self.checked_config(group_id, selection.revision)
        kind, folder_id = selection.kind, selection.folder_id
        payload = {"account": selection.account, "user_id": selection.user_id}
        if kind == "link":
            chats = await client.folder_items(selection.account, selection.user_id, folder_id, "chats")
            ids = [chat["id"] for chat in chats if chat["shareable"]]
            skipped = [chat["id"] for chat in chats if not chat["shareable"]]
            payload.update(title=selection.title, chats=ids)
            result = {"added": ids, "skipped_ids": skipped}
        else:
            ids = await self.valid_ids(group_id)
            if not ids:
                raise FolderError("任务组暂无已就绪的有效频道")
            if kind == "folder":
                folder_id = 0
                result = await client.request("/folders/preview", {**payload, "chats": ids})
                allowed = set(result["added"])
                payload.update(title=selection.title, chats=[channel for channel in ids if channel in allowed])
            else:
                if not config or not config["enabled"] or any(
                    config[k] != getattr(selection, k)
                    for k in ("service_id", "account", "user_id", "folder_id")
                ):
                    raise FolderError("请先保存并开启当前任务组同步")
                payload = sync_payload(config, ids, [])
                result = await client.request(f"/folders/{folder_id}/preview", payload)
                skipped = set(result.get("skipped_ids", []))
                payload["add"] = [channel for channel in ids if channel not in skipped]
        request_id = uuid.uuid4().hex
        payload["request_id"] = request_id
        self.previews[group_id] = (time.monotonic(), selection, folder_id, payload, ids)
        return {"request_id": request_id, "ids": ids, "can_write": bool(payload.get("chats") or payload.get("add")),
                **{key: result.get(key, []) for key in ("added", "link_added", "skipped_ids", "deferred_ids")}}

    async def confirm(self, group_id, request_id):
        async with self.lock:
            key = "manual:" + request_id
            existing = await self.db._fetch_one(
                "SELECT id FROM folder_jobs WHERE event_key=? AND source_group_id=?", (key, group_id),
            )
            if existing:
                return existing
            preview = self.previews.get(group_id)
            if not preview or time.monotonic() - preview[0] > 600:
                raise FolderError("预览已过期，请重新预览")
            _, selection, folder_id, payload, ids = preview
            if request_id != payload["request_id"] or not (payload.get("chats") or payload.get("add")):
                raise FolderError("预览已变更或没有可写入的频道，请重新预览")
            await self.connection(selection.service_id)
            await self.checked_config(group_id, selection.revision)
            if selection.kind != "link" and ids != await self.valid_ids(group_id):
                raise FolderError("任务组频道已变化，请重新预览")
            job_id = await self.db._execute(INSERT_JOB, (
                group_id, selection.service_id, selection.revision, key, selection.kind, folder_id,
                json.dumps(payload),
            ))
            self.previews.pop(group_id, None)
            return {"id": job_id}
