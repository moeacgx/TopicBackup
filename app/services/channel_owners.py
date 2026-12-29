"""用频道主本人的会话核对归属及公开频道数量。"""

import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager

from telethon import functions, types, utils

from app.services.bounded_client import fail_on_flood_wait
from app.services.telegram_accounts import AccountIssue
from app.services.telegram_links import extract_public_username


def public_channel(entity):
    return bool(extract_public_username(entity))


def owned_broadcast(entity):
    return isinstance(entity, types.Channel) and entity.broadcast and entity.creator and not entity.left


def terms_restricted(entity):
    return any(
        item.platform == 'all' and item.reason == 'terms'
        for item in getattr(entity, 'restriction_reason', None) or []
    )


class ChannelOwners:
    def __init__(self, accounts):
        self.accounts = accounts
        self.store = accounts.store
        self.locks = defaultdict(asyncio.Lock)

    @staticmethod
    async def owned_public(client):
        channels = await client(functions.channels.GetAdminedPublicChannelsRequest())
        if getattr(channels, 'count', 0) > len(channels.chats):
            raise AccountIssue('Telegram 返回的公开频道列表不完整')
        return {utils.get_peer_id(chat): chat for chat in channels.chats if owned_broadcast(chat) and public_channel(chat)}

    async def public_ids(self, account_id, client):
        ids = set(await self.owned_public(client))
        await self.store.counts(account_id, len(ids))
        return ids

    async def inventory(self, account_id):
        # iter_dialogs 默认包括已归档对话，按频道 ID 去重，只统计当前账号确实拥有的频道。
        client, _ = await self.accounts.require_user(account_id)
        channels = {}
        async for dialog in client.iter_dialogs():
            if owned_broadcast(dialog.entity):
                channels[dialog.id] = dialog.entity
        channels.update(await self.owned_public(client))
        published = sum(public_channel(item) for item in channels.values())
        await self.store.counts(account_id, published, len(channels) - published)
        return channels

    async def refresh(self, account_id):
        try:
            async with self.locks[account_id], asyncio.timeout(90):
                with fail_on_flood_wait():
                    return await self.inventory(account_id)
        except AccountIssue:
            raise
        except Exception as exc:
            raise AccountIssue(f"无法核对接收号名额（{type(exc).__name__}）") from exc

    async def choose(self):
        unavailable = []
        for row in await self.store.accounts():
            if row['role'] != 'receive' or not row['enabled']:
                continue
            if not row['user_id']:
                unavailable.append(f"{row['name']} 未登录")
                continue
            key = row['id']
            try:
                async with self.locks[key], asyncio.timeout(35):
                    account = await self.store.account(key)
                    if not account['enabled']:
                        continue
                    client, _ = await self.accounts.require_user(key)
                    ids = await self.public_ids(key, client)
                    if len(ids) < account['public_limit']:
                        return key
            except AccountIssue as exc:
                unavailable.append(str(exc))
            except Exception as exc:
                unavailable.append(f"{row['name']}（{type(exc).__name__}）")
        message = "没有可用接收号，请启用账号或腾出公开名额"
        if unavailable:
            message += "。无法核对：" + "、".join(unavailable)
        raise AccountIssue(message, 'capacity')

    @asynccontextmanager
    async def username_target(self, channel_id, account_id):
        # 同一接收号的自动换绑、手动公开和解散共用这把锁，避免同时占用最后一个名额。
        async with self.locks[account_id]:
            client, _ = await self.accounts.require_user(account_id)
            channel = await client.get_entity(channel_id)
            if not owned_broadcast(channel):
                raise AccountIssue("接收号已不是频道主，请检查频道所有权")
            ids = await self.public_ids(account_id, client)
            account = await self.store.account(account_id)
            if channel_id not in ids and not public_channel(channel) and len(ids) >= account['public_limit']:
                raise AccountIssue(f"{account['name']} 的公开频道名额已满，频道保持私密", 'capacity')
            yield client, channel, ids
