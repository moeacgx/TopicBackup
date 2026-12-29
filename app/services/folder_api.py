"""telegram-agentcli 独立 REST 客户端。"""

import asyncio
import http.client
import json
from urllib.parse import urlencode, urlsplit


class FolderError(Exception):
    def __init__(self, message: str, retryable: bool = False, *, retry_after: int = 0):
        super().__init__(message)
        self.retryable = retryable
        self.retry_after = retry_after


def normalize_root(value: str) -> str:
    root = value.strip().rstrip("/")
    try:
        parts = urlsplit(root)
        if (parts.scheme in ("http", "https") and parts.hostname and parts.username is None
                and parts.port != 0 and not parts.query and not parts.fragment
                and "\\" not in root and root.isascii() and all(ord(c) > 32 for c in root)):
            return root
    except ValueError:
        pass
    raise FolderError("请填写 HTTP 或 HTTPS 服务根地址，去掉凭据、查询参数和片段")


class FolderAPI:
    def __init__(self, root: str, token: str):
        self.root = urlsplit(normalize_root(root))
        if not token or not token.isascii() or not token.isprintable():
            raise FolderError("请先在系统设置中填写有效的文件夹服务 Token")
        self._token = token

    async def request(self, path, payload=None, **query):
        if query:
            path += "?" + urlencode(query)
        return await asyncio.to_thread(self._send, path, payload)

    def _send(self, path, payload):
        # 直接请求配置的主机，禁止重定向把 Bearer 凭据带到其他地址。
        transport = http.client.HTTPSConnection if self.root.scheme == "https" else http.client.HTTPConnection
        connection = transport(self.root.hostname, self.root.port, timeout=35)
        body = json.dumps(payload).encode() if payload is not None else None
        try:
            connection.request(
                "POST" if body is not None else "GET", self.root.path + "/api/v1" + path,
                body, {"Authorization": "Bearer " + self._token, "Content-Type": "application/json"},
            )
            response = connection.getresponse()
            status = response.status
            raw = response.read()
        except (OSError, http.client.HTTPException):
            raise FolderError("文件夹服务连接失败或超时", True) from None
        finally:
            connection.close()
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if not isinstance(data, dict) or not 200 <= status < 300 or data.get("success") is not True:
            retryable = status in (408, 429) or status >= 500 or 200 <= status < 300
            message = "文件夹服务响应异常"
            if isinstance(data, dict):
                if isinstance(data.get("retryable"), bool):
                    retryable = data["retryable"]
                if data.get("code"):
                    message = str(data["code"]) + " " + str(data.get("error", ""))
            message = message.replace(self._token, "***")[:240]
            raise FolderError(f"HTTP {status} · {message}", retryable)
        return data

    async def accounts(self):
        data = await self.request("/accounts")
        return [{key: row.get(key) for key in ("account", "username", "user_id", "current")}
                | {"unavailable": bool(row.get("error"))} for row in data["accounts"]]

    async def folders(self, account):
        data = await self.request("/folders", account=account)
        if data.get("account") != account or type(data.get("user_id")) is not int or data["user_id"] <= 0:
            raise FolderError("无法确认账号身份，请刷新账号")
        return {"user_id": data["user_id"], "folders": [
            {key: row[key] for key in ("id", "title", "chat_count", "shared")} for row in data["folders"]
        ]}

    async def folder_items(self, account, user_id, folder_id, resource):
        data = await self.request(f"/folders/{folder_id}/{resource}", account=account)
        if (data.get("account"), data.get("user_id"), data.get("folder_id")) != (account, user_id, folder_id):
            raise FolderError("账号或文件夹已变化，请重新选择")
        return data[resource]

    async def links(self, account, user_id, folder_id):
        rows = await self.folder_items(account, user_id, folder_id, "links")
        return [{key: row[key] for key in ("slug", "title", "url", "chat_count")} for row in rows]

    async def chats(self, account, user_id, folder_id):
        return await self.folder_items(account, user_id, folder_id, "chats")

    async def preview_folder(self, payload):
        return await self.request("/folders/preview", payload)

    async def preview_sync(self, folder_id, payload):
        return await self.request(f"/folders/{folder_id}/preview", payload)

    async def write(self, job, payload):
        if job["kind"] == "collect":
            info = await self.folders(payload["account"])
            if info["user_id"] != payload["user_id"] or not any(
                f["id"] == job["folder_id"] and f["shared"] is False for f in info["folders"]
            ):
                raise FolderError("失效频道文件夹已失效、已分享或账号已变更，请重新核对")
        folder_path = f"/folders/{job['folder_id']}"
        path = {"folder": "/folders", "link": folder_path + "/links"}.get(job["kind"], folder_path + "/sync")
        return await self.request(path, payload)
