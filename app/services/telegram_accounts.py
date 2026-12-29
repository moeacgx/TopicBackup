"""每个用户账号使用自己的 Telethon 会话，所有账号共用原有频道 Bot。"""

import asyncio
import json
import os
import sqlite3
from functools import partial
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from telethon import errors, functions, password

from app.automation_store import PRIMARY, AutomationStore
from app.services.bounded_client import fail_on_flood_wait
from app.services.telegram_manager import TelegramManager


class AccountIssue(RuntimeError):
    """可以直接在面板显示的账号或转让错误。"""

    def __init__(self, message: str, code: str = "account"):
        super().__init__(message)
        self.code = code


class TelegramAccounts:
    def __init__(self, db, primary: TelegramManager):
        self.store = AutomationStore(db)
        self.primary = primary
        self._managers = {PRIMARY: primary}
        self._session_names = {}
        self._identities = {}
        self._errors = {}
        self._key_file = Path(primary.settings.sessions_dir) / "channel-factors.key"
        self.channels = {}
        primary.on_login = partial(self._identify, PRIMARY)

    async def load(self):
        for row in await self.store.accounts():
            self.register(row)
        self.channels = {row['chat_id']: row for row in await self.store.managed_channels()}

    def register(self, row):
        self._session_names[row['id']] = row['session_name']

    def manager(self, account_id):
        if account_id in self._managers:
            return self._managers[account_id]
        session_name = self._session_names.get(account_id)
        if not session_name:
            raise AccountIssue("账号不存在，请刷新列表")
        # 按需打开独立会话，某个账号的会话损坏时其他账号和面板仍能正常启动。
        try:
            manager = TelegramManager(
                self.primary.settings, session_name=session_name, shared_bot=self.primary.bot_client
            )
        except (OSError, sqlite3.Error) as exc:
            raise AccountIssue("无法打开该账号的会话文件，请检查会话目录") from exc
        manager.on_login = partial(self._identify, account_id)
        self._managers[account_id] = manager
        return manager

    def publisher(self, chat_id):
        channel = self.channels.get(chat_id)
        if channel and channel['step'] != 'done':
            raise AccountIssue("频道交接尚未完成")
        return self.manager(channel['publisher_id']) if channel else self.primary

    async def publishing_client(self, chat_id):
        manager = self.publisher(chat_id)
        account_id = self.channels[chat_id]['publisher_id']
        identity = self._identities.get(account_id)
        if not identity or identity[0] is not manager.user_client or not manager.user_client.is_connected():
            client, _ = await self.require_user(account_id)
            return client
        return manager.user_client

    async def resolve_target(self, ref):
        key = self.primary.normalize_chat_ref(ref)
        return await self.publisher(key).resolve_chat(key, prefer_user=True)

    async def _identify(self, account_id, client, user_id):
        await self.store.identify(account_id, user_id)
        # 退出或重建会话后，旧客户端的登录状态不能用于新客户端。
        self._identities[account_id] = (client, user_id)
        self._errors.pop(account_id, None)

    async def require_user(self, account_id):
        manager = self.manager(account_id)
        client = manager.user_client
        async with asyncio.timeout(30):
            await manager.ensure_user_connected()
            me = await client.get_me()
        if not me or me.bot or client is not manager.user_client:
            self._identities.pop(account_id, None)
            account = await self.store.account(account_id)
            raise AccountIssue(f"{account['name']} 未登录，请在账号管理中登录")
        if self._identities.get(account_id) != (client, me.id):
            try:
                await self._identify(account_id, client, me.id)
            except ValueError as exc:
                self._identities.pop(account_id, None)
                raise AccountIssue(str(exc)) from exc
        self._errors.pop(account_id, None)
        return client, me

    async def check(self, account_id):
        try:
            await self.require_user(account_id)
        except AccountIssue as exc:
            self._errors[account_id] = str(exc)
        except Exception as exc:
            self._errors[account_id] = f"无法连接 Telegram（{type(exc).__name__}）"
        return self._errors.get(account_id)

    async def connect_saved(self):
        accounts = await self.store.accounts()
        # 分批连接已保存的会话，避免离线账号逐个超时拖慢其他账号上线。
        saved = [row['id'] for row in accounts if row['id'] == PRIMARY or row['user_id']]
        for offset in range(0, len(saved), 4):
            await asyncio.gather(*(self.check(key) for key in saved[offset:offset + 4]))

    async def cleanup(self):
        for account_id, manager in list(self._managers.items()):
            if account_id != PRIMARY:
                await manager.cleanup()

    async def stop(self):
        await asyncio.gather(*(
            manager.stop() for key, manager in self._managers.items() if key != PRIMARY
        ), return_exceptions=True)

    async def describe(self):
        rows = await self.store.accounts()
        for row in rows:
            # 新账号写入后，列表请求可能先于添加接口读到它。
            self.register(row)
            row.pop('session_name')
            account_id = row['id']
            manager = self._managers.get(account_id)
            client = manager.user_client if manager else None
            row['online'] = bool(
                client and row['user_id'] and self._identities.get(account_id) == (client, row['user_id'])
                and client.is_connected() and not client.key_rejected and account_id not in self._errors
            )
            row['error'] = self._errors.get(account_id, '')
        return rows

    def _fernet(self, *, create=False):
        # 密钥与会话放在一起，数据库只保存绑定 Telegram 用户身份的密文。
        try:
            if create and not self._key_file.exists():
                fd = os.open(self._key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(Fernet.generate_key())
            return Fernet(self._key_file.read_bytes())
        except (OSError, ValueError) as exc:
            raise AccountIssue("无法读取二级密码密钥，请检查会话目录中的 channel-factors.key", "factor") from exc

    async def configure_factor(self, account_id, mode, secret):
        manager = self.manager(account_id)
        async with manager.user_session(connect=mode != 'clear') as client:
            if mode == 'clear':
                row = await self.store.account(account_id)
                await self.store.set_factor(account_id, row['user_id'], None, 'empty')
                return
            if not secret:
                raise AccountIssue("请填写 Telegram 二级密码", "factor")
            _, me = await self.require_user(account_id)
            payload = json.dumps([me.id, secret], ensure_ascii=False).encode()
            cipher = self._fernet(create=True).encrypt(payload)
            with fail_on_flood_wait():
                info = await client(functions.account.GetPasswordRequest())
                if mode == 'enable':
                    if info.has_password:
                        raise AccountIssue("已开启两步验证，请选择保存已有密码", "factor")
                    if not await client.edit_2fa(new_password=secret):
                        raise AccountIssue("Telegram 未确认开启两步验证", "factor")
                else:
                    if not info.has_password:
                        await self.store.set_factor(account_id, me.id, None, 'off')
                        raise AccountIssue("该账号尚未开启两步验证，请选择首次设置", "factor")
                    proof = await asyncio.to_thread(password.compute_check, info, secret)
                    await client(functions.account.GetPasswordSettingsRequest(proof))
            await self.store.set_factor(account_id, me.id, cipher, 'saved')

    async def transfer(self, creator_id, channel, recipient):
        # 每次转让都向 Telegram 获取新的验证参数，绝不重用登录验证码或旧验证结果。
        manager = self.manager(creator_id)
        async with manager.user_session() as client:
            row = await self.store.account(creator_id)
            if not row['factor_cipher'] or row['factor_state'] != 'saved':
                raise AccountIssue("请先为创建号配置有效的二级密码", "factor")
            try:
                user_id, secret = json.loads(self._fernet().decrypt(row['factor_cipher']))
            except (InvalidToken, ValueError) as exc:
                raise AccountIssue("二级密码无法解密，请重新配置", "factor") from exc
            if user_id != (await client.get_me()).id or user_id != row['user_id']:
                raise AccountIssue("创建号身份已变化，请重新配置二级密码", "factor")
            info = await client(functions.account.GetPasswordRequest())
            if not info.has_password:
                await self.store.set_factor(creator_id, user_id, None, 'off')
                raise AccountIssue("创建号未开启 Telegram 两步验证", "factor")
            proof = await asyncio.to_thread(password.compute_check, info, secret)
            try:
                await client(functions.channels.EditCreatorRequest(channel, recipient, proof))
            except (errors.PasswordHashInvalidError, errors.SrpPasswordChangedError) as exc:
                await self.store.set_factor(creator_id, user_id, None, 'wrong')
                raise AccountIssue("创建号二级密码验证失败，请更新后继续", "factor") from exc
