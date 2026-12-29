"""按接收号清查频道。历史记录用于定位，永久解散以频道主实时查到的限制为准。"""

import asyncio
import uuid

from telethon import errors, functions, types, utils

from app.services.bounded_client import fail_on_flood_wait
from app.services.channel_automation import participants
from app.services.channel_owners import owned_broadcast, public_channel, terms_restricted
from app.services.telegram_accounts import AccountIssue
from app.services.telegram_links import extract_public_username


OCCUPIED = {
    'bound': '仍绑定话题，包括已暂停的绑定',
    'busy': '恢复或文件夹同步任务正在使用',
    'finishing': '交接尚未完成',
}


class ChannelCleanup:
    def __init__(self, accounts, owners, channel_service):
        self.accounts = accounts
        self.store = accounts.store
        self.owners = owners
        self.channel_service = channel_service
        self._lock = asyncio.Lock()
        self._scan_id = None
        self._eligible = {}

    async def scan(self):
        async with self._lock:
            self._eligible.clear()
            self._scan_id = uuid.uuid4().hex
            accounts = await self.store.accounts()
            identities = {row['id']: row['user_id'] for row in accounts}
            history = await self.store.cleanup_history()
            occupied = await self.store.occupied()
            rows = []
            failures = []
            bot_id = await self._bot_id()
            for account in accounts:
                if account['role'] != 'receive':
                    continue
                key = account['id']
                try:
                    channels = await self.owners.refresh(key)
                except AccountIssue as exc:
                    failures.append({'receiver_id': key, 'detail': str(exc)})
                    continue
                client = self.accounts.manager(key).user_client
                for chat_id, channel in channels.items():
                    record = history.pop(chat_id, {})
                    status, reason = await self._classify(
                        client, channel, record, occupied.get(chat_id), identities, bot_id,
                    )
                    row = {
                        'chat_id': chat_id, 'receiver_id': key, 'title': channel.title,
                        'username': extract_public_username(channel), 'public': public_channel(channel),
                        'status': status, 'reason': reason, 'history': record.get('history'),
                    }
                    rows.append(row)
                    if status == 'invalid':
                        self._eligible[chat_id] = row

            failed = {item['receiver_id'] for item in failures}
            for chat_id, record in history.items():
                key = record['receiver_id']
                if not key and not record['history']:
                    continue
                if record['deleted_at']:
                    status, reason = 'deleted', '已由频道主解散'
                elif occupied.get(chat_id) == 'finishing':
                    status, reason = 'finishing', OCCUPIED['finishing']
                elif not key or key in failed:
                    status, reason = 'unknown', '未能核实当前频道主'
                else:
                    status, reason = await self._missing(key, chat_id)
                rows.append({
                    'chat_id': chat_id, 'receiver_id': key, 'title': record['title'] or str(chat_id),
                    'username': record['username'], 'public': record['was_public'],
                    'status': status, 'reason': reason, 'history': record['history'],
                })
            return {'scan_id': self._scan_id, 'rows': rows, 'failures': failures}

    async def _bot_id(self):
        try:
            async with asyncio.timeout(15):
                if await self.accounts.primary.is_bot_authorized():
                    return (await self.accounts.primary.bot_client.get_me()).id
        except Exception:
            return None
        return None

    async def _classify(self, client, channel, record, occupied, identities, bot_id):
        if record.get('deleted_at'):
            return 'deleted', '已由频道主解散'
        if occupied:
            if terms_restricted(channel):
                return 'busy', f'频道受限，{OCCUPIED[occupied]}'
            return occupied, OCCUPIED[occupied]
        if terms_restricted(channel):
            return 'invalid', 'Telegram 已确认全平台服务条款限制，接收号仍是频道主'
        if record.get('history'):
            return 'unknown', '有历史失效记录，本次未确认全平台限制'
        if record.get('publisher_id') or record.get('is_standby'):
            if not bot_id:
                return 'unknown', '无法核实 Bot 身份'
            publisher_id = identities.get(record.get('publisher_id') or 1)
            try:
                async with asyncio.timeout(15):
                    with fail_on_flood_wait():
                        members = await participants(client, channel, admins=True)
            except Exception:
                return 'unknown', '管理员列表暂时无法核实'
            for user_id, label in ((publisher_id, '发布号'), (bot_id, 'Bot')):
                if user_id not in members:
                    return 'rights', f'{label} 不在管理员列表中'
                rights = getattr(members[user_id][0], 'admin_rights', None)
                if not rights or not rights.post_messages or (user_id == bot_id and not rights.change_info):
                    return 'rights', f'{label} 缺少频道管理权限'
        if record.get('is_standby'):
            return 'ready', '备用池中的频道'
        return 'normal', '频道主可访问，未发现失效限制'

    async def _missing(self, receiver_id, chat_id):
        try:
            async with asyncio.timeout(12):
                with fail_on_flood_wait():
                    channel = await self.accounts.manager(receiver_id).user_client.get_entity(chat_id)
            if isinstance(channel, types.Channel) and not channel.creator:
                return 'other', '原接收号已不是频道主'
        except errors.ChannelInvalidError:
            return 'gone', '频道已失效或不存在，仅保留历史记录'
        except Exception:
            pass
        return 'unknown', '未在接收号名下找到，无法核实归属'

    async def dissolve(self, scan_id, chat_ids):
        async with self._lock:
            if scan_id != self._scan_id or not all(key in self._eligible for key in chat_ids):
                raise AccountIssue('检查结果已变化或包含不可解散的频道，请重新检查')
            results = []
            for chat_id in dict.fromkeys(chat_ids):
                row = self._eligible.pop(chat_id)
                item = {'chat_id': chat_id, 'title': row['title'], 'released': 0, 'ok': False}
                try:
                    await self._dissolve_one(row)
                except AccountIssue as exc:
                    item['detail'] = str(exc)
                except errors.FloodWaitError as exc:
                    item['detail'] = f'Telegram 要求等待 {exc.seconds} 秒，请稍后重新检查'
                except Exception as exc:
                    item['detail'] = f'解散结果未确认（{type(exc).__name__}），请重新检查'
                else:
                    item.update(ok=True, detail='已解散', released=int(row['public']))
                results.append(item)
            return {'results': results}

    async def _dissolve_one(self, row):
        chat_id = row['chat_id']
        key = row['receiver_id']
        db = self.store.db
        async with self.channel_service.standby_locks[chat_id], self.owners.locks[key]:
            with fail_on_flood_wait():
                async with asyncio.timeout(45):
                    client, _ = await self.accounts.require_user(key)
                    channel = await client.get_entity(chat_id)
                    if not owned_broadcast(channel) or utils.get_peer_id(channel) != chat_id:
                        raise AccountIssue('频道主已变化，已跳过')
                    if not terms_restricted(channel):
                        raise AccountIssue('无法再次确认失效，已跳过')
                    if public_channel(channel) != row['public'] or channel.title != row['title']:
                        raise AccountIssue('频道名称或公开状态已变化，请重新检查')
            # 与绑定、任务重启互斥。网络请求期间只占用本频道，不锁住全库。
            async with db._write_lock:
                occupied = (await self.store.occupied(chat_id)).get(chat_id)
                if occupied:
                    raise AccountIssue(OCCUPIED[occupied])
                if await self.store.dissolved(chat_id):
                    raise AccountIssue('该频道已解散')
                db.dissolving.add(chat_id)
            try:
                with fail_on_flood_wait():
                    async with asyncio.timeout(45):
                        result = await client(functions.channels.DeleteChannelRequest(channel))
                if not result:
                    raise AccountIssue('Telegram 尚未确认解散，请重新检查')
                self.accounts.channels.pop(chat_id, None)
                self.channel_service.forget_channel(chat_id)
                try:
                    await self.store.finish_delete(chat_id, key, channel.title, row['public'])
                except Exception as exc:
                    raise AccountIssue('Telegram 已解散，本地记录未能保存，请重新检查') from exc
            finally:
                db.dissolving.discard(chat_id)
