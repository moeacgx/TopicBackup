import asyncio
import base64
import inspect
import io
import logging
import sqlite3
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import qrcode
from telethon import errors as tg_errors

from app.config import Settings
from app.services.bot_api_client import BotApiClient
from app.services.bounded_client import BoundedClient as TelegramClient
from app.services.notification_messages import BotNotification
from app.services.notification_settings_service import (
    NotificationSettingsService,
    NotificationTarget,
)

logger = logging.getLogger(__name__)

USER_KEY_UNKNOWN = "Telegram 未识别用户会话密钥，请重新开始扫码或手机号登录。"


def user_session_error(exc: Exception) -> str:
    # 服务端暂时无法识别密钥也会报错，保留会话供重试。
    if isinstance(exc, tg_errors.AuthKeyNotFound):
        return USER_KEY_UNKNOWN
    return str(exc)


@dataclass
class PendingQRLogin:
    session_id: str
    created_at: datetime
    qr_login: Any
    need_password: bool = False
    status: str = "pending"
    error: str | None = None
    relogin_required: bool = False
    wait_task: asyncio.Task[Any] | None = None
    login_owner: str = "panel"
    login_flow_id: str = ""


class TelegramManager:
    start_timeout = 35

    def __init__(
        self,
        settings: Settings,
        *,
        notification_settings: NotificationSettingsService | None = None,
        session_name: str = "user",
        shared_bot: TelegramClient | None = None,
    ):
        self.settings = settings
        self._notification_settings = notification_settings
        self._session_dir = Path(settings.sessions_dir)
        self._session_dir.mkdir(parents=True, exist_ok=True)
        self._user_session_name = str(self._session_dir / session_name)
        self._owns_bot = shared_bot is None
        self.on_login: Callable[[TelegramClient, int], Awaitable[None]] | None = None
        self._bot_session_name = str(self._session_dir / "bot")

        self.user_client = TelegramClient(
            self._user_session_name,
            settings.api_id,
            settings.api_hash,
        )
        self.bot_client = shared_bot or TelegramClient(
            self._bot_session_name,
            settings.api_id,
            settings.api_hash,
        )
        self._bot_api = BotApiClient(settings.bot_token)

        self._pending_phone_hash: dict[str, str] = {}
        self._pending_qr: dict[str, PendingQRLogin] = {}
        self._user_session_lock = asyncio.Lock()
        self._login_owner: str | None = None
        self._login_flow_id: str | None = None
        self._login_owner_expires_at = 0.0
        self._login_owner_lock = asyncio.Lock()
        self._login_start_lock = asyncio.Lock()
        self._login_source: TelegramClient | None = None
        self._login_candidate: TelegramClient | None = None
        self._login_directory: tempfile.TemporaryDirectory | None = None
        self._pending_two_factor_phone: str | None = None
        self._user_client_hooks: list[Callable[[TelegramClient], Any]] = []
        self._started = False
        self._bot_start_lock = asyncio.Lock()
        self._bot_started = False

    async def start(self) -> None:
        if self._started:
            return

        # 应用退出时由 lifespan 统一取消后台任务，再关闭两个客户端。
        for role, connect in (("user", self.ensure_user_connected), ("bot", self.ensure_bot_connected)):
            try:
                await connect()
            except Exception as exc:
                logger.error("Telegram %s 启动降级运行: %s", role, type(exc).__name__)
        self._started = True

    async def stop(self) -> None:
        await self._clear_pending_qr()
        await self._discard_login_candidate()
        await self.user_client.disconnect()
        if self._owns_bot:
            await self.bot_client.disconnect()
        self._started = False
        self._bot_started = False

    def add_user_client_hook(self, hook: Callable[[TelegramClient], Any]) -> None:
        if hook not in self._user_client_hooks:
            self._user_client_hooks.append(hook)

    def remove_user_client_hook(self, hook: Callable[[TelegramClient], Any]) -> None:
        if hook in self._user_client_hooks:
            self._user_client_hooks.remove(hook)

    async def _notify_user_client_hooks(self, client: TelegramClient) -> None:
        for hook in list(self._user_client_hooks):
            try:
                result = hook(client)
                if inspect.isawaitable(result):
                    await result
            except Exception as exc:
                logger.exception("用户客户端重建回调失败: %s", exc)

    async def ensure_user_connected(self) -> None:
        await self.user_client.connect()

    async def ensure_bot_connected(self) -> None:
        async with self._bot_start_lock:
            if self._bot_started or not self.settings.bot_token:
                await self.bot_client.connect()
                return
            try:
                async with asyncio.timeout(self.start_timeout):
                    await self.bot_client.start(bot_token=self.settings.bot_token)
                self._bot_started = True
            except (Exception, asyncio.CancelledError) as exc:
                if self.bot_client.is_connected():
                    await self.bot_client.disconnect()
                if isinstance(exc, asyncio.CancelledError) and not asyncio.current_task().cancelling():
                    raise ConnectionError("Telegram 取消 Bot 启动") from exc
                raise

    async def is_user_authorized(self) -> bool:
        client = self.user_client
        try:
            await client.connect()
            return await client.is_user_authorized()
        except tg_errors.AuthKeyNotFound:
            # 恢复队列每两秒检查一次，等待重新授权期间跳过领取任务。
            client.key_rejected = True
            return False

    @asynccontextmanager
    async def user_session(self, *, connect: bool = True) -> AsyncIterator[TelegramClient]:
        """同一组用户操作期间避免退出登录或替换客户端。"""
        async with self._user_session_lock:
            if connect:
                await self.ensure_user_connected()
            yield self.user_client

    async def is_bot_authorized(self) -> bool:
        await self.ensure_bot_connected()
        return await self.bot_client.is_user_authorized()

    @staticmethod
    def _is_broken_session_storage(exc: Exception) -> bool:
        if isinstance(exc, sqlite3.OperationalError):
            text = str(exc).lower()
            return (
                "no such table: sessions" in text
                or "file is not a database" in text
                or "database disk image is malformed" in text
            )
        text = str(exc).lower()
        return "no such table: sessions" in text

    async def _drop_pending_qr(self, session_id: str) -> None:
        pending = self._pending_qr.pop(session_id, None)
        if not pending:
            return
        task = pending.wait_task
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _clear_pending_qr(self) -> None:
        tasks: list[asyncio.Task[Any]] = []
        for pending in self._pending_qr.values():
            task = pending.wait_task
            if task and not task.done():
                task.cancel()
                tasks.append(task)
        self._pending_qr.clear()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _watch_qr_login(self, session_id: str, client: TelegramClient) -> None:
        pending = self._pending_qr.get(session_id)
        if not pending:
            return
        try:
            user = await pending.qr_login.wait()
            await self._activate_login(pending.login_flow_id, client, user)
            pending.status = "authorized"
            pending.need_password = False
            pending.error = None
        except tg_errors.SessionPasswordNeededError:
            pending.status = "need_password"
            pending.need_password = True
            pending.error = "该账号开启了二级密码，请输入二级密码后登录"
        except asyncio.TimeoutError:
            pending.status = "expired"
            pending.error = "二维码已过期，请重新生成"
        except tg_errors.AuthKeyNotFound:
            client.key_rejected = True
            pending.status = "failed"
            pending.relogin_required = True
            pending.error = USER_KEY_UNKNOWN
        except tg_errors.AuthKeyUnregisteredError:
            pending.status = "expired"
            pending.relogin_required = True
            pending.error = "当前登录会话已失效，请重新生成二维码"
        except Exception as exc:
            if self._is_broken_session_storage(exc):
                pending.status = "expired"
                pending.relogin_required = True
                pending.error = "本地会话存储异常，请重新生成二维码"
            else:
                pending.status = "failed"
                pending.error = str(exc)
            logger.error("扫码登录监听异常(session=%s): %s", session_id, exc)

    async def get_auth_status(self) -> dict[str, Any]:
        user_authorized = False
        bot_authorized = False
        user_me = None
        bot_me = None
        user_error = None
        bot_error: str | None = None

        try:
            user_authorized = await self.is_user_authorized()
            if user_authorized:
                user_me = await self.user_client.get_me()
            elif self.user_client.key_rejected:
                user_error = USER_KEY_UNKNOWN
        except Exception as exc:
            user_authorized = False
            user_error = user_session_error(exc) or "Telegram 用户连接超时，请稍后重试"
            logger.warning("获取 user 授权状态失败: %s", exc)

        try:
            bot_authorized = await self.is_bot_authorized()
            if bot_authorized:
                bot_me = await self.bot_client.get_me()
        except Exception as exc:
            bot_authorized = False
            bot_error = str(exc) or "Telegram Bot 连接超时，请稍后重试"
            logger.warning("获取 bot 授权状态失败: %s", exc)

        return {
            "user_authorized": user_authorized,
            "bot_authorized": bot_authorized,
            "user_error": user_error,
            "bot_error": bot_error,
            "user": {
                "id": user_me.id,
                "username": user_me.username,
                "first_name": user_me.first_name,
            }
            if user_me
            else None,
            "bot": {
                "id": bot_me.id,
                "username": bot_me.username,
                "first_name": bot_me.first_name,
            }
            if bot_me
            else None,
        }

    async def send_phone_code(
        self,
        phone: str,
        *,
        login_owner: str = "panel",
        flow_id: str | None = None,
    ) -> dict[str, Any]:
        async with self._begin_login(login_owner, flow_id=flow_id, phone=phone) as (login_flow_id, result):
            self._pending_phone_hash[phone] = result.phone_code_hash
        return {"ok": True, "phone": phone, "flow_id": login_flow_id}

    async def _sign_in(self, client: TelegramClient, flow_id: str, **kwargs) -> None:
        user = await client.sign_in(**kwargs)
        await self._activate_login(flow_id, client, user)

    async def _reject_login_key(self, client: TelegramClient, owner: str, flow_id: str) -> dict[str, Any]:
        client.key_rejected = True
        await self.release_login_flow(owner, flow_id)
        return {"ok": False, "relogin_required": True, "error": USER_KEY_UNKNOWN}

    async def sign_in_with_code(
        self,
        phone: str,
        code: str,
        password: str | None = None,
        *,
        login_owner: str = "panel",
        flow_id: str | None = None,
    ) -> dict[str, Any]:
        try:
            login_flow_id = await self.claim_login_flow(login_owner, flow_id=flow_id)
        except RuntimeError as exc:
            return {"ok": False, "relogin_required": True, "error": str(exc)}
        client = self._login_candidate or self.user_client
        try:
            await self._ensure_not_authorized_for_login(client)
        except tg_errors.AuthKeyNotFound:
            return await self._reject_login_key(client, login_owner, login_flow_id)
        except Exception:
            await self.release_login_flow(login_owner, login_flow_id)
            raise
        if self._login_flow_id != login_flow_id:
            return {"ok": False, "relogin_required": True, "error": "手机登录流程已更换，请重新开始"}
        phone_hash = self._pending_phone_hash.get(phone)
        try:
            if password and self._pending_two_factor_phone == phone:
                await self._sign_in(client, login_flow_id, password=password)
                await self.release_login_flow(login_owner, login_flow_id)
                return {"ok": True, "need_password": False}
            if password and not code:
                await self.release_login_flow(login_owner, login_flow_id)
                return {
                    "ok": False,
                    "relogin_required": True,
                    "error": "验证码会话已失效，请重新发送验证码",
                }
            if not code:
                return {
                    "ok": False,
                    "need_password": False,
                    "error": "请输入验证码",
                }
            try:
                await self._sign_in(client, login_flow_id, phone=phone, code=code, phone_code_hash=phone_hash)
                await self.release_login_flow(login_owner, login_flow_id)
                return {"ok": True, "need_password": False}
            except tg_errors.SessionPasswordNeededError:
                if self._login_flow_id != login_flow_id:
                    return {"ok": False, "relogin_required": True, "error": "手机登录流程已更换，请重新开始"}
                self._pending_two_factor_phone = phone
                if password:
                    try:
                        await self._sign_in(client, login_flow_id, password=password)
                        await self.release_login_flow(login_owner, login_flow_id)
                        return {"ok": True, "need_password": False}
                    except tg_errors.PasswordHashInvalidError:
                        return {
                            "ok": False,
                            "need_password": True,
                            "error": "两步验证密码错误",
                        }
                return {
                    "ok": False,
                    "need_password": True,
                    "error": "账号开启了二步验证，请输入密码",
                }
        except tg_errors.PasswordHashInvalidError:
            return {"ok": False, "need_password": True, "error": "两步验证密码错误"}
        except tg_errors.AuthKeyNotFound:
            return await self._reject_login_key(client, login_owner, login_flow_id)
        except tg_errors.AuthKeyUnregisteredError:
            await self.release_login_flow(login_owner, login_flow_id)
            return {
                "ok": False,
                "need_password": False,
                "relogin_required": True,
                "error": "当前会话已失效，请重新发送验证码或重新扫码登录",
            }
        except tg_errors.PhoneCodeInvalidError:
            return {"ok": False, "need_password": False, "error": "验证码错误"}
        except tg_errors.PhoneCodeExpiredError:
            await self.release_login_flow(login_owner, login_flow_id)
            return {"ok": False, "relogin_required": True, "error": "验证码已过期，请重新发送"}
        except Exception as exc:
            if client is not self.user_client or not self._is_broken_session_storage(exc):
                await self.release_login_flow(login_owner, login_flow_id)
                raise
            await self.reset_user_session()
            await self.release_login_flow(login_owner, login_flow_id)
            return {
                "ok": False,
                "need_password": False,
                "relogin_required": True,
                "error": "本地会话存储异常，已自动重置，请重新扫码或重新发送验证码",
            }

    async def sign_in_with_password_only(
        self,
        password: str,
        session_id: str | None = None,
        *,
        login_owner: str = "panel",
        flow_id: str | None = None,
    ) -> dict[str, Any]:
        pending = self._pending_qr.get(session_id) if session_id else None
        if not session_id:
            return {
                "ok": False,
                "need_password": True,
                "error": "请先生成二维码并扫码，再提交二级密码",
            }
        if pending is None or pending.login_owner != login_owner:
            return {
                "ok": False,
                "relogin_required": True,
                "error": "二维码会话不存在或已过期，请重新生成二维码",
            }
        if flow_id and flow_id != pending.login_flow_id:
            return {"ok": False, "relogin_required": True, "error": "扫码流程已变更，请重新扫码"}
        desired_flow = pending.login_flow_id or None
        try:
            login_flow_id = await self.claim_login_flow(
                login_owner,
                flow_id=desired_flow,
            )
        except Exception as exc:
            return {
                "ok": False,
                "relogin_required": True,
                "error": str(exc),
            }
        client = self._login_candidate or self.user_client
        try:
            await client.connect(for_login=True)
        except tg_errors.AuthKeyNotFound:
            await self._drop_pending_qr(session_id)
            return await self._reject_login_key(client, login_owner, login_flow_id)
        except Exception:
            await self.release_login_flow(login_owner, login_flow_id)
            raise
        if not password:
            return {"ok": False, "error": "二级密码不能为空"}

        if pending.created_at < datetime.utcnow() - timedelta(minutes=5):
            await self._drop_pending_qr(session_id)
            await self.release_login_flow(pending.login_owner, login_flow_id)
            return {
                "ok": False,
                "relogin_required": True,
                "error": "二维码已过期，请重新生成",
            }

        if pending.status == "pending" and pending.wait_task:
            # 监听任务在二维码生成时已启动；这里等待结果，避免用户手动检查扫码状态。
            outcome = await self._wait_pending_qr(pending, 20)
            if outcome == "timeout":
                return {
                    "ok": False,
                    "need_password": True,
                    "error": "20秒内未检测到扫码确认，请先在手机上完成扫码并确认登录后再提交二级密码",
                }

        if pending.status == "authorized":
            await self._drop_pending_qr(session_id)
            await self.release_login_flow(pending.login_owner, login_flow_id)
            return {"ok": True, "need_password": False}

        if pending.status in {"expired", "failed"}:
            error_message = pending.error or "二维码会话已失效，请重新生成二维码"
            relogin_required = pending.relogin_required or pending.status == "expired"
            await self._drop_pending_qr(session_id)
            await self.release_login_flow(pending.login_owner, login_flow_id)
            return {
                "ok": False,
                "need_password": False,
                "relogin_required": relogin_required,
                "error": error_message,
            }

        if pending.status != "need_password":
            return {
                "ok": False,
                "need_password": True,
                "error": "尚未完成扫码确认，请先在手机完成确认后再提交二级密码",
            }

        try:
            await self._sign_in(client, login_flow_id, password=password)
            await self._drop_pending_qr(session_id)
            await self.release_login_flow(pending.login_owner, login_flow_id)
            return {"ok": True, "need_password": False}
        except tg_errors.AuthKeyNotFound:
            await self._drop_pending_qr(session_id)
            return await self._reject_login_key(client, login_owner, login_flow_id)
        except tg_errors.AuthKeyUnregisteredError:
            if client is self.user_client:
                await self.reset_user_session()
            await self.release_login_flow(pending.login_owner, login_flow_id)
            return {
                "ok": False,
                "need_password": False,
                "relogin_required": True,
                "error": "登录会话已失效，请重新生成二维码并扫码，或重新发送验证码登录",
            }
        except tg_errors.PasswordHashInvalidError:
            return {"ok": False, "need_password": True, "error": "二级密码错误"}
        except Exception as exc:
            if client is not self.user_client or not self._is_broken_session_storage(exc):
                await self.release_login_flow(pending.login_owner, login_flow_id)
                raise
            await self.reset_user_session()
            await self.release_login_flow(pending.login_owner, login_flow_id)
            return {
                "ok": False,
                "need_password": False,
                "relogin_required": True,
                "error": "本地会话存储异常，已自动重置，请重新扫码登录",
            }

    def _release_login_owner_sync(
        self,
        owner: str | None = None,
        flow_id: str | None = None,
    ) -> None:
        if flow_id is not None:
            if self._login_owner != owner or self._login_flow_id != flow_id:
                return
        elif owner is not None and self._login_owner != owner:
            return
        self._login_owner = None
        self._login_flow_id = None
        self._login_owner_expires_at = 0.0

    def _clear_pending_phone_login_data(self) -> None:
        self._pending_phone_hash.clear()
        self._pending_two_factor_phone = None

    async def _ensure_not_authorized_for_login(self, client: TelegramClient) -> None:
        await client.connect(for_login=True)
        if await client.is_user_authorized():
            raise RuntimeError("当前已登录 Telegram 用户账号，请先退出登录后再切换账号")

    async def ensure_not_authorized_for_login(self) -> None:
        """Bot 输入手机号前只做检查，实际发送验证码时再建立临时会话。"""
        client = self.user_client
        try:
            await self._ensure_not_authorized_for_login(client)
        except tg_errors.AuthKeyNotFound:
            client.key_rejected = True

    async def _discard_login_candidate(self) -> None:
        source, client, directory = self._login_source, self._login_candidate, self._login_directory
        self._login_source = None
        self._login_candidate = None
        self._login_directory = None
        try:
            if client is not None:
                await client.disconnect()
        finally:
            if source is self.user_client:
                source.resume_rejected_session()
            if directory is not None:
                try:
                    directory.cleanup()
                except OSError as exc:
                    logger.warning("清理临时登录目录失败: %s", type(exc).__name__)

    async def _activate_login(self, flow_id: str, client: TelegramClient, user) -> None:
        """临时会话完成授权后才替换正式文件，扫码等待和二次验证期间仍保留旧会话。"""
        if self._login_flow_id != flow_id or client is not (self._login_candidate or self.user_client):
            raise RuntimeError("登录流程已更换，请重新开始")
        if self.on_login and getattr(user, "id", None) and not user.bot:
            try:
                await self.on_login(client, int(user.id))
            except ValueError:
                # 仅撤回这次登录，防止把另一个人的会话放进已有任务所用的账号位。
                await client.log_out()
                if client is self.user_client:
                    async with self._user_session_lock:
                        await self._recreate_user_client_locked()
                raise
        if client is self.user_client:
            return
        if not getattr(user, "id", None) or user.bot:
            raise RuntimeError("Telegram 尚未确认新账号登录，请重新登录")
        async with self._user_session_lock, self._login_owner_lock:
            if (
                self._login_flow_id != flow_id
                or client is not self._login_candidate
                or self._login_source is not self.user_client
            ):
                raise RuntimeError("登录流程已更换，请重新开始")
            # Telethon 的 SQLiteSession 关闭后会按 filename 延迟重开连接。
            # 同一文件系统内原子替换，切换期间不让出事件循环。
            session = client.session
            session.save()
            session.close()
            old = self.user_client
            old.session.close()
            target = Path(old.session.filename)
            Path(session.filename).replace(target)
            session.filename = str(target)
            old.session = None
            self.user_client = client
            self._login_candidate = None
            await self._discard_login_candidate()
            await self._notify_user_client_hooks(client)

    async def _request_login(self, client: TelegramClient, phone: str | None):
        await self._ensure_not_authorized_for_login(client)
        if phone is not None:
            return await client.send_code_request(phone)
        try:
            return await client.qr_login()
        except Exception as exc:
            if client is not self.user_client or not self._is_broken_session_storage(exc):
                raise
            await self.reset_user_session()
            return await self.user_client.qr_login()

    @asynccontextmanager
    async def _begin_login(
        self,
        owner: str,
        *,
        flow_id: str | None = None,
        phone: str | None = None,
    ) -> AsyncIterator[tuple[str, Any]]:
        # 切换方式时，浏览器取消请求并不会中断服务端正在生成的二维码。
        async with asyncio.timeout(20), self._login_start_lock:
            login_flow_id = await self.claim_login_flow(
                owner,
                flow_id=flow_id,
                new_flow=flow_id is None,
            )
            try:
                await self._clear_pending_qr()
                self._clear_pending_phone_login_data()
                client = self._login_candidate or self.user_client
                try:
                    result = await self._request_login(client, phone)
                except tg_errors.AuthKeyNotFound:
                    # 只在主动登录且旧密钥被明确拒绝时重试一次。网络超时走普通重连。
                    client.key_rejected = True
                    async with self._user_session_lock, self._login_owner_lock:
                        if self._login_flow_id != login_flow_id or client is not self.user_client:
                            raise RuntimeError("用户会话已更换，请重新登录") from None
                        await client.suspend_rejected_session()
                        self._login_source = client
                        self._login_directory = tempfile.TemporaryDirectory(dir=self._session_dir, prefix=".login-")
                        session_name = str(Path(self._login_directory.name) / "user")
                        self._login_candidate = client.new_login_client(session_name)
                    result = await self._request_login(self._login_candidate, phone)
                if self._login_flow_id != login_flow_id:
                    raise RuntimeError("登录流程已更换，请重新开始")
                yield login_flow_id, result
            except (Exception, asyncio.CancelledError):
                await self.release_login_flow(owner, login_flow_id)
                raise

    async def claim_login_flow(
        self,
        owner: str = "panel",
        *,
        flow_id: str | None = None,
        new_flow: bool = False,
    ) -> str:
        async with self._login_owner_lock:
            now = time.monotonic()
            existing_owner = self._login_owner
            existing_flow_id = self._login_flow_id
            existing_expired = bool(existing_owner and now >= self._login_owner_expires_at)
            if existing_owner and not existing_expired and existing_owner != owner:
                raise RuntimeError("已有其他登录流程正在进行，请先完成或取消后再试")
            if (
                flow_id is not None
                and (
                    existing_owner != owner
                    or existing_expired
                    or not existing_flow_id
                    or existing_flow_id != flow_id
                )
            ):
                raise RuntimeError("登录流程已失效或已更换，请重新开始")
            if existing_owner != owner or existing_expired or not existing_flow_id or (new_flow and flow_id is None):
                await self._discard_login_candidate()
                self._clear_pending_phone_login_data()
                self._login_flow_id = uuid.uuid4().hex
            timeout = max(300, int(getattr(self.settings, "bot_login_timeout_seconds", 600) or 600))
            self._login_owner = owner
            self._login_owner_expires_at = now + timeout
            return str(self._login_flow_id or "")

    async def release_login_flow(
        self,
        owner: str | None = None,
        flow_id: str | None = None,
    ) -> None:
        async with self._login_owner_lock:
            if flow_id is not None:
                if self._login_owner != owner or self._login_flow_id != flow_id:
                    return
            elif owner is not None and self._login_owner not in (None, owner):
                return
            self._clear_pending_phone_login_data()
            self._release_login_owner_sync(owner, flow_id)
            await self._discard_login_candidate()

    async def _wait_pending_qr(self, pending: PendingQRLogin, timeout_seconds: float) -> str | None:
        task = pending.wait_task
        if not task:
            return None
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=timeout_seconds)
            return None
        except asyncio.TimeoutError:
            return "timeout"
        except asyncio.CancelledError:
            current = asyncio.current_task()
            cancelling = int(getattr(current, "cancelling", lambda: 0)()) if current else 0
            if cancelling:
                raise
            # 会话被面板或其他登录流程取消，而不是外层调用者被取消。
            pending.status = "expired"
            pending.relogin_required = True
            pending.error = "扫码登录会话已被新的登录流程取消，请重新生成二维码"
            return "cancelled"

    async def _delete_session_files(self) -> None:
        session_base = Path(f"{self._user_session_name}.session")
        for suffix in ("", "-journal", "-wal", "-shm"):
            path = Path(f"{session_base}{suffix}")
            try:
                if path.exists():
                    path.unlink()
            except Exception as exc:
                logger.warning("删除会话文件失败(%s): %s", path, exc)

    async def _recreate_user_client_locked(self) -> None:
        old_client = self.user_client
        try:
            if old_client.is_connected():
                await old_client.disconnect()
        except Exception as exc:
            logger.warning("断开用户客户端失败: %s", exc)
        old_session = getattr(old_client, "session", None)
        if old_session is not None:
            try:
                old_session.close()
            except Exception:
                pass
            try:
                old_session.delete()
            except Exception as exc:
                logger.warning("删除 Telethon 会话失败: %s", exc)
        await self._delete_session_files()

        new_client = TelegramClient(
            self._user_session_name,
            self.settings.api_id,
            self.settings.api_hash,
        )
        self.user_client = new_client
        try:
            await new_client.connect()
        except Exception as exc:
            logger.error("重建用户客户端后连接失败: %s", exc)
        await self._notify_user_client_hooks(new_client)

    async def reset_user_session(self) -> None:
        async with self._user_session_lock:
            self._pending_phone_hash.clear()
            self._pending_two_factor_phone = None
            await self._clear_pending_qr()
            await self._recreate_user_client_locked()

    async def logout_user_session(self) -> None:
        """调用 Telethon log_out() 后重建用户客户端并重新注册事件监听。"""
        async with self._user_session_lock:
            client = self.user_client
            try:
                if not client.is_connected():
                    await client.connect()
                logged_out = await client.log_out()
            except Exception as exc:
                raise RuntimeError(f"退出 Telegram 登录失败：{exc}") from exc
            if not logged_out:
                raise RuntimeError("退出 Telegram 登录失败：Telegram 未确认退出")
            self._clear_pending_phone_login_data()
            await self._clear_pending_qr()
            await self._recreate_user_client_locked()
            try:
                still_authorized = await self.user_client.is_user_authorized()
            except Exception as exc:
                logger.warning("退出登录后校验授权状态失败: %s", exc)
                still_authorized = False
            if still_authorized:
                raise RuntimeError("退出登录后账号仍处于授权状态，请稍后重试")
            await self.release_login_flow()

    async def cancel_qr_login(self, session_id: str | None = None) -> None:
        """取消指定或全部待处理的扫码登录会话。"""
        if session_id:
            await self._drop_pending_qr(session_id)
        else:
            await self._clear_pending_qr()

    async def cancel_login_flow(
        self,
        owner: str = "panel",
        flow_id: str | None = None,
    ) -> bool:
        if not flow_id:
            return False
        async with self._login_owner_lock:
            if self._login_owner != owner or self._login_flow_id != flow_id:
                return False
            current_flow_id = flow_id
        sessions = [
            sid
            for sid, pending in list(self._pending_qr.items())
            if pending.login_owner == owner
            and (not pending.login_flow_id or pending.login_flow_id == current_flow_id)
        ]
        for sid in sessions:
            await self._drop_pending_qr(sid)
        async with self._login_owner_lock:
            if self._login_owner != owner or self._login_flow_id != current_flow_id:
                return False
            self._clear_pending_phone_login_data()
            self._release_login_owner_sync(owner, current_flow_id)
            await self._discard_login_candidate()
            return True

    async def create_qr_login(
        self,
        *,
        login_owner: str = "panel",
        flow_id: str | None = None,
    ) -> dict[str, Any]:
        async with self._begin_login(login_owner, flow_id=flow_id) as (login_flow_id, qr_login):
            qr_url = qr_login.url
            img = qrcode.make(qr_url)
            buffer = io.BytesIO()
            img.save(buffer, format="PNG")
            qr_image_base64 = base64.b64encode(buffer.getvalue()).decode("ascii")
            session_id = str(uuid.uuid4())
            pending = PendingQRLogin(
                session_id=session_id,
                created_at=datetime.utcnow(),
                qr_login=qr_login,
                need_password=False,
                login_owner=login_owner,
                login_flow_id=login_flow_id,
            )
            self._pending_qr[session_id] = pending
            client = self._login_candidate or self.user_client
            pending.wait_task = asyncio.create_task(self._watch_qr_login(session_id, client))

        return {
            "ok": True,
            "session_id": session_id,
            "qr_url": qr_url,
            "qr_image_base64": qr_image_base64,
            "flow_id": login_flow_id,
        }

    async def check_qr_login(self, session_id: str, timeout_seconds: int = 1) -> dict[str, Any]:
        pending = self._pending_qr.get(session_id)
        if not pending:
            return {"ok": False, "status": "expired", "error": "二维码会话不存在或已过期"}

        if pending.created_at < datetime.utcnow() - timedelta(minutes=5):
            await self._drop_pending_qr(session_id)
            await self.release_login_flow(pending.login_owner, pending.login_flow_id or None)
            return {"ok": False, "status": "expired", "error": "二维码已过期，请重新生成"}

        if pending.status == "pending" and pending.wait_task:
            await self._wait_pending_qr(pending, timeout_seconds)

        if pending.status == "authorized":
            await self._drop_pending_qr(session_id)
            await self.release_login_flow(pending.login_owner, pending.login_flow_id or None)
            return {"ok": True, "status": "authorized"}

        if pending.status == "pending":
            return {"ok": True, "status": "pending"}

        if pending.status == "need_password":
            return {
                "ok": False,
                "status": "need_password",
                "need_password": True,
                "session_id": session_id,
                "error": pending.error or "该账号开启了二级密码，请输入二级密码后登录",
            }

        if pending.status == "expired":
            error_message = pending.error or "当前登录会话已失效，请重新生成二维码"
            await self._drop_pending_qr(session_id)
            await self.release_login_flow(pending.login_owner, pending.login_flow_id or None)
            return {
                "ok": False,
                "status": "expired",
                "relogin_required": pending.relogin_required,
                "error": error_message,
            }

        await self._drop_pending_qr(session_id)
        await self.release_login_flow(pending.login_owner, pending.login_flow_id or None)
        return {
            "ok": False,
            "status": "failed",
            "relogin_required": pending.relogin_required,
            "error": pending.error or "扫码登录失败",
        }

    @staticmethod
    def normalize_chat_ref(chat_ref: str | int) -> str | int:
        if isinstance(chat_ref, int):
            return chat_ref
        text = str(chat_ref).strip()
        if not text:
            raise ValueError("chat_ref 不能为空")

        lowered = text.lower()
        if "t.me/" in lowered:
            link_path = text.split("t.me/", 1)[1].strip("/")
            if "?" in link_path:
                link_path = link_path.split("?", 1)[0]

            # 支持私密消息链接: https://t.me/c/<internal_id>/<topic_id>/<msg_id>
            # 其中 internal_id 对应超级群/频道的无 -100 前缀 ID。
            if link_path.startswith("c/"):
                parts = link_path.split("/")
                if len(parts) >= 2 and parts[1].isdigit():
                    return int(f"-100{parts[1]}")

            text = link_path
            if "/" in text:
                text = text.split("/", 1)[0]

        if text.lstrip("-").isdigit():
            return int(text)

        if not text.startswith("@"):
            text = f"@{text}"
        return text

    async def resolve_chat(self, chat_ref: str | int, prefer_user: bool = True):
        normalized = self.normalize_chat_ref(chat_ref)
        if prefer_user:
            await self.ensure_user_connected()
            return await self.user_client.get_entity(normalized)
        await self.ensure_bot_connected()
        return await self.bot_client.get_entity(normalized)

    def _notification_target(self) -> NotificationTarget:
        service = self._notification_settings
        if service is not None:
            return service.target
        return NotificationTarget.from_env(self.settings)

    @staticmethod
    def describe_notification_error(exc: Exception, thread_id: int | None) -> str:
        """只返回适合面板展示的错误，避免泄露请求地址中的 Bot 令牌。"""
        low = str(exc).lower()
        if "bot_token 未配置" in low:
            return "请先配置 Telegram Bot 令牌。"
        if "unauthorized" in low:
            return "Telegram Bot 认证失败，请检查令牌。"
        if "too many requests" in low:
            return "Telegram 限制了发送频率，请稍后再试。"
        if "timed out" in low or "timeout" in low:
            return "Telegram 请求超时，请先检查目标会话是否已收到消息。"
        if (
            "message thread not found" in low
            or "thread not found" in low
            or "thread_invalid" in low
            or "topic not found" in low
            or "topic deleted" in low
            or "topic closed" in low
            or "topic invalid" in low
            or "topic_closed" in low
            or "topic_deleted" in low
            or "topic_id_invalid" in low
            or "message_thread_id is not valid" in low
            or "message_thread_id_invalid" in low
            or "message thread id is invalid" in low
            or "invalid message_thread_id" in low
        ):
            return f"接收话题不可用，请检查话题 ID（{thread_id}）和话题状态。"
        if "chat not found" in low:
            return "找不到接收通知的群或频道，请检查 ID 和 Bot 是否已加入。"
        if any(
            marker in low
            for marker in (
                "bot was blocked",
                "bot was kicked",
                "chat write forbidden",
                "chat_write_forbidden",
                "chat_admin_required",
                "not enough rights",
                "have no rights",
                "forbidden",
            )
        ):
            return "Bot 没有在通知目标中发言或发帖的权限。"
        return "Telegram 通知发送失败，请查看服务日志。"

    async def send_rich_notification(self, target: NotificationTarget, message: BotNotification) -> None:
        if target.chat_id is None:
            raise ValueError("请填写接收通知的群或频道 ID")
        await self._bot_api.send_rich_message(
            target.chat_id,
            message.rich_html,
            fallback_html=message.fallback_html,
            message_thread_id=target.message_thread_id,
        )

    async def send_notification(self, message: str | BotNotification) -> bool:
        target = self._notification_target()
        if target.chat_id is None:
            logger.warning("未配置 Telegram 通知目标或通知已关闭，跳过发送通知")
            return False
        text = str(message or "").strip()
        if not text:
            return False
        try:
            if isinstance(message, BotNotification):
                await self.send_rich_notification(target, message)
            else:
                await self._bot_api.send_message(
                    target.chat_id, text, message_thread_id=target.message_thread_id
                )
            return True
        except Exception as exc:
            logger.error(
                "发送 Telegram 通知失败(chat_id=%s, message_thread_id=%s, 模式=%s): %s 原始错误：%s",
                target.chat_id,
                target.message_thread_id,
                "话题" if target.message_thread_id is not None else "普通会话",
                self.describe_notification_error(exc, target.message_thread_id),
                exc,
            )
            return False

    async def cleanup(self) -> None:
        now = datetime.utcnow()
        expired = [
            sid for sid, data in self._pending_qr.items() if data.created_at < now - timedelta(minutes=5)
        ]
        for sid in expired:
            pending = self._pending_qr.get(sid)
            if not pending:
                continue
            await self._drop_pending_qr(sid)
            await self.release_login_flow(pending.login_owner, pending.login_flow_id)
        if self._login_owner and time.monotonic() >= self._login_owner_expires_at:
            await self.release_login_flow(self._login_owner, self._login_flow_id)
