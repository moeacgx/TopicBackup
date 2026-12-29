"""私密频道的创建、交接和断点续办。每一步都先核对 Telegram 侧的实际状态。"""

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

from telethon import errors, functions, types, utils

from app.services.bounded_client import fail_on_flood_wait
from app.services.channel_owners import owned_broadcast, public_channel
from app.services.telegram_accounts import AccountIssue

logger = logging.getLogger(__name__)
LOCAL_TIME = timezone(timedelta(hours=8))


def broadcast_rights():
    # 广播频道可授予的全部管理员权限，置顶由编辑消息权限控制。
    rights = types.ChatAdminRights(
        change_info=True, post_messages=True, edit_messages=True, delete_messages=True,
        ban_users=True, invite_users=True, add_admins=True, manage_call=True,
        post_stories=True, edit_stories=True, delete_stories=True,
    )
    if hasattr(rights, 'manage_direct_messages'):
        rights.manage_direct_messages = True
    return rights


def is_admin(member):
    if not isinstance(member, types.ChannelParticipantAdmin):
        return False
    return all(getattr(member.admin_rights, key, False)
               for key, required in vars(broadcast_rights()).items() if required is True)


async def participants(client, channel, *, admins=False):
    result = await client(functions.channels.GetParticipantsRequest(
        channel=channel, filter=types.ChannelParticipantsAdmins() if admins else types.ChannelParticipantsRecent(),
        offset=0, limit=100, hash=0,
    ))
    users = {user.id: user for user in result.users}
    return {item.user_id: (item, users[item.user_id]) for item in result.participants
            if getattr(item, 'user_id', None) in users}


async def join_private(creator, channel, guest):
    # 单次邀请只交给指定会话，避免依赖对方是否设置公开用户名或共享访问凭据。
    invite = await creator(functions.messages.ExportChatInviteRequest(
        peer=channel, expire_date=int(time.time()) + 300, usage_limit=1,
    ))
    token = invite.link.rsplit('/', 1)[-1].lstrip('+')
    try:
        await guest(functions.messages.ImportChatInviteRequest(hash=token))
    except errors.UserAlreadyParticipantError:
        pass


class ChannelAutomation:
    def __init__(self, accounts, owners, channel_service):
        self.accounts = accounts
        self.store = accounts.store
        self.owners = owners
        self.channel_service = channel_service
        self.wake = asyncio.Event()
        self._plan_lock = asyncio.Lock()
        self.running_id = None
        self._last_day = None

    def account_lock(self, account_id):
        return self.owners.locks[account_id]

    async def refresh_owner(self, account_id):
        await self.owners.refresh(account_id)

    @staticmethod
    def today():
        return datetime.now(LOCAL_TIME).date().isoformat()

    async def overview(self):
        day = self.today()
        return {
            'day': day, 'schedule': await self.store.schedule(), 'accounts': await self.accounts.describe(),
            'jobs': await self.store.jobs(day), 'running_id': self.running_id,
        }

    async def enqueue_today(self):
        async with self._plan_lock:
            plan = await self.store.schedule()
            if not plan['enabled']:
                raise AccountIssue("请先启用每日创建")
            if not any(row['role'] == 'create' and row['enabled'] for row in await self.store.accounts()):
                raise AccountIssue("请先启用创建号")
            await self.store.schedule_day(self.today(), plan['publisher_id'])
        self.wake.set()

    async def resume(self, job_id):
        async with self._plan_lock:
            job = await self.store.job(job_id)
            if job['step'] in ('done', 'skipped') or self.running_id == job_id:
                return
            if job['step'] == 'queued':
                if job['day'] != self.today():
                    raise AccountIssue("当天的创建时间已过，请使用今日安排")
                if not (await self.store.schedule())['enabled'] or not (await self.store.account(job['creator_id']))['enabled']:
                    raise AccountIssue("请先启用每日创建和对应的创建号")
            if job['problem'] == 'wait' and job['retry_at'] > time.time():
                raise AccountIssue("Telegram 等待时间尚未结束，到期后会自动继续")
            await self.store.save_job(job, job['step'])
        self.wake.set()

    async def run(self):
        while True:
            self.wake.clear()
            try:
                await self.tick()
            except Exception:
                logger.exception("读取频道交接任务失败")
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=30)
            except TimeoutError:
                pass

    async def tick(self):
        day = self.today()
        async with self._plan_lock:
            if self._last_day != day:
                await self.store.skip_expired(day)
                self._last_day = day
            schedule = await self.store.schedule()
            if schedule['enabled'] and datetime.now(LOCAL_TIME).strftime('%H:%M') >= schedule['daily_time']:
                await self.store.schedule_day(day, schedule['publisher_id'])
        for row in await self.store.runnable_jobs(int(time.time())):
            async with self._plan_lock:
                job = await self.store.job(row['id'])
                if job['step'] == 'queued':
                    if job['day'] != self.today():
                        continue
                    if not (await self.store.schedule())['enabled']:
                        continue
                    if not (await self.store.account(job['creator_id']))['enabled']:
                        continue
                self.running_id = job['id']
            try:
                await self._run_job(job)
            finally:
                self.running_id = None

    async def _run_job(self, job):
        try:
            async with asyncio.timeout(240):
                with fail_on_flood_wait():
                    await self._advance(job)
        except AccountIssue as exc:
            retry_at = int(time.time()) + 600 if exc.code == 'capacity' else None
            await self.store.save_job(job, job['step'], problem=exc.code, detail=str(exc), retry_at=retry_at)
        except (errors.PasswordTooFreshError, errors.SessionTooFreshError, errors.FloodWaitError) as exc:
            delay = max(1, int(exc.seconds))
            reason = "Telegram 限流"
            if isinstance(exc, errors.PasswordTooFreshError):
                reason = "创建号的二级密码刚刚设置或修改"
            elif isinstance(exc, errors.SessionTooFreshError):
                reason = "创建号的登录会话过新"
            await self.store.save_job(
                job, job['step'], problem='wait', retry_at=int(time.time()) + delay + 1,
                detail=f"{reason}，Telegram 要求等待 {delay} 秒。",
            )
        except Exception as exc:
            # 不记录含邀请链接、验证参数或其他凭据的请求对象。
            logger.warning("交接暂停：任务=%s 步骤=%s 原因=%s", job['id'], job['step'], type(exc).__name__)
            detail = f"Telegram 操作失败（{type(exc).__name__}），请检查账号和频道权限后继续"
            if job['step'] == 'creating':
                detail = "创建结果待核对，继续时会按原名称查找频道，防止重复创建"
            await self.store.save_job(job, job['step'], problem='error', detail=detail)
        else:
            # 交接已提交，刷新统计失败也不能回退任务进度。
            try:
                await self.owners.refresh(job['receiver_id'])
            except AccountIssue:
                logger.info("接收号名额待刷新：%s", job['receiver_id'])

    async def _create(self, job, creator):
        if job['step'] == 'creating':
            # 创建请求没有幂等标识。返回结果不明时只认该任务唯一标题及频道主身份。
            async for dialog in creator.iter_dialogs():
                channel = dialog.entity
                if owned_broadcast(channel) and channel.title == job['title'] and not public_channel(channel):
                    return channel
            raise AccountIssue("未找到上次请求的频道，请核对创建号中的频道和任务标题后重查", 'uncertain')
        if job['day'] != self.today() or not (await self.store.schedule())['enabled']:
            raise AccountIssue("每日任务已暂停或日期已变化")
        if not (await self.store.account(job['creator_id']))['enabled']:
            raise AccountIssue("创建号已暂停，请启用后继续")
        await self.store.save_job(job, 'creating')
        try:
            result = await creator(functions.channels.CreateChannelRequest(
                title=job['title'], about='', broadcast=True,
            ))
        except (errors.BadRequestError, errors.ForbiddenError, errors.FloodWaitError):
            # 明确被拒绝的请求可以重试，其余异常保留 creating 供恢复。
            job['step'] = 'queued'
            raise
        return next(channel for channel in result.chats if owned_broadcast(channel))

    async def _members(self, job, creator, channel, publisher, recipient, bot):
        members = await participants(creator, channel)
        if job['step'] == 'invite':
            for guest, user in (publisher, recipient):
                if user.id not in members:
                    await join_private(creator, channel, guest)
            await self.store.save_job(job, 'authorize')
            members = await participants(creator, channel)
        for _, user in (publisher, recipient):
            if user.id not in members:
                await self.store.save_job(job, 'invite')
                raise AccountIssue("邀请尚未生效，请检查发布号与接收号的加入状态后继续")
        bot_user = await creator.get_entity('@' + bot.username)
        if bot_user.id != bot.id or not bot_user.bot:
            raise AccountIssue("频道 Bot 身份核对失败")
        # 广播频道通过直接提权邀请 Bot。访问凭据必须来自创建号本人的会话。
        for user in (members[publisher[1].id][1], members[recipient[1].id][1], bot_user):
            if user.id in members and is_admin(members[user.id][0]):
                continue
            await creator(functions.channels.EditAdminRequest(channel, user, broadcast_rights(), ''))
        await self.store.save_job(job, 'transfer')

    async def _prepare_channel(self, job, publisher, recipient, bot):
        creator, me = await self.accounts.require_user(job['creator_id'])
        if len({me.id, publisher[1].id, recipient[1].id}) != 3:
            raise AccountIssue("创建号、发布号和接收号需要使用不同的 Telegram 账号")
        if job['step'] in ('queued', 'creating'):
            channel = await self._create(job, creator)
            job['chat_id'] = utils.get_peer_id(channel)
            await self.store.save_job(job, 'invite')
            self.accounts.channels[job['chat_id']] = job
        channel = await self.channel_service.user_channel(creator, job['chat_id'])
        if not owned_broadcast(channel):
            raise AccountIssue("创建号已不是该频道的频道主，请核对归属")
        if public_channel(channel):
            raise AccountIssue("待交接频道已被公开，请恢复私密状态后继续")
        await self._members(job, creator, channel, publisher, recipient, bot)

    async def _receive_channel(self, job, recipient, publisher_id, bot_id):
        owner, receiver = recipient
        channel_id = job['chat_id']
        try:
            owner_channel = await self.channel_service.user_channel(owner, channel_id)
        except (ValueError, errors.UserNotParticipantError, errors.ChannelPrivateError) as exc:
            # 等待二级密码期间接收号可能已离开。仅在创建号仍持有频道时重新邀请。
            if job['step'] == 'transfer':
                creator, _ = await self.accounts.require_user(job['creator_id'])
                channel = await self.channel_service.user_channel(creator, channel_id)
                if owned_broadcast(channel):
                    await self.store.save_job(job, 'invite')
                    raise AccountIssue("接收号无法访问私密频道，继续时将重新邀请并授权") from exc
            raise AccountIssue("接收号无法核实归属，请检查接收号和频道权限后继续") from exc
        if job['step'] != 'transfer':
            return owner_channel

        # 响应丢失后先查接收号，已成为频道主时无需重新登录创建号或再次提交转让。
        if not owned_broadcast(owner_channel):
            creator, _ = await self.accounts.require_user(job['creator_id'])
            channel = await self.channel_service.user_channel(creator, channel_id)
            if not owned_broadcast(channel):
                raise AccountIssue("频道归属尚未确认，创建号将留在频道内")
            if public_channel(channel):
                raise AccountIssue("待交接频道已被公开，请恢复私密状态后继续")
            members = await participants(creator, channel, admins=True)
            if not all(uid in members and is_admin(members[uid][0]) for uid in (receiver.id, publisher_id, bot_id)):
                await self.store.save_job(job, 'invite')
                raise AccountIssue("三方管理员权限尚未齐全，继续时将重新核对并授权")
            await self.accounts.transfer(job['creator_id'], channel, members[receiver.id][1])
            owner_channel = await owner.get_entity(channel_id)
        await self.store.save_job(job, 'verify')
        return owner_channel

    async def _advance(self, job):
        publisher = await self.accounts.require_user(job['publisher_id'])
        primary = self.accounts.primary
        if not await primary.is_bot_authorized():
            raise AccountIssue("请先连接频道 Bot")
        bot = await primary.bot_client.get_me()
        if not bot or not bot.username:
            raise AccountIssue("无法确认频道 Bot 身份")
        if job['step'] == 'queued':
            job['receiver_id'] = await self.owners.choose()
        recipient = await self.accounts.require_user(job['receiver_id'])
        if job['step'] in ('queued', 'creating', 'invite', 'authorize'):
            await self._prepare_channel(job, publisher, recipient, bot)

        channel_id = job['chat_id']
        owner = recipient[0]
        owner_channel = await self._receive_channel(job, recipient, publisher[1].id, bot.id)
        if not owned_broadcast(owner_channel):
            raise AccountIssue("接收号尚未确认频道主身份，创建号暂不退出")
        if public_channel(owner_channel):
            raise AccountIssue("接收的频道已是公开状态，请恢复私密状态后继续")
        members = await participants(owner, owner_channel, admins=True)
        for uid, label in ((publisher[1].id, '发布号'), (bot.id, 'Bot')):
            if uid not in members or not is_admin(members[uid][0]):
                raise AccountIssue(f"{label} 的管理权限不足，请补齐后继续")
        # 用发布号本人的会话取得私密频道，保证重启后也能以频道 ID 发帖。
        target = await self.channel_service.user_channel(publisher[0], channel_id)
        if target.left or not target.admin_rights or not target.admin_rights.post_messages:
            raise AccountIssue("发布号尚未确认发帖权限，请检查管理员状态后继续")
        bot_channel = await primary.bot_client.get_entity(channel_id)
        rights = getattr(bot_channel, 'admin_rights', None)
        if not rights or bot_channel.left or not rights.post_messages or not rights.change_info:
            raise AccountIssue("Bot 尚未确认频道权限，请检查管理员状态后继续")
        if job['step'] in ('verify', 'leave'):
            await self.store.save_job(job, 'leave')
            # 用新频道主看到的成员身份核实退出。创建号自己访问失败不足以证明已经离开。
            creator_user_id = (await self.store.account(job['creator_id']))['user_id']
            if creator_user_id in members or await self._still_member(owner, owner_channel, creator_user_id):
                creator, _ = await self.accounts.require_user(job['creator_id'])
                channel = await self.channel_service.user_channel(creator, channel_id)
                await creator(functions.channels.LeaveChannelRequest(channel))
                if await self._still_member(owner, owner_channel, creator_user_id):
                    raise AccountIssue("创建号退出结果待确认，继续时将重新核对")
            await self.store.save_job(job, 'pool')
        async with self.channel_service.standby_locks[channel_id]:
            await self.store.complete(job)
            job['step'] = 'done'
            self.accounts.channels[channel_id] = job
            self.channel_service.mark_handover_ready(channel_id)

    @staticmethod
    async def _still_member(owner, channel, user_id):
        try:
            result = await owner(functions.channels.GetParticipantRequest(channel, types.PeerUser(user_id)))
        except errors.UserNotParticipantError:
            return False
        except ValueError:
            # 接收号重新登录后可能没有原创建号的访问凭据，此时用完整成员列表核实。
            async for user in owner.iter_participants(channel):
                if user.id == user_id:
                    return True
            return False
        member = result.participant
        return not isinstance(member, types.ChannelParticipantLeft) and not getattr(member, 'left', False)
