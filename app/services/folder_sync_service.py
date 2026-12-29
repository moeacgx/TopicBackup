"""面板配置、人工预览和确认。所有写操作先固化目标和请求参数。"""

import asyncio
import json
import time
import uuid

from app.folder_sync_store import INSERT_JOB, sync_payload, valid_channel_titles, valid_ids
from app.services.builtin_folders import BuiltinFolders
from app.services.folder_api import FolderAPI, FolderError, normalize_root


class FolderSyncService:
    def __init__(self, db, telegram):
        self.db = db
        self.builtin = BuiltinFolders(telegram, db)
        self.lock = asyncio.Lock()
        self.previews = {}

    async def connection(self, service_id=None):
        row = await self.db._fetch_one(
            """SELECT mode, root, service_id,
                      CASE WHEN mode='builtin' AND inactive_root=root THEN inactive_token ELSE token END AS token
               FROM folder_service JOIN folder_mode USING(id) WHERE id=1"""
        )
        if service_id is not None and row["service_id"] != service_id:
            raise FolderError("同步模式或服务地址已变更，请重新打开设置")
        return row

    async def client(self, service_id):
        row = await self.connection(service_id)
        if row["mode"] == "builtin":
            return self.builtin
        return FolderAPI(row["root"], row["token"])

    async def public_connection(self):
        row = await self.connection()
        return {
            "mode": row["mode"], "root": row["root"], "service_id": row["service_id"],
            "configured": row["mode"] == "builtin" or bool(row["token"]),
            "remote_configured": bool(row["token"]),
        }

    async def configure(self, payload, test=False):
        async with self.lock:
            saved = await self.connection(payload.service_id)
            root, token = saved["root"], saved["token"]
            if payload.mode == "remote":
                root = normalize_root(payload.root)
                supplied = payload.token.get_secret_value().strip()
                if root != saved["root"] and not supplied:
                    raise FolderError("服务地址已改变，请为新地址重新输入 Token")
                token = supplied or token
                client = FolderAPI(root, token)
                if test:
                    await client.request("/health")
                    return {"ok": True}
            elif test:
                await self.builtin.check_login()
                return {"ok": True}
            service_id = saved["service_id"]
            if payload.mode != saved["mode"] or root != saved["root"]:
                service_id = uuid.uuid4().hex
            await self.db.save_folder_service(payload.mode, root, token, service_id)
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
        cloning = []
        if config and not stale and config["enabled"] and config["add_completed"]:
            cloning = await self.db._fetch_all(
                """SELECT q.id, q.topic_id, q.status, q.new_channel_chat_id AS channel_id,
                          t.title, q.folder_revision=? AS same_config
                   FROM recovery_queue q JOIN topic_bindings b USING(source_group_id, topic_id)
                   LEFT JOIN topics t USING(source_group_id, topic_id)
                   WHERE q.source_group_id=? AND b.active=1 AND b.failed_at IS NULL
                     AND q.new_channel_chat_id=b.channel_chat_id
                     AND (q.status IN ('pending','running','stopping','waiting_standby')
                          OR (b.folder_pending_old_id IS NOT NULL AND q.status IN ('failed','stopped')
                              AND q.id=(SELECT MAX(r.id) FROM recovery_queue r
                                        WHERE r.source_group_id=b.source_group_id AND r.topic_id=b.topic_id)))
                   ORDER BY q.id""", (revision, group_id),
            )
        jobs = await self.db._fetch_all(
            """SELECT id, kind, status, attempts, due, detail, updated_at, result, revision, service_id,
                      folder_id, payload FROM folder_jobs WHERE source_group_id=?
               AND ((service_id=? AND revision=? AND status NOT IN ('done','obsolete','skipped'))
                    OR id IN (SELECT id FROM folder_jobs WHERE source_group_id=? ORDER BY id DESC LIMIT 10))
               ORDER BY id DESC""",
            (group_id, service["service_id"], revision, group_id),
        )
        for job in jobs:
            payload = json.loads(job.pop("payload"))
            if job["kind"] in ("bind", "completed", "invalid", "collect", "archive"):
                job["add"] = payload["add"]
                job["remove"] = payload["remove"]
                job["sync_link"] = bool(payload.get("invite_slug"))
            job["account"] = payload["account"]
            job["user_id"] = payload["user_id"]
            job["result"] = json.loads(job["result"]) if job["result"] else {}
            if job["status"] not in ("done", "skipped") and (
                job["service_id"] != service["service_id"] or job["revision"] != revision
            ):
                job["status"] = "obsolete"
        return {**service, "config": None if stale else config, "revision": revision,
                "stale": stale, "cloning": cloning, "jobs": jobs}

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
        invalid_folder_id = values["invalid_folder_id"] if values["remove_invalid"] else 0
        values["invalid_folder_id"] = invalid_folder_id
        if invalid_folder_id == folder_id:
            raise FolderError("失效频道文件夹必须与同步文件夹不同")
        # 服务不可用时仍允许停止原有同步。
        target_keys = ("service_id", "account", "user_id", "folder_id", "invite_slug")
        same_target = saved and all(values[k] == saved[k] for k in target_keys)
        same_sync = saved and all(saved[k] == v for k, v in values.items() if k != "notify_failure")
        if not same_sync and (values["enabled"] or not same_target):
            client = await self.client(service_id)
            if values["archive_after_add"] and client is not self.builtin:
                raise FolderError("远程模式暂不支持自动归档")
            folders = await client.folders(account)
            if folders["user_id"] != user_id or not any(f["id"] == folder_id for f in folders["folders"]):
                raise FolderError("账号身份或文件夹已变化，请重新选择")
            if invalid_folder_id and not any(f["id"] == invalid_folder_id and not f["shared"] for f in folders["folders"]):
                raise FolderError("请选择当前账号下未分享的失效频道文件夹")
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
                       folder_id, invite_slug, enabled, remove_invalid, add_completed, sync_link, notify_failure,
                       archive_after_add, invalid_folder_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(source_group_id) DO UPDATE SET revision=excluded.revision,
                       service_id=excluded.service_id, account=excluded.account, user_id=excluded.user_id,
                       folder_id=excluded.folder_id, invite_slug=excluded.invite_slug, enabled=excluded.enabled,
                       remove_invalid=excluded.remove_invalid, add_completed=excluded.add_completed,
                       sync_link=excluded.sync_link, notify_failure=excluded.notify_failure,
                       archive_after_add=excluded.archive_after_add, invalid_folder_id=excluded.invalid_folder_id""",
                (group_id, uuid.uuid4().hex, service_id, account, user_id, folder_id, values["invite_slug"],
                 values["enabled"], values["remove_invalid"], values["add_completed"],
                 values["sync_link"], values["notify_failure"], values["archive_after_add"], invalid_folder_id),
            )
            return await self.group(group_id)

    async def preview(self, group_id, selection):
        client = await self.client(selection.service_id)
        config = await self.checked_config(group_id, selection.revision)
        kind, folder_id = selection.kind, selection.folder_id
        payload = {"account": selection.account, "user_id": selection.user_id}
        titles = {}
        if kind == "link":
            chats = await client.chats(selection.account, selection.user_id, folder_id)
            ids = [chat["id"] for chat in chats if chat["shareable"]]
            skipped = [chat["id"] for chat in chats if not chat["shareable"]]
            payload.update(title=selection.title, chats=ids)
            result = {"added": ids, "skipped_ids": skipped}
        else:
            titles = await valid_channel_titles(self.db, group_id)
            ids = list(titles)
            if not ids:
                raise FolderError("任务组暂无已就绪的有效频道")
            if kind == "folder":
                folder_id = 0
                result = await client.preview_folder({**payload, "chats": ids})
                allowed = set(result["added"])
                payload.update(title=selection.title, chats=[channel for channel in ids if channel in allowed])
            else:
                if not config or not config["enabled"] or any(
                    config[k] != getattr(selection, k)
                    for k in ("service_id", "account", "user_id", "folder_id")
                ):
                    raise FolderError("请先保存并开启当前任务组同步")
                payload = sync_payload(config, ids, [])
                result = await client.preview_sync(folder_id, payload)
                if client is self.builtin:
                    # 固化用户看到的差量。只确认加入文件夹的私有频道，后续权限变化也不能扩大分享范围。
                    changes = set(result["added"]) | set(result["link_added"])
                    payload["add"] = [channel for channel in ids if channel in changes]
                    if config["sync_link"]:
                        payload["folder_add"] = result["added"]
                        payload["link_add"] = result["link_added"]
                else:
                    skipped = set(result.get("skipped_ids", []))
                    payload["add"] = [channel for channel in ids if channel not in skipped]
        request_id = uuid.uuid4().hex
        payload["request_id"] = request_id
        self.previews[group_id] = (time.monotonic(), selection, folder_id, payload, ids)
        return {"request_id": request_id, "ids": ids, "titles": titles,
                "can_write": bool(payload.get("chats") or payload.get("add")),
                **{key: result.get(key, []) for key in ("added", "link_added", "link_skipped_ids", "skipped_ids",
                                                       "deferred_ids", "archive_ids")}}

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
            connection = await self.connection(selection.service_id)
            await self.checked_config(group_id, selection.revision)
            if connection["mode"] == "builtin":
                await self.builtin.current_user(selection.account, selection.user_id)
            if selection.kind != "link" and ids != await valid_ids(self.db, group_id):
                raise FolderError("任务组频道已变化，请重新预览")
            job_id = await self.db._execute(INSERT_JOB, (
                group_id, selection.service_id, selection.revision, key, selection.kind, folder_id,
                json.dumps(payload),
            ))
            self.previews.pop(group_id, None)
            return {"id": job_id}
