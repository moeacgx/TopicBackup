"""使用面板已登录的用户会话维护 Telegram 文件夹和原分享链接。"""

import asyncio
import json
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlsplit

from telethon import errors, functions, types, utils

from app.folder_sync_store import applicable_changes, valid_ids
from app.services.bounded_client import fail_on_flood_wait
from app.services.folder_api import FolderError
from app.services.telegram_manager import USER_KEY_UNKNOWN


INVALID_LINK = "原分享链接已失效或不属于这个文件夹，请核对原链接"
CATEGORIES = ("contacts", "non_contacts", "groups", "broadcasts", "bots")


class LoginRequired(FolderError):
    def __init__(self):
        super().__init__("请先在系统设置中登录 Telegram 用户账号")


def _title(folder):
    return getattr(folder.title, "text", folder.title)


async def _filters(client):
    result = await client(functions.messages.GetDialogFiltersRequest())
    return [item for item in result.filters if isinstance(item, (types.DialogFilter, types.DialogFilterChatlist))]


async def _folder(client, folder_id):
    for item in await _filters(client):
        if item.id == folder_id:
            return item
    raise FolderError("文件夹已失效，请重新选择")


async def _members(client, folder):
    # 已失效的频道可能无法再解析实体，直接使用置顶和普通会话的带标记 ID。
    return {await client.get_peer_id(peer): peer for peer in [*folder.pinned_peers, *folder.include_peers]}


def _can_share(entity):
    if entity.creator or (entity.admin_rights and entity.admin_rights.invite_users):
        return True
    if not isinstance(entity, types.Channel) or entity.join_request:
        return False
    return bool(entity.username or any(name.active for name in entity.usernames or []))


async def _candidates(client, chat_ids, *, sharing, folder_only=None):
    wanted = set(chat_ids)
    peers = {}
    if not wanted:
        return peers

    def collect(chat_id, entity, peer):
        if (isinstance(entity, (types.Channel, types.Chat)) and not entity.left
                and not getattr(entity, "deactivated", False) and not getattr(entity, "migrated_to", None)):
            if not sharing or _can_share(entity):
                peers[chat_id] = peer
            elif folder_only is not None:
                folder_only[chat_id] = peer

    # 刚恢复的频道已有当前用户的访问凭据，会话列表可能尚未刷新。
    if folder_only is not None and len(wanted) == 1:
        chat_id = next(iter(wanted))
        try:
            entity = await client.get_entity(chat_id)
        except (errors.ChannelPrivateError, errors.ChannelInvalidError):
            return peers
        except ValueError as exc:
            # 用户会话缺少实体缓存时，仍可通过会话列表找到该频道。
            if str(exc).startswith("Request was unsuccessful"):
                raise
        else:
            if isinstance(entity, (types.Channel, types.Chat)) and utils.get_peer_id(entity) == chat_id:
                collect(chat_id, entity, utils.get_input_peer(entity))
                return peers
    async for dialog in client.iter_dialogs():
        if dialog.id not in wanted:
            continue
        wanted.remove(dialog.id)
        collect(dialog.id, dialog.entity, dialog.input_entity)
        if not wanted:
            break
    return peers


def _link_info(invite):
    url = urlsplit(invite.url)
    if url.scheme == "tg":
        slug = parse_qs(url.query).get("slug", [""])[0]
    else:
        slug = url.path.rstrip("/").rsplit("/", 1)[-1]
    if not slug:
        raise FolderError(INVALID_LINK)
    return {
        "url": invite.url, "slug": slug, "title": invite.title,
        "chat_ids": [utils.get_peer_id(peer) for peer in invite.peers],
        "chat_count": len(invite.peers),
    }


async def _invites(client, folder):
    if not isinstance(folder, types.DialogFilterChatlist):
        return []
    result = await client(functions.chatlists.GetExportedInvitesRequest(types.InputChatlistDialogFilter(folder.id)))
    return [_link_info(invite) for invite in result.invites if not getattr(invite, "revoked", False)]


async def _invite(client, folder, slug):
    for invite in await _invites(client, folder):
        if invite["slug"] == slug:
            return invite
    raise FolderError(INVALID_LINK)


def _verify_link(actual, original, desired):
    if actual["url"] != original["url"]:
        raise FolderError(INVALID_LINK)
    if set(actual["chat_ids"]) != set(desired):
        raise FolderError("分享范围发生变化，将重新计算增量", True)


def _check_exportable(folder):
    rules = (*CATEGORIES, "exclude_muted", "exclude_read", "exclude_archived")
    if getattr(folder, "exclude_peers", None) or any(getattr(folder, key, False) for key in rules):
        raise FolderError("含自动分类或排除规则的文件夹无法分享，请选择仅含指定会话的文件夹")


async def _save(client, folder):
    if not await client(functions.messages.UpdateDialogFilterRequest(id=folder.id, filter=folder)):
        raise FolderError("Telegram 尚未确认文件夹更新", True)


async def _collect_invalid(client, folder_id, payload, before_write):
    channel_id = payload["add"][0]
    folder = await _folder(client, folder_id)
    if isinstance(folder, types.DialogFilterChatlist):
        raise FolderError("失效频道文件夹已分享，请重新选择未分享的文件夹")
    result = {"added": [], "removed": [], "skipped_ids": [], "deferred_ids": []}
    if channel_id in await _members(client, folder):
        return result
    if channel_id in [await client.get_peer_id(peer) for peer in folder.exclude_peers]:
        raise FolderError("失效频道文件夹已手动排除此频道，请先核对排除规则")
    # 此时已从原文件夹移除，使用当前账号会话中缓存的频道凭据。
    try:
        peer = await client.get_input_entity(channel_id)
    except ValueError as exc:
        if str(exc).startswith("Request was unsuccessful"):
            raise
        raise FolderError(f"账号已无法访问失效频道 {channel_id}，详情见封禁记录") from None
    if await _folder(client, folder_id) != folder:
        raise FolderError("失效频道文件夹已变化，将重新核对", True)
    await before_write()
    folder.include_peers.append(peer)
    try:
        await _save(client, folder)
    except (errors.ChannelPrivateError, errors.ChannelInvalidError) as exc:
        raise FolderError(f"Telegram 拒绝转存失效频道 {channel_id}，详情见封禁记录") from exc
    if channel_id not in await _members(client, await _folder(client, folder_id)):
        raise FolderError("Telegram 尚未确认转存到失效频道文件夹", True)
    result["added"] = [channel_id]
    return result


async def _sync(client, folder_id, payload, *, before_write, automatic_add=False):
    preview = before_write is None
    folder = await _folder(client, folder_id)
    members = await _members(client, folder)
    slug = payload.get("invite_slug")
    invite = await _invite(client, folder, slug) if slug else None
    shared = invite["chat_ids"] if invite else []
    excluded = {await client.get_peer_id(peer) for peer in getattr(folder, "exclude_peers", [])}
    add = payload["add"]
    # 初始化只允许把预览中明确确认的频道加入固定链接。
    share = set(payload.get("link_add", add)) if invite else set()
    needed = [key for key in add if key not in members or (key in share and key not in shared)]
    folder_only = {}
    candidates = await _candidates(
        client, needed, sharing=bool(invite), folder_only=folder_only,
    )
    candidates.update(folder_only)
    skipped = [key for key in needed if key not in candidates or key in excluded]
    if skipped and not preview:
        raise FolderError(f"请核对频道成员状态、排除规则和分享权限：{skipped}")
    link_skipped = [key for key in folder_only if key in share and key not in shared and key not in skipped]
    if link_skipped and not (preview or automatic_add):
        raise FolderError("频道分享权限已变化，请重新预览初始化")
    added = [key for key in add if key not in members and key not in skipped]
    if "folder_add" in payload and not set(added).issubset(payload["folder_add"]):
        raise FolderError("预览后文件夹内容已变化，请重新预览初始化")
    link_added = [key for key in add if key in share and key not in shared and key not in skipped and key not in folder_only]
    # 原链接尚不能接纳替换频道时，保留旧项，补齐权限重试时一起替换。
    dropping = set() if link_skipped else set(payload["remove"])
    deferred = []
    # 固定链接可能仅分享文件夹的一部分，两个范围都要各自保留最后一项。
    if shared and not link_added and dropping.issuperset(shared):
        deferred.append(shared[-1])
        dropping.remove(shared[-1])
    automatic = any(getattr(folder, key, False) for key in CATEGORIES)
    if members and not automatic and not added and dropping.issuperset(members):
        last = next(reversed(members))
        deferred.append(last)
        dropping.remove(last)
    removed = [key for key in members if key in dropping]
    link_removed = [key for key in shared if key in dropping]
    result = {
        "added": added, "removed": removed, "deferred_ids": deferred, "skipped_ids": skipped,
        "link_added": link_added, "link_removed": link_removed,
        "link_skipped_ids": link_skipped,
        "invite_url_unchanged": True if invite else None,
    }
    if preview and payload.get("archive_after_add"):
        result["archive_ids"] = added
    if preview or not (added or removed or link_added or link_removed):
        return result

    desired = [key for key in shared if key not in dropping] + link_added
    peers = {**members, **candidates}
    if invite and not set(desired).issubset(peers):
        raise FolderError("原链接包含文件夹中找不到的会话，请先核对分享范围")
    if await _folder(client, folder_id) != folder:
        raise FolderError("文件夹已变化，将重新计算增量", True)

    # 先加入新频道，再原位编辑链接，最后清理旧频道。任一步中断都按最新内容重算。
    folder.include_peers.extend(candidates[key] for key in added)
    editing = bool(link_added or link_removed)
    if editing:
        if added:
            await before_write(added)
            await _save(client, folder)
        _verify_link(await _invite(client, folder, slug), invite, shared)
        await before_write()
        updated = await client(functions.chatlists.EditExportedInviteRequest(
            types.InputChatlistDialogFilter(folder_id), slug, peers=[peers[key] for key in desired],
        ))
        _verify_link(_link_info(updated), invite, desired)
        if removed:
            folder = await _folder(client, folder_id)
    if removed or (added and not editing):
        for field in ("pinned_peers", "include_peers"):
            kept = [peer for peer in getattr(folder, field) if await client.get_peer_id(peer) not in dropping]
            setattr(folder, field, kept)
        await before_write([] if editing else added)
        await _save(client, folder)
    latest = await _folder(client, folder_id)
    actual = await _members(client, latest)
    if not set(add).issubset(actual) or dropping.intersection(actual):
        raise FolderError("Telegram 尚未确认文件夹内容", True)
    if invite:
        _verify_link(await _invite(client, latest, slug), invite, desired)
    return result


class BuiltinFolders:
    def __init__(self, telegram, db):
        self.telegram = telegram
        self.db = db

    @asynccontextmanager
    async def _session(self, account=None, user_id=None):
        try:
            with fail_on_flood_wait():
                async with asyncio.timeout(45), self.telegram.user_session() as client:
                    me = await client.get_me()
                    if not me:
                        raise LoginRequired()
                    if (account is not None and account != str(me.id)) or (user_id is not None and user_id != me.id):
                        raise FolderError("Telegram 登录账号已切换，请重新选择账号和文件夹")
                    yield client, me
        except errors.FloodError as exc:
            seconds = getattr(exc, "seconds", 0)
            message = f"Telegram 限流，请等待 {seconds} 秒" if seconds else "Telegram 限流，请稍后重试"
            raise FolderError(message, True, retry_after=seconds) from None
        except errors.AuthKeyNotFound:
            raise FolderError(USER_KEY_UNKNOWN, True) from None
        except errors.UnauthorizedError:
            raise LoginRequired() from None
        except errors.RPCError as exc:
            reason = f"{type(exc).__name__} {exc.message}".upper()
            if "INVITE" in reason and ("INVALID" in reason or "EXPIRED" in reason):
                raise FolderError(INVALID_LINK) from None
            raise FolderError(f"Telegram 操作失败（{type(exc).__name__}）", abs(exc.code) >= 500) from None
        except ValueError as exc:
            # Telethon 1.41.2 默认在服务端错误重试耗尽时抛出 ValueError。
            if not str(exc).startswith("Request was unsuccessful"):
                raise
            raise FolderError("Telegram 暂时未能完成请求", True) from None
        except OSError:
            raise FolderError("Telegram 连接失败或超时", True) from None
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            raise FolderError("Telegram 连接中断", True) from None

    async def check_login(self):
        async with self._session() as (client, _):
            await _filters(client)

    async def current_user(self, account=None, user_id=None):
        async with self._session(account, user_id) as (_, me):
            return me

    async def accounts(self):
        try:
            me = await self.current_user()
        except LoginRequired:
            return []
        return [{"account": str(me.id), "user_id": me.id, "username": me.username,
                 "first_name": me.first_name, "current": True, "unavailable": False}]

    async def folders(self, account):
        async with self._session(account) as (client, me):
            rows = []
            for folder in await _filters(client):
                rows.append({
                    "id": folder.id, "title": _title(folder), "chat_count": len(await _members(client, folder)),
                    "shared": isinstance(folder, types.DialogFilterChatlist),
                })
            return {"user_id": me.id, "folders": rows}

    async def links(self, account, user_id, folder_id):
        async with self._session(account, user_id) as (client, _):
            invites = await _invites(client, await _folder(client, folder_id))
            return [{key: row[key] for key in ("slug", "title", "url", "chat_count")} for row in invites]

    async def chats(self, account, user_id, folder_id):
        async with self._session(account, user_id) as (client, _):
            folder = await _folder(client, folder_id)
            _check_exportable(folder)
            members = await _members(client, folder)
            shareable = await _candidates(client, members, sharing=True)
            return [{"id": key, "shareable": key in shareable} for key in members]

    async def preview_folder(self, payload):
        async with self._session(payload["account"], payload["user_id"]) as (client, _):
            allowed = await _candidates(client, payload["chats"], sharing=True)
            return {"added": list(allowed), "skipped_ids": [key for key in payload["chats"] if key not in allowed]}

    async def preview_sync(self, folder_id, payload):
        async with self._session(payload["account"], payload["user_id"]) as (client, _):
            return await _sync(client, folder_id, payload, before_write=None)

    async def write(self, job, payload):
        async with self._session(payload["account"], payload["user_id"]) as (client, _):
            if job["kind"] not in ("folder", "link"):
                async def check_bindings(adding=()):
                    changes = await applicable_changes(self.db, job, payload)
                    if changes != (payload["add"], payload["remove"]):
                        raise FolderError("频道绑定已变化，将重新计算增量", True)
                    if adding and payload.get("archive_after_add"):
                        # 先记录本次新增范围。若写入后断线，重试仍能补归档，且不触碰原有会话。
                        payload["archive_ids"] = sorted(set(payload.get("archive_ids", [])) | set(adding))
                        await self.db._execute(
                            "UPDATE folder_jobs SET payload=? WHERE id=?", (json.dumps(payload), job["id"]),
                        )

                if job["kind"] == "collect":
                    return await _collect_invalid(client, job["folder_id"], payload, check_bindings)
                if job["kind"] == "archive":
                    members = await _members(client, await _folder(client, job["folder_id"]))
                    archive_ids = [key for key in payload["add"] if key in members]
                    if archive_ids:
                        await check_bindings()
                        await client.edit_folder([members[key] for key in archive_ids], folder=1)
                    return {"archived": archive_ids}
                return await _sync(
                    client, job["folder_id"], payload, before_write=check_bindings,
                    automatic_add=job["kind"] in ("bind", "completed"),
                )
            # Telegram 创建接口没有幂等键。发送前持久化对照信息，超时重启先查结果。
            if job["creation_state"]:
                return await self._recover_creation(client, job, payload)
            peers = await _candidates(client, payload["chats"], sharing=True)
            if not peers or set(peers) != set(payload["chats"]):
                raise FolderError("频道成员或分享权限已变化，请重新预览")
            if job["kind"] == "folder":
                filters = await _filters(client)
                if not set(peers).issubset(await valid_ids(self.db, job["source_group_id"])):
                    raise FolderError("任务组频道已变化，请重新预览")
                folder_id = max((item.id for item in filters), default=1) + 1
                folder = types.DialogFilter(
                    id=folder_id, title=types.TextWithEntities(text=payload["title"], entities=[]),
                    pinned_peers=[], include_peers=list(peers.values()), exclude_peers=[],
                )
                checkpoint = {"folder_id": folder_id}
                request = functions.messages.UpdateDialogFilterRequest(id=folder_id, filter=folder)
            else:
                folder = await _folder(client, job["folder_id"])
                _check_exportable(folder)
                members = await _members(client, folder)
                if not set(peers).issubset(members):
                    raise FolderError("文件夹已变化，请重新预览分享范围")
                checkpoint = {"slugs": [row["slug"] for row in await _invites(client, folder)]}
                request = functions.chatlists.ExportChatlistInviteRequest(
                    types.InputChatlistDialogFilter(folder.id), payload["title"], list(peers.values()),
                )
            await self.db._execute(
                "UPDATE folder_jobs SET creation_state=? WHERE id=?", (json.dumps(checkpoint), job["id"]),
            )
            try:
                response = await client(request)
            except errors.RPCError as exc:
                if 400 <= exc.code < 500:
                    # 明确被 Telegram 拒绝的请求可在修正权限或限流结束后再次提交。
                    await self.db._execute("UPDATE folder_jobs SET creation_state=NULL WHERE id=?", (job["id"],))
                raise
            if job["kind"] == "folder":
                if not response:
                    raise FolderError("Telegram 尚未确认创建文件夹", True)
                return checkpoint
            return _link_info(response.invite)

    async def _recover_creation(self, client, job, payload):
        checkpoint = json.loads(job["creation_state"])
        expected = set(payload["chats"])
        if job["kind"] == "folder":
            for folder in await _filters(client):
                if folder.id == checkpoint["folder_id"] and _title(folder) == payload["title"]:
                    if set(await _members(client, folder)) == expected:
                        return checkpoint
        else:
            folder = await _folder(client, job["folder_id"])
            matches = [link for link in await _invites(client, folder)
                       if link["slug"] not in checkpoint["slugs"] and link["title"] == payload["title"]
                       and set(link["chat_ids"]) == expected]
            if len(matches) == 1:
                return matches[0]
        raise FolderError("未能确认上次创建结果，请刷新并核对已有文件夹或分享链接后再决定是否新建")
