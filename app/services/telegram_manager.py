import asyncio
import base64
import inspect
import io
import logging
import sqlite3
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import qrcode
from telethon import TelegramClient
from telethon import errors as tg_errors

from app.config import Settings
from app.services.bot_api_client import BotApiClient
from app.services.notification_messages import BotNotification

logger = logging.getLogger(__name__)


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


class TelegramManager:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._session_dir = Path(settings.sessions_dir)
        self._session_dir.mkdir(parents=True, exist_ok=True)
        self._user_session_name = str(self._session_dir / "user")
        self._bot_session_name = str(self._session_dir / "bot")

        self.user_client = TelegramClient(
            self._user_session_name,
            settings.api_id,
            settings.api_hash,
        )
        self.bot_client = TelegramClient(
            self._bot_session_name,
            settings.api_id,
            settings.api_hash,
        )
        self._bot_api = BotApiClient(settings.bot_token)

        self._pending_phone_hash: dict[str, str] = {}
        self._pending_qr: dict[str, PendingQRLogin] = {}
        self._user_session_lock = asyncio.Lock()
        self._login_owner: str | None = None
        self._login_owner_expires_at = 0.0
        self._login_owner_lock = asyncio.Lock()
        self._pending_two_factor_phone: str | None = None
        self._user_client_hooks: list[Callable[[TelegramClient], Any]] = []
        self._started = False
        self._user_connect_error: str | None = None

    async def start(self) -> None:
        if self._started:
            return

        try:
            await self.user_client.connect()
            self._user_connect_error = None
        except tg_errors.AuthKeyDuplicatedError as exc:
            logger.warning("检测到 user 会话冲突，尝试自动重置会话: %s", exc)
            try:
                await self.reset_user_session()
                self._user_connect_error = None
            except Exception as reset_exc:
                self._user_connect_error = str(reset_exc)
                logger.error("自动重置 user 会话失败，后台将降级启动: %s", reset_exc)
        except Exception as exc:
            if self._is_broken_session_storage(exc):
                logger.warning("检测到会话存储损坏，准备自动重建 user.session: %s", exc)
                try:
                    await self.reset_user_session()
                    self._user_connect_error = None
                except Exception as reset_exc:
                    self._user_connect_error = str(reset_exc)
                    logger.error("自动重置 user 会话失败，后台将降级启动: %s", reset_exc)
            else:
                self._user_connect_error = str(exc)
                logger.error("用户客户端连接失败，后台将降级启动: %s", exc)

        if self.settings.bot_token:
            try:
                await self.bot_client.start(bot_token=self.settings.bot_token)
                logger.info("Bot 客户端已启动")
            except Exception as exc:
                logger.error("Bot 客户端启动失败: %s", exc)
        else:
            await self.bot_client.connect()
            logger.warning("未配置 BOT_TOKEN，Bot 客户端仅连接未授权")

        self._started = True

    async def stop(self) -> None:
        if not self._started:
            return
        await self.user_client.disconnect()
        await self.bot_client.disconnect()
        self._started = False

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
        if self.user_client.is_connected():
            return

        try:
            await self.user_client.connect()
            self._user_connect_error = None
        except tg_errors.AuthKeyDuplicatedError as exc:
            logger.warning("检测到 user 会话冲突，准备自动重建 user.session: %s", exc)
            await self.reset_user_session()
        except Exception as exc:
            if not self._is_broken_session_storage(exc):
                self._user_connect_error = str(exc)
                raise
            logger.warning("检测到会话存储损坏，准备自动重建 user.session: %s", exc)
            await self.reset_user_session()

    async def ensure_bot_connected(self) -> None:
        if not self.bot_client.is_connected():
            await self.bot_client.connect()

    async def is_user_authorized(self) -> bool:
        await self.ensure_user_connected()
        return await self.user_client.is_user_authorized()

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

    async def _watch_qr_login(self, session_id: str) -> None:
        pending = self._pending_qr.get(session_id)
        if not pending:
            return
        try:
            await pending.qr_login.wait()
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
        user_error = self._user_connect_error
        bot_error: str | None = None

        try:
            user_authorized = await self.is_user_authorized()
            if user_authorized:
                user_me = await self.user_client.get_me()
        except Exception as exc:
            user_authorized = False
            user_error = str(exc)
            logger.warning("获取 user 授权状态失败: %s", exc)

        try:
            bot_authorized = await self.is_bot_authorized()
            if bot_authorized:
                bot_me = await self.bot_client.get_me()
        except Exception as exc:
            bot_authorized = False
            bot_error = str(exc)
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

    async def send_phone_code(self, phone: str, *, login_owner: str = "panel") -> dict[str, Any]:
        await self.claim_login_flow(login_owner)
        try:
            await self._ensure_not_authorized_for_login()
            await self.ensure_user_connected()
            result = await self.user_client.send_code_request(phone)
        except Exception:
            await self.release_login_flow(login_owner)
            raise
        self._pending_phone_hash.clear()
        self._pending_phone_hash[phone] = result.phone_code_hash
        self._pending_two_factor_phone = None
        return {"ok": True, "phone": phone}

    async def sign_in_with_code(
        self,
        phone: str,
        code: str,
        password: str | None = None,
        *,
        login_owner: str = "panel",
    ) -> dict[str, Any]:
        await self.claim_login_flow(login_owner)
        try:
            await self.ensure_user_connected()
            await self._ensure_not_authorized_for_login()
        except Exception:
            await self.release_login_flow(login_owner)
            raise
        phone_hash = self._pending_phone_hash.get(phone)
        try:
            if password and self._pending_two_factor_phone == phone:
                await self.user_client.sign_in(password=password)
                self._pending_two_factor_phone = None
                self._pending_phone_hash.pop(phone, None)
                await self.release_login_flow(login_owner)
                return {"ok": True, "need_password": False}
            if password and not code:
                return {
                    "ok": False,
                    "need_password": True,
                    "error": "请先提交验证码，再输入二步验证密码",
                }
            if not code:
                return {
                    "ok": False,
                    "need_password": False,
                    "error": "请输入验证码",
                }
            try:
                await self.user_client.sign_in(phone=phone, code=code, phone_code_hash=phone_hash)
                self._pending_two_factor_phone = None
                self._pending_phone_hash.pop(phone, None)
                await self.release_login_flow(login_owner)
                return {"ok": True, "need_password": False}
            except tg_errors.SessionPasswordNeededError:
                self._pending_two_factor_phone = phone
                if password:
                    try:
                        await self.user_client.sign_in(password=password)
                        self._pending_two_factor_phone = None
                        self._pending_phone_hash.pop(phone, None)
                        await self.release_login_flow(login_owner)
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
        except tg_errors.AuthKeyUnregisteredError:
            await self.release_login_flow(login_owner)
            return {
                "ok": False,
                "need_password": False,
                "relogin_required": True,
                "error": "当前会话已失效，请重新发送验证码或重新扫码登录",
            }
        except tg_errors.PhoneCodeInvalidError:
            return {"ok": False, "need_password": False, "error": "验证码错误"}
        except tg_errors.PhoneCodeExpiredError:
            await self.release_login_flow(login_owner)
            return {"ok": False, "need_password": False, "error": "验证码已过期，请重新发送"}
        except Exception as exc:
            if not self._is_broken_session_storage(exc):
                await self.release_login_flow(login_owner)
                raise
            await self.reset_user_session()
            await self.release_login_flow(login_owner)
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
    ) -> dict[str, Any]:
        await self.claim_login_flow(login_owner)
        try:
            await self.ensure_user_connected()
        except Exception:
            await self.release_login_flow(login_owner)
            raise
        if not password:
            return {"ok": False, "error": "二级密码不能为空"}

        if not session_id:
            return {
                "ok": False,
                "need_password": True,
                "error": "请先生成二维码并扫码，再提交二级密码",
            }

        pending = self._pending_qr.get(session_id)
        if not pending:
            await self.release_login_flow(login_owner)
            return {
                "ok": False,
                "relogin_required": True,
                "error": "二维码会话不存在或已过期，请重新生成二维码",
            }

        if pending.created_at < datetime.utcnow() - timedelta(minutes=5):
            await self._drop_pending_qr(session_id)
            await self.release_login_flow(pending.login_owner)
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
            await self.release_login_flow(pending.login_owner)
            return {"ok": True, "need_password": False}

        if pending.status in {"expired", "failed"}:
            error_message = pending.error or "二维码会话已失效，请重新生成二维码"
            relogin_required = pending.relogin_required or pending.status == "expired"
            await self._drop_pending_qr(session_id)
            await self.release_login_flow(pending.login_owner)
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
            await self.user_client.sign_in(password=password)
            await self._drop_pending_qr(session_id)
            await self.release_login_flow(pending.login_owner)
            return {"ok": True, "need_password": False}
        except tg_errors.AuthKeyUnregisteredError:
            # 会话密钥已失效（常见于容器重建/会话文件损坏/登录流程超时），自动清理旧会话。
            await self.reset_user_session()
            await self.release_login_flow(pending.login_owner)
            return {
                "ok": False,
                "need_password": False,
                "relogin_required": True,
                "error": "登录会话已失效，请重新生成二维码并扫码，或重新发送验证码登录",
            }
        except tg_errors.PasswordHashInvalidError:
            return {"ok": False, "need_password": True, "error": "二级密码错误"}
        except Exception as exc:
            if not self._is_broken_session_storage(exc):
                await self.release_login_flow(pending.login_owner)
                raise
            await self.reset_user_session()
            await self.release_login_flow(pending.login_owner)
            return {
                "ok": False,
                "need_password": False,
                "relogin_required": True,
                "error": "本地会话存储异常，已自动重置，请重新扫码登录",
            }

    def _release_login_owner_sync(self, owner: str | None = None) -> None:
        if owner is None or self._login_owner == owner:
            self._login_owner = None
            self._login_owner_expires_at = 0.0

    def _clear_pending_phone_login_data(self) -> None:
        self._pending_phone_hash.clear()
        self._pending_two_factor_phone = None

    async def _ensure_not_authorized_for_login(self) -> None:
        if await self.is_user_authorized():
            raise RuntimeError("当前已登录 Telegram 用户账号，请先退出登录后再切换账号")

    async def claim_login_flow(self, owner: str = "panel") -> None:
        async with self._login_owner_lock:
            now = time.monotonic()
            existing_owner = self._login_owner
            existing_expired = bool(existing_owner and now >= self._login_owner_expires_at)
            if existing_owner and not existing_expired and existing_owner != owner:
                raise RuntimeError("已有其他登录流程正在进行，请先完成或取消后再试")
            if existing_owner != owner or existing_expired:
                self._clear_pending_phone_login_data()
            timeout = max(300, int(getattr(self.settings, "bot_login_timeout_seconds", 600) or 600))
            self._login_owner = owner
            self._login_owner_expires_at = now + timeout

    async def release_login_flow(self, owner: str | None = None) -> None:
        async with self._login_owner_lock:
            if owner is None or self._login_owner == owner or self._login_owner is None:
                self._clear_pending_phone_login_data()
            self._release_login_owner_sync(owner)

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
            self._user_connect_error = None
        except Exception as exc:
            self._user_connect_error = str(exc)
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
            self._release_login_owner_sync()

    async def cancel_qr_login(self, session_id: str | None = None) -> None:
        """取消指定或全部待处理的扫码登录会话。"""
        if session_id:
            await self._drop_pending_qr(session_id)
        else:
            await self._clear_pending_qr()

    async def create_qr_login(self, *, login_owner: str = "panel") -> dict[str, Any]:
        await self.claim_login_flow(login_owner)
        try:
            await self._ensure_not_authorized_for_login()
            # 每次重新生成二维码都自动重置旧 user 会话，避免手动删除 session 文件。
            await self.reset_user_session()
            try:
                qr_login = await self.user_client.qr_login()
            except Exception as exc:
                if not self._is_broken_session_storage(exc):
                    raise
                await self.reset_user_session()
                qr_login = await self.user_client.qr_login()
            session_id = str(uuid.uuid4())
            pending = PendingQRLogin(
                session_id=session_id,
                created_at=datetime.utcnow(),
                qr_login=qr_login,
                need_password=False,
                login_owner=login_owner,
            )
        except Exception:
            await self.release_login_flow(login_owner)
            raise
        self._pending_qr[session_id] = pending
        pending.wait_task = asyncio.create_task(self._watch_qr_login(session_id))

        qr_url = qr_login.url
        img = qrcode.make(qr_url)
        buffer = io.BytesIO()
        img.save(buffer, format="PNG")
        qr_image_base64 = base64.b64encode(buffer.getvalue()).decode("ascii")

        return {
            "ok": True,
            "session_id": session_id,
            "qr_url": qr_url,
            "qr_image_base64": qr_image_base64,
        }

    async def check_qr_login(self, session_id: str, timeout_seconds: int = 1) -> dict[str, Any]:
        pending = self._pending_qr.get(session_id)
        if not pending:
            return {"ok": False, "status": "expired", "error": "二维码会话不存在或已过期"}

        if pending.created_at < datetime.utcnow() - timedelta(minutes=5):
            await self._drop_pending_qr(session_id)
            await self.release_login_flow(pending.login_owner)
            return {"ok": False, "status": "expired", "error": "二维码已过期，请重新生成"}

        if pending.status == "pending" and pending.wait_task:
            await self._wait_pending_qr(pending, timeout_seconds)

        if pending.status == "authorized":
            await self._drop_pending_qr(session_id)
            await self.release_login_flow(pending.login_owner)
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
            await self.release_login_flow(pending.login_owner)
            return {
                "ok": False,
                "status": "expired",
                "relogin_required": pending.relogin_required,
                "error": error_message,
            }

        await self._drop_pending_qr(session_id)
        await self.release_login_flow(pending.login_owner)
        return {"ok": False, "status": "failed", "error": pending.error or "扫码登录失败"}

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

    async def send_notification(self, message: str | BotNotification) -> bool:
        if not self.settings.notify_chat_id:
            logger.warning("未配置 NOTIFY_CHAT_ID，跳过发送通知")
            return False
        text = str(message or "").strip()
        if not text:
            return False
        try:
            if isinstance(message, BotNotification):
                await self._bot_api.send_rich_message(
                    int(self.settings.notify_chat_id),
                    message.rich_html,
                    fallback_html=message.fallback_html,
                )
            else:
                await self._bot_api.send_message(int(self.settings.notify_chat_id), text)
            return True
        except Exception as exc:
            logger.error("发送通知失败: %s", exc)
            return False

    async def cleanup(self) -> None:
        now = datetime.utcnow()
        expired = [
            sid for sid, data in self._pending_qr.items() if data.created_at < now - timedelta(minutes=5)
        ]
        for sid in expired:
            await self._drop_pending_qr(sid)
