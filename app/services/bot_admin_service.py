import asyncio
import base64
import logging
import re
import time
import weakref
from dataclasses import dataclass
from typing import Any

from app.config import Settings
from app.db import Database
from app.services import bot_admin_messages as messages
from app.services.bot_api_client import BotApiClient
from app.services.bot_admin_registry import BotAdminRegistry
from app.services.clone_settings_service import CloneSettingsService
from app.services.recovery_worker import RecoveryWorker
from app.services.telegram_manager import TelegramManager
from app.services.topic_service import TopicService
from app.services.update_service import UpdateService

logger = logging.getLogger(__name__)

STAGE_AWAITING_PHONE = "awaiting_phone"
STAGE_AWAITING_CODE = "awaiting_code"
STAGE_AWAITING_TWO_FACTOR = "awaiting_two_factor"
STAGE_AWAITING_QR = "awaiting_qr"
STAGE_AWAITING_QR_TWO_FACTOR = "awaiting_qr_two_factor"
SENSITIVE_LOGIN_STAGES = {
    STAGE_AWAITING_CODE,
    STAGE_AWAITING_TWO_FACTOR,
    STAGE_AWAITING_QR_TWO_FACTOR,
}
KNOWN_COMMANDS = {
    "/start",
    "/menu",
    "/cancel",
    "/help",
    "/login",
    "/logout",
    "/status",
    "/account",
    "/update",
}


@dataclass
class LoginFlowState:
    stage: str
    chat_id: int
    expires_at: float
    phone: str = ""
    code: str = ""
    qr_session_id: str = ""
    qr_message_id: int | None = None
    qr_refresh_count: int = 0
    qr_task: asyncio.Task | None = None
    timeout_task: asyncio.Task | None = None
    login_owner: str = ""
    login_flow_id: str = ""


class BotAdminService:
    """Telegram Bot 管理交互：管理员鉴权、Telegram 账号登录与面板核心功能。"""

    def __init__(
        self,
        db: Database,
        settings: Settings,
        telegram: TelegramManager,
        topic_service: TopicService,
        clone_settings_service: CloneSettingsService,
        recovery_worker: RecoveryWorker,
        update_service: UpdateService,
        admin_registry: BotAdminRegistry,
    ):
        self.db = db
        self.settings = settings
        self.telegram = telegram
        self.topic_service = topic_service
        self.clone_settings_service = clone_settings_service
        self.recovery_worker = recovery_worker
        self.update_service = update_service
        self.bot_api = BotApiClient(getattr(settings, "bot_token", ""))
        self.admin_registry = admin_registry
        self._user_locks: weakref.WeakValueDictionary[int, asyncio.Lock] = weakref.WeakValueDictionary()
        self._login_timeout_seconds = max(
            30,
            int(getattr(settings, "bot_login_timeout_seconds", 600) or 600),
        )
        self._states: dict[int, LoginFlowState] = {}
        self._expired_sensitive_inputs: dict[int, float] = {}
        self._background_tasks: set[asyncio.Task] = set()
        if not admin_registry.list_admins().get("count"):
            logger.warning("未配置 Bot 管理员，可通过 Web 面板“系统设置 → Bot 管理员”添加管理员")

    def _user_lock(self, user_id: int) -> asyncio.Lock:
        lock = self._user_locks.get(user_id)
        if lock is None:
            lock = asyncio.Lock()
            self._user_locks[user_id] = lock
        return lock

    def is_admin(self, user_id: int) -> bool:
        return self.admin_registry.is_admin(user_id)

    @staticmethod
    def _login_owner(user_id: int) -> str:
        return f"bot:{int(user_id)}"

    @staticmethod
    def _extract_known_command(text: str) -> str:
        stripped = str(text or "").strip()
        if not stripped.startswith("/"):
            return ""
        token = stripped.split()[0].split("@", 1)[0].lower()
        return token if token in KNOWN_COMMANDS else ""

    @staticmethod
    def normalize_login_code(raw: str) -> str:
        """去掉验证码中的空格、连字符等分隔符。"""
        return re.sub(r"[^0-9A-Za-z]", "", str(raw or ""))

    @staticmethod
    def normalize_phone(raw: str) -> str:
        return re.sub(r"[\s\-()]", "", str(raw or "").strip())

    @staticmethod
    def _display_name(user: dict[str, Any] | None) -> str:
        if not isinstance(user, dict):
            return ""
        name = str(user.get("first_name") or "").strip()
        username = str(user.get("username") or "").strip()
        if name and username:
            return f"{name}（@{username}）"
        if name:
            return name
        if username:
            return f"@{username}"
        return str(user.get("id") or "")

    def _track_task(self, task: asyncio.Task, *, name: str = "") -> asyncio.Task:
        if name and not task.get_name().startswith(name):
            task.set_name(name)
        self._background_tasks.add(task)

        def _done_callback(finished: asyncio.Task) -> None:
            self._background_tasks.discard(finished)
            if finished.cancelled():
                return
            exc = finished.exception()
            if exc is not None:
                logger.error(
                    "Bot 后台任务异常(%s): %s",
                    finished.get_name(),
                    exc,
                    exc_info=(type(exc), exc, exc.__traceback__),
                )

        task.add_done_callback(_done_callback)
        return task

    def _spawn(self, coro: Any, *, name: str = "") -> asyncio.Task:
        return self._track_task(asyncio.create_task(coro), name=name)

    async def stop(self) -> None:
        session_ids: list[str] = []
        tasks: list[asyncio.Task] = []
        for state in list(self._states.values()):
            if state.qr_session_id:
                session_ids.append(state.qr_session_id)
            for task in (state.qr_task, state.timeout_task):
                if task and not task.done():
                    task.cancel()
                    tasks.append(task)
        self._states.clear()
        for session_id in session_ids:
            await self.telegram.cancel_qr_login(session_id)
        for task in list(self._background_tasks):
            if not task.done():
                task.cancel()
                tasks.append(task)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._background_tasks.clear()

    async def _send_text(
        self,
        chat_id: int,
        text: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> None:
        try:
            await self.bot_api.send_message(chat_id, text, reply_markup=reply_markup)
        except Exception as exc:
            logger.error("发送 Bot 管理消息失败(chat_id=%s): %s", chat_id, exc)

    async def _edit_or_send(
        self,
        chat_id: int,
        message_id: int | None,
        text: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> None:
        if message_id:
            try:
                await self.bot_api.edit_message_text(
                    chat_id,
                    message_id,
                    text,
                    reply_markup=reply_markup,
                )
                return
            except Exception as exc:
                logger.debug("编辑 Bot 消息失败，改为发送新消息: %s", exc)
        await self._send_text(chat_id, text, reply_markup=reply_markup)

    async def _delete_message(self, chat_id: int, message_id: int | None) -> None:
        if message_id:
            await self.bot_api.delete_message(chat_id, message_id)

    async def handle_update(self, update: dict[str, Any]) -> None:
        if not isinstance(update, dict):
            return
        callback_query = update.get("callback_query")
        if isinstance(callback_query, dict):
            from_user = callback_query.get("from") if isinstance(callback_query.get("from"), dict) else {}
            user_id = int(from_user.get("id") or 0)
            await self._prune_expired_states()
            async with self._user_lock(user_id):
                await self._handle_callback_query(callback_query, from_user, user_id)
            return
        message = update.get("message")
        if isinstance(message, dict):
            from_user = message.get("from") if isinstance(message.get("from"), dict) else {}
            sender_id = int(from_user.get("id") or 0)
            await self._prune_expired_states(exclude_user_id=sender_id)
            async with self._user_lock(sender_id):
                await self._handle_message(message, from_user, sender_id)

    async def _prune_expired_states(self, exclude_user_id: int | None = None) -> None:
        now = time.monotonic()
        expired = [
            user_id
            for user_id, state in self._states.items()
            if state.expires_at <= now and user_id != exclude_user_id
        ]
        for user_id in expired:
            state = self._states.get(user_id)
            if state is not None:
                await self._handle_login_timeout(user_id, state)

    async def _reset_login_state(self, user_id: int) -> None:
        state = self._states.pop(user_id, None)
        login_flow_id = state.login_flow_id if state is not None else ""
        current = asyncio.current_task()
        if state is not None:
            for task in (state.qr_task, state.timeout_task):
                if task and not task.done() and task is not current:
                    task.cancel()
            if state.qr_session_id:
                try:
                    await self.telegram.cancel_qr_login(state.qr_session_id)
                except Exception as exc:
                    logger.warning("取消二维码登录会话失败(session=%s): %s", state.qr_session_id, exc)
        try:
            if login_flow_id:
                await self.telegram.release_login_flow(
                    self._login_owner(user_id),
                    login_flow_id,
                )
            else:
                await self.telegram.release_login_flow(self._login_owner(user_id))
        except Exception as exc:
            logger.warning("释放登录流程所有权失败(user_id=%s): %s", user_id, exc)

    async def revoke_admin_access(self, user_id: int) -> None:
        """移除管理员后立即清理其登录与扫码流程，不影响其他管理员或共享账号。"""
        try:
            target_user_id = int(user_id)
        except (TypeError, ValueError):
            return
        async with self._user_lock(target_user_id):
            state = self._states.get(target_user_id)
            tasks: list[asyncio.Task] = []
            if state is not None:
                current = asyncio.current_task()
                tasks = [
                    task
                    for task in (state.qr_task, state.timeout_task)
                    if task and not task.done() and task is not current
                ]
            self._expired_sensitive_inputs.pop(target_user_id, None)
            await self._reset_login_state(target_user_id)
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

    def _schedule_login_timeout(self, user_id: int, state: LoginFlowState) -> None:
        if state.timeout_task and not state.timeout_task.done():
            state.timeout_task.cancel()
        state.timeout_task = self._spawn(
            self._watch_login_timeout(user_id, state),
            name=f"bot-login-timeout-{user_id}",
        )

    async def _watch_login_timeout(self, user_id: int, state: LoginFlowState) -> None:
        try:
            while True:
                if self._states.get(user_id) is not state:
                    return
                now = time.monotonic()
                if now >= state.expires_at:
                    await self._handle_login_timeout(user_id, state)
                    return
                await asyncio.sleep(max(0.2, min(state.expires_at - now, 30.0)))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("登录状态超时监听异常(user_id=%s): %s", user_id, exc)

    async def _handle_login_timeout(
        self,
        user_id: int,
        state: LoginFlowState,
        *,
        remember_sensitive: bool = True,
    ) -> None:
        if self._states.get(user_id) is not state:
            return
        chat_id = state.chat_id
        if remember_sensitive and state.stage in SENSITIVE_LOGIN_STAGES:
            self._expired_sensitive_inputs[user_id] = time.monotonic() + 300
        await self._reset_login_state(user_id)
        await self._send_text(
            chat_id,
            messages.login_timeout_text(),
            messages.main_menu_keyboard(),
        )

    async def _handle_message(
        self,
        message: dict[str, Any],
        from_user: dict[str, Any] | None = None,
        user_id: int | None = None,
    ) -> None:
        if not isinstance(message, dict):
            return
        chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
        if chat.get("type") != "private":
            return
        if from_user is None:
            from_user = message.get("from") if isinstance(message.get("from"), dict) else {}
        if user_id is None:
            user_id = int(from_user.get("id") or 0)
        chat_id = int(chat.get("id") or 0)
        if not user_id or not chat_id:
            return
        if not self.is_admin(user_id):
            await self._send_text(chat_id, messages.no_permission_text())
            return

        raw_text = str(message.get("text") or "")
        text = raw_text.strip()
        message_id = int(message.get("message_id") or 0)
        command = self._extract_known_command(text)

        expired_sensitive_until = self._expired_sensitive_inputs.get(user_id)
        if expired_sensitive_until is not None:
            if expired_sensitive_until < time.monotonic():
                self._expired_sensitive_inputs.pop(user_id, None)
            elif user_id not in self._states:
                self._expired_sensitive_inputs.pop(user_id, None)
                if not command:
                    await self._delete_message(chat_id, message_id)
                    await self._send_text(
                        chat_id,
                        messages.login_timeout_text(),
                        messages.main_menu_keyboard(),
                    )
                    return

        state = self._states.get(user_id)
        if state is not None and state.expires_at <= time.monotonic():
            if state.stage in SENSITIVE_LOGIN_STAGES and not command:
                await self._delete_message(chat_id, message_id)
                await self._handle_login_timeout(user_id, state, remember_sensitive=False)
                return
            await self._handle_login_timeout(user_id, state, remember_sensitive=False)
            state = None
            if not command:
                return

        if command == "/cancel":
            had_state = user_id in self._states
            await self._reset_login_state(user_id)
            if had_state:
                await self._send_text(
                    chat_id,
                    messages.login_cancelled_text(),
                    messages.main_menu_keyboard(),
                )
            else:
                await self._send_text(
                    chat_id,
                    messages.action_result_text(
                        "ℹ️ 当前没有登录流程",
                        [("说明", "没有需要取消的登录操作。")],
                    ),
                    messages.main_menu_keyboard(),
                )
            return

        if command in {"/start", "/menu"}:
            await self._reset_login_state(user_id)
            await self._send_text(
                chat_id,
                messages.main_menu_text(self._display_name(from_user)),
                messages.main_menu_keyboard(),
            )
            return

        if command == "/help":
            await self._send_text(chat_id, messages.help_text(), messages.help_keyboard())
            return

        if command == "/login":
            await self._reset_login_state(user_id)
            await self._send_text(
                chat_id,
                messages.login_menu_text(),
                messages.login_menu_keyboard(),
            )
            return

        if command == "/logout":
            await self._reset_login_state(user_id)
            await self._send_text(
                chat_id,
                messages.logout_confirm_text(),
                messages.logout_confirm_keyboard(),
            )
            return

        if state is not None:
            if command in {"/status", "/account", "/update"}:
                await self._send_text(
                    chat_id,
                    messages.login_in_progress_text(),
                    messages.login_cancel_keyboard(),
                )
                return

            if state.stage == STAGE_AWAITING_PHONE:
                if command or not text:
                    await self._send_text(
                        chat_id,
                        messages.login_phone_prompt_text(),
                        messages.login_cancel_keyboard(),
                    )
                    return
                await self._handle_phone_input(user_id, state, chat_id, raw_text)
                return

            if state.stage == STAGE_AWAITING_CODE:
                if command or not text:
                    await self._send_text(
                        chat_id,
                        messages.login_code_prompt_text(),
                        messages.login_cancel_keyboard(),
                    )
                    return
                await self._delete_message(chat_id, message_id)
                await self._handle_code_input(user_id, state, chat_id, raw_text)
                return

            if state.stage == STAGE_AWAITING_TWO_FACTOR:
                if command or not text:
                    await self._send_text(
                        chat_id,
                        messages.login_two_factor_prompt_text(),
                        messages.login_cancel_keyboard(),
                    )
                    return
                await self._delete_message(chat_id, message_id)
                await self._handle_phone_two_factor_input(user_id, state, chat_id, raw_text)
                return

            if state.stage == STAGE_AWAITING_QR:
                await self._send_text(
                    chat_id,
                    messages.qr_caption(refreshed=state.qr_refresh_count > 0),
                    messages.qr_keyboard(),
                )
                return

            if state.stage == STAGE_AWAITING_QR_TWO_FACTOR:
                if command or not text:
                    await self._send_text(
                        chat_id,
                        messages.login_two_factor_prompt_text(from_qr=True),
                        messages.login_cancel_keyboard(),
                    )
                    return
                await self._delete_message(chat_id, message_id)
                await self._handle_qr_two_factor_input(user_id, state, chat_id, raw_text)
                return

        if command in {"/status", "/account", "/update"}:
            if command == "/status":
                await self._send_running_status(chat_id)
            elif command == "/account":
                await self._send_account_status(chat_id)
            else:
                await self._send_update_status(chat_id)
            return
        if command:
            await self._send_text(
                chat_id,
                messages.action_result_text(
                    "❓ 未知命令",
                    [("说明", "请使用 /menu 打开管理菜单。")],
                ),
                messages.main_menu_keyboard(),
            )
            return
        await self._send_text(
            chat_id,
            messages.action_result_text(
                "🤖 TopicBackup 管理 Bot",
                [("提示", "请使用 /menu 打开管理菜单，或使用 /login 登录 Telegram 账号。")],
            ),
            messages.main_menu_keyboard(),
        )

    async def _handle_callback_query(
        self,
        callback_query: dict[str, Any],
        from_user: dict[str, Any] | None = None,
        user_id: int | None = None,
    ) -> None:
        if not isinstance(callback_query, dict):
            return
        callback_id = str(callback_query.get("id") or "")
        message = callback_query.get("message") if isinstance(callback_query.get("message"), dict) else {}
        chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
        if from_user is None:
            from_user = callback_query.get("from") if isinstance(callback_query.get("from"), dict) else {}
        if user_id is None:
            user_id = int(from_user.get("id") or 0)
        chat_id = int(chat.get("id") or 0)
        message_id = int(message.get("message_id") or 0)
        data = str(callback_query.get("data") or "")

        if chat.get("type") != "private" or not user_id or not chat_id:
            await self.bot_api.answer_callback_query(
                callback_id,
                "仅支持在私聊中使用管理功能",
                show_alert=True,
            )
            return
        if not self.is_admin(user_id):
            await self.bot_api.answer_callback_query(
                callback_id,
                "无权操作：仅 Bot 管理员可以使用。",
                show_alert=True,
            )
            return

        await self.bot_api.answer_callback_query(callback_id)
        try:
            await self._dispatch_callback(user_id, chat_id, message_id, data, from_user)
        except Exception as exc:
            logger.exception("处理 Bot 回调失败(user_id=%s data=%s): %s", user_id, data, exc)
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.action_result_text("❌ 操作失败", [("原因", str(exc))]),
                messages.main_menu_keyboard(),
            )

    async def _dispatch_callback(
        self,
        user_id: int,
        chat_id: int,
        message_id: int,
        data: str,
        from_user: dict[str, Any],
    ) -> None:
        if data == "menu:main":
            await self._reset_login_state(user_id)
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.main_menu_text(self._display_name(from_user)),
                messages.main_menu_keyboard(),
            )
            return

        if data == "menu:status":
            await self._send_running_status(chat_id, message_id)
            return

        if data == "menu:account":
            await self._send_account_status(chat_id, message_id)
            return

        if data == "menu:groups":
            await self._send_groups_list(chat_id, message_id)
            return

        if data == "menu:queue":
            await self._send_queue_list(chat_id, message_id)
            return

        if data == "menu:settings":
            await self._send_settings(chat_id, message_id)
            return

        if data == "menu:update":
            await self._send_update_status(chat_id, message_id)
            return

        if data == "login:menu":
            self._expired_sensitive_inputs.pop(user_id, None)
            await self._reset_login_state(user_id)
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.login_menu_text(),
                messages.login_menu_keyboard(),
            )
            return

        if data == "login:phone":
            self._expired_sensitive_inputs.pop(user_id, None)
            await self._reset_login_state(user_id)
            owner = self._login_owner(user_id)
            login_flow_id = ""
            try:
                login_flow_id = await self.telegram.claim_login_flow(
                    owner,
                    new_flow=True,
                )
                await self.telegram.ensure_not_authorized_for_login()
            except Exception as exc:
                if login_flow_id:
                    await self.telegram.release_login_flow(owner, login_flow_id)
                await self._edit_or_send(
                    chat_id,
                    message_id,
                    messages.login_failed_text(str(exc)),
                    messages.login_menu_keyboard(),
                )
                return
            state = LoginFlowState(
                stage=STAGE_AWAITING_PHONE,
                chat_id=chat_id,
                expires_at=time.monotonic() + self._login_timeout_seconds,
                login_owner=owner,
                login_flow_id=login_flow_id,
            )
            self._states[user_id] = state
            self._schedule_login_timeout(user_id, state)
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.login_phone_prompt_text(),
                messages.login_cancel_keyboard(),
            )
            return

        if data == "login:qr":
            self._expired_sensitive_inputs.pop(user_id, None)
            await self._start_qr_login(user_id, chat_id, progress_message_id=message_id)
            return

        if data == "login:qr_refresh":
            await self._handle_qr_refresh_callback(user_id, chat_id, message_id)
            return

        if data == "login:qr_check":
            await self._handle_qr_check_callback(user_id, chat_id, message_id)
            return

        if data == "login:cancel":
            await self._cancel_login_and_reply(user_id, chat_id, message_id)
            return

        if data == "account:logout_confirm":
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.logout_confirm_text(),
                messages.logout_confirm_keyboard(),
            )
            return

        if data == "account:logout":
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.action_result_text(
                    "🚪 正在退出登录",
                    [("状态", "正在清理 Telegram 用户会话...")],
                ),
                messages.inline_keyboard([]),
            )
            try:
                await self.telegram.logout_user_session()
            except Exception as exc:
                await self._edit_or_send(
                    chat_id,
                    message_id,
                    messages.logout_failed_text(exc),
                    messages.account_status_keyboard(),
                )
                return
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.logout_done_text(),
                messages.main_menu_keyboard(),
            )
            return

        if data.startswith("group:"):
            await self._dispatch_group_callback(user_id, chat_id, message_id, data)
            return

        if data.startswith("queue:"):
            await self._dispatch_queue_callback(user_id, chat_id, message_id, data)
            return

        if data == "settings:md5":
            await self._toggle_md5_setting(chat_id, message_id)
            return

        if data == "settings:concurrency":
            await self._cycle_concurrency_setting(chat_id, message_id)
            return

        if data == "update:check":
            await self._start_update_check(chat_id, message_id)
            return

        if data == "update:apply_confirm":
            await self._confirm_update_apply(chat_id, message_id)
            return

        if data == "update:apply":
            await self._start_update_apply(chat_id, message_id)
            return

        if data == "update:rollback_confirm":
            await self._confirm_update_rollback(chat_id, message_id)
            return

        if data == "update:rollback":
            await self._start_update_rollback(chat_id, message_id)
            return

        await self._edit_or_send(
            chat_id,
            message_id,
            messages.action_result_text(
                "⚠️ 操作已失效",
                [("说明", "按钮对应的操作不存在或已过期，请重新打开主菜单。")],
            ),
            messages.main_menu_keyboard(),
        )

    # ---------- 登录流程 ----------

    async def _cancel_login_and_reply(
        self,
        user_id: int,
        chat_id: int,
        message_id: int | None = None,
    ) -> None:
        await self._reset_login_state(user_id)
        await self._edit_or_send(
            chat_id,
            message_id,
            messages.login_cancelled_text(),
            messages.main_menu_keyboard(),
        )

    async def _finish_login_success(self, user_id: int, chat_id: int) -> None:
        state = self._states.get(user_id)
        if state is None:
            return
        qr_message_id = state.qr_message_id if state else None
        await self._reset_login_state(user_id)
        if qr_message_id:
            await self._delete_message(chat_id, qr_message_id)
        account = None
        try:
            status = await self.telegram.get_auth_status()
            account = status.get("user") if isinstance(status, dict) else None
        except Exception as exc:
            logger.warning("读取登录后账号信息失败: %s", exc)
        await self._send_text(
            chat_id,
            messages.login_success_text(account),
            messages.main_menu_keyboard(),
        )

    async def _handle_phone_input(
        self,
        user_id: int,
        state: LoginFlowState,
        chat_id: int,
        text: str,
    ) -> None:
        phone = self.normalize_phone(text)
        if not re.match(r"^\+?\d{6,15}$", phone):
            await self._send_text(
                chat_id,
                messages.action_result_text(
                    "❌ 手机号格式不正确",
                    [
                        ("输入", text[:80]),
                        ("要求", "请输入包含国家区号的手机号，例如 +8613800000000。"),
                    ],
                ),
                messages.login_cancel_keyboard(),
            )
            return
        try:
            result = await self.telegram.send_phone_code(
                phone,
                login_owner=self._login_owner(user_id),
                flow_id=state.login_flow_id or None,
            )
            if isinstance(result, dict) and result.get("flow_id"):
                state.login_flow_id = str(result["flow_id"])
        except Exception as exc:
            if (
                "已有其他登录流程" in str(exc)
                or "当前已登录" in str(exc)
                or "登录流程已失效" in str(exc)
                or "登录流程已更换" in str(exc)
            ):
                await self._reset_login_state(user_id)
                await self._send_text(
                    chat_id,
                    messages.login_failed_text(str(exc)),
                    messages.login_menu_keyboard(),
                )
                return
            # 发送失败已释放流程，下次输入号码时重新申请。
            state.login_flow_id = ""
            reason = str(exc) or "连接 Telegram 超时"
            await self._send_text(
                chat_id,
                messages.login_failed_text(f"发送验证码失败：{reason}，请重新输入手机号"),
                messages.login_cancel_keyboard(),
            )
            return
        state.phone = phone
        state.stage = STAGE_AWAITING_CODE
        state.expires_at = time.monotonic() + self._login_timeout_seconds
        await self._send_text(
            chat_id,
            messages.login_code_prompt_text(),
            messages.login_cancel_keyboard(),
        )

    async def _handle_code_input(
        self,
        user_id: int,
        state: LoginFlowState,
        chat_id: int,
        text: str,
    ) -> None:
        code = self.normalize_login_code(text)
        if not code:
            await self._send_text(
                chat_id,
                messages.login_code_prompt_text(),
                messages.login_cancel_keyboard(),
            )
            return
        try:
            result = await self.telegram.sign_in_with_code(
                state.phone,
                code,
                login_owner=self._login_owner(user_id),
                flow_id=state.login_flow_id or None,
            )
        except Exception as exc:
            result = {"ok": False, "error": str(exc)}
        if not isinstance(result, dict):
            result = {"ok": False, "error": "登录返回结果异常"}

        if result.get("ok"):
            await self._finish_login_success(user_id, chat_id)
            return
        if result.get("need_password"):
            state.code = code
            state.stage = STAGE_AWAITING_TWO_FACTOR
            state.expires_at = time.monotonic() + self._login_timeout_seconds
            await self._send_text(
                chat_id,
                messages.login_two_factor_prompt_text(),
                messages.login_cancel_keyboard(),
            )
            return

        error = str(result.get("error") or "验证码校验失败")
        if (
            result.get("relogin_required")
            or "过期" in error
            or "失效" in error
            or "当前已登录" in error
            or "已有其他登录流程" in error
        ):
            await self._reset_login_state(user_id)
            await self._send_text(
                chat_id,
                messages.login_failed_text(error),
                messages.main_menu_keyboard(),
            )
            return
        await self._send_text(
            chat_id,
            messages.login_failed_text(error),
            messages.login_cancel_keyboard(),
        )

    async def _handle_phone_two_factor_input(
        self,
        user_id: int,
        state: LoginFlowState,
        chat_id: int,
        text: str,
    ) -> None:
        password = text
        if not password.strip():
            await self._send_text(
                chat_id,
                messages.login_two_factor_prompt_text(),
                messages.login_cancel_keyboard(),
            )
            return
        try:
            result = await self.telegram.sign_in_with_code(
                state.phone,
                state.code,
                password,
                login_owner=self._login_owner(user_id),
                flow_id=state.login_flow_id or None,
            )
        except Exception as exc:
            result = {"ok": False, "error": str(exc)}
        if not isinstance(result, dict):
            result = {"ok": False, "error": "登录返回结果异常"}

        if result.get("ok"):
            await self._finish_login_success(user_id, chat_id)
            return
        error = str(result.get("error") or "两步验证失败")
        if result.get("need_password"):
            state.expires_at = time.monotonic() + self._login_timeout_seconds
            await self._send_text(
                chat_id,
                messages.login_failed_text(error or "两步验证密码错误，请重试。"),
                messages.login_cancel_keyboard(),
            )
            return
        await self._reset_login_state(user_id)
        await self._send_text(
            chat_id,
            messages.login_failed_text(error),
            messages.main_menu_keyboard(),
        )

    async def _start_qr_login(
        self,
        user_id: int,
        chat_id: int,
        *,
        progress_message_id: int | None = None,
        show_progress: bool = True,
        delete_message_id: int | None = None,
    ) -> None:
        await self._reset_login_state(user_id)
        state = LoginFlowState(
            stage=STAGE_AWAITING_QR,
            chat_id=chat_id,
            expires_at=time.monotonic() + self._login_timeout_seconds,
            login_owner=self._login_owner(user_id),
        )
        self._states[user_id] = state
        self._schedule_login_timeout(user_id, state)
        if show_progress:
            text = messages.qr_generating_text()
            keyboard = messages.login_cancel_keyboard()
            if progress_message_id:
                await self._edit_or_send(chat_id, progress_message_id, text, keyboard)
            else:
                await self._send_text(chat_id, text, keyboard)
        try:
            await self._create_and_send_qr(state, refreshed=False)
        except Exception as exc:
            await self._reset_login_state(user_id)
            await self._send_text(
                chat_id,
                messages.login_failed_text(f"生成二维码失败：{exc}"),
                messages.login_menu_keyboard(),
            )
            return
        if delete_message_id and delete_message_id != state.qr_message_id:
            await self._delete_message(chat_id, delete_message_id)
        state.qr_task = self._spawn(
            self._watch_qr_login(user_id, state),
            name=f"bot-qr-{user_id}",
        )

    async def _handle_qr_refresh_callback(
        self,
        user_id: int,
        chat_id: int,
        message_id: int,
    ) -> None:
        state = self._states.get(user_id)
        if state is not None and state.stage == STAGE_AWAITING_QR_TWO_FACTOR:
            await self._send_text(
                chat_id,
                messages.login_two_factor_prompt_text(from_qr=True),
                messages.login_cancel_keyboard(),
            )
            return
        if state is not None and state.stage == STAGE_AWAITING_QR and state.qr_session_id:
            try:
                result = await self.telegram.check_qr_login(state.qr_session_id, timeout_seconds=0)
            except Exception as exc:
                logger.warning("检查当前二维码状态失败: %s", exc)
                result = {}
            if self._states.get(user_id) is not state or state.stage != STAGE_AWAITING_QR:
                return
            status = str(result.get("status") or "")
            if status == "authorized":
                await self._finish_login_success(user_id, chat_id)
                return
            if status == "need_password":
                state.stage = STAGE_AWAITING_QR_TWO_FACTOR
                state.expires_at = time.monotonic() + self._login_timeout_seconds
                qr_message_id = state.qr_message_id
                state.qr_message_id = None
                if qr_message_id:
                    await self._delete_message(state.chat_id, qr_message_id)
                await self._send_text(
                    chat_id,
                    messages.login_two_factor_prompt_text(from_qr=True),
                    messages.login_cancel_keyboard(),
                )
                return
        await self._start_qr_login(
            user_id,
            chat_id,
            show_progress=False,
            delete_message_id=message_id,
        )

    async def _create_and_send_qr(
        self,
        state: LoginFlowState,
        *,
        refreshed: bool,
    ) -> None:
        result = await self.telegram.create_qr_login(login_owner=state.login_owner)
        if isinstance(result, dict) and result.get("flow_id"):
            state.login_flow_id = str(result["flow_id"])
        session_id = str(result.get("session_id") or "").strip()
        qr_base64 = str(result.get("qr_image_base64") or "").strip()
        if not session_id or not qr_base64:
            raise RuntimeError("Telegram 未返回有效的二维码会话")
        try:
            qr_bytes = base64.b64decode(qr_base64)
        except Exception as exc:
            raise RuntimeError(f"二维码图片解码失败：{exc}") from exc

        sent = await self.bot_api.send_photo(
            state.chat_id,
            qr_bytes,
            caption=messages.qr_caption(refreshed=refreshed),
            reply_markup=messages.qr_keyboard(),
        )
        old_message_id = state.qr_message_id
        state.qr_session_id = session_id
        if refreshed:
            state.qr_refresh_count += 1
        if isinstance(sent, dict) and sent.get("message_id"):
            state.qr_message_id = int(sent["message_id"])
        if old_message_id and old_message_id != state.qr_message_id:
            await self._delete_message(state.chat_id, old_message_id)

    async def _watch_qr_login(self, user_id: int, state: LoginFlowState) -> None:
        try:
            while True:
                if self._states.get(user_id) is not state:
                    return
                if time.monotonic() >= state.expires_at:
                    await self._handle_login_timeout(user_id, state)
                    return
                if state.stage != STAGE_AWAITING_QR:
                    return
                session_id = state.qr_session_id
                if not session_id:
                    return
                try:
                    result = await self.telegram.check_qr_login(session_id, timeout_seconds=5)
                except Exception as exc:
                    logger.warning("检查扫码登录状态失败: %s", exc)
                    await asyncio.sleep(2)
                    continue
                if self._states.get(user_id) is not state or state.qr_session_id != session_id:
                    return
                if state.stage != STAGE_AWAITING_QR:
                    return
                status = str(result.get("status") or "")
                if status == "authorized":
                    await self._finish_login_success(user_id, state.chat_id)
                    return
                if status == "need_password":
                    state.stage = STAGE_AWAITING_QR_TWO_FACTOR
                    state.expires_at = time.monotonic() + self._login_timeout_seconds
                    qr_message_id = state.qr_message_id
                    state.qr_message_id = None
                    if qr_message_id:
                        await self._delete_message(state.chat_id, qr_message_id)
                    await self._send_text(
                        state.chat_id,
                        messages.login_two_factor_prompt_text(from_qr=True),
                        messages.login_cancel_keyboard(),
                    )
                    return
                if status in {"expired", "failed"}:
                    try:
                        await self._create_and_send_qr(state, refreshed=True)
                    except Exception as exc:
                        logger.warning("自动刷新登录二维码失败: %s", exc)
                        if "已有其他登录流程" in str(exc):
                            await self._reset_login_state(user_id)
                            await self._send_text(
                                state.chat_id,
                                messages.login_failed_text(str(exc)),
                                messages.login_menu_keyboard(),
                            )
                            return
                        await asyncio.sleep(3)
                    continue
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("扫码登录监听异常(user_id=%s): %s", user_id, exc)

    async def _handle_qr_check_callback(
        self,
        user_id: int,
        chat_id: int,
        message_id: int,
    ) -> None:
        state = self._states.get(user_id)
        if state is None or state.stage not in {STAGE_AWAITING_QR, STAGE_AWAITING_QR_TWO_FACTOR}:
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.action_result_text(
                    "⌛ 二维码会话已失效",
                    [("说明", "当前没有进行中的扫码登录，请重新发起登录。")],
                ),
                messages.login_menu_keyboard(),
            )
            return
        if state.stage == STAGE_AWAITING_QR_TWO_FACTOR:
            await self._send_text(
                chat_id,
                messages.login_two_factor_prompt_text(from_qr=True),
                messages.login_cancel_keyboard(),
            )
            return
        if not state.qr_session_id:
            await self._send_text(
                chat_id,
                messages.login_failed_text("二维码会话不存在，请重新生成。"),
                messages.login_menu_keyboard(),
            )
            return
        try:
            result = await self.telegram.check_qr_login(state.qr_session_id, timeout_seconds=1)
        except Exception as exc:
            await self._send_text(
                chat_id,
                messages.login_failed_text(f"检查扫码状态失败：{exc}"),
                messages.login_menu_keyboard(),
            )
            return
        status = str(result.get("status") or "")
        if status == "authorized":
            await self._finish_login_success(user_id, chat_id)
            return
        if status == "need_password":
            state.stage = STAGE_AWAITING_QR_TWO_FACTOR
            state.expires_at = time.monotonic() + self._login_timeout_seconds
            qr_message_id = state.qr_message_id
            state.qr_message_id = None
            if qr_message_id:
                await self._delete_message(state.chat_id, qr_message_id)
            await self._send_text(
                chat_id,
                messages.login_two_factor_prompt_text(from_qr=True),
                messages.login_cancel_keyboard(),
            )
            return
        if status in {"expired", "failed"}:
            await self._start_qr_login(
                user_id,
                chat_id,
                show_progress=False,
                delete_message_id=message_id,
            )
            return
        await self._send_text(
            chat_id,
            messages.action_result_text(
                "⏳ 等待扫码确认",
                [("状态", "尚未检测到扫码后的确认操作，请完成扫码并在手机上确认。")],
            ),
            messages.qr_keyboard(),
        )

    async def _handle_qr_two_factor_input(
        self,
        user_id: int,
        state: LoginFlowState,
        chat_id: int,
        text: str,
    ) -> None:
        password = text
        if not password.strip():
            await self._send_text(
                chat_id,
                messages.login_two_factor_prompt_text(from_qr=True),
                messages.login_cancel_keyboard(),
            )
            return
        try:
            result = await self.telegram.sign_in_with_password_only(
                password,
                state.qr_session_id,
                login_owner=self._login_owner(user_id),
                flow_id=state.login_flow_id or None,
            )
        except Exception as exc:
            result = {"ok": False, "error": str(exc)}
        if not isinstance(result, dict):
            result = {"ok": False, "error": "登录返回结果异常"}
        if result.get("ok"):
            await self._finish_login_success(user_id, chat_id)
            return
        error = str(result.get("error") or "两步验证失败")
        if result.get("need_password"):
            state.expires_at = time.monotonic() + self._login_timeout_seconds
            await self._send_text(
                chat_id,
                messages.login_failed_text(error or "两步验证密码错误，请重试。"),
                messages.login_cancel_keyboard(),
            )
            return
        await self._reset_login_state(user_id)
        await self._send_text(
            chat_id,
            messages.login_failed_text(error),
            messages.main_menu_keyboard(),
        )

    # ---------- 运行状态与账号状态 ----------

    async def _running_summary(self) -> dict[str, Any]:
        groups = await self.db.list_source_groups()
        channels = await self.db.list_channels()
        banned = await self.db.list_banned_channels()
        queue = await self.db.list_recovery_queue()
        try:
            auth = await self.telegram.get_auth_status()
        except Exception as exc:
            logger.warning("读取账号状态失败: %s", exc)
            auth = {"user_authorized": False, "bot_authorized": False}
        standby_count = sum(
            1
            for item in channels
            if int(item.get("is_standby", 0)) == 1 and int(item.get("in_use", 0)) == 0
        )
        queue_counts: dict[str, int] = {}
        for item in queue:
            status = str(item.get("status") or "")
            queue_counts[status] = queue_counts.get(status, 0) + 1
        return {
            "version": self.settings.app_version,
            "enabled_groups": sum(1 for item in groups if int(item.get("enabled", 0)) == 1),
            "total_groups": len(groups),
            "standby_channels": standby_count,
            "banned_channels": len(banned),
            "queue_total": len(queue),
            "queue_pending": queue_counts.get("pending", 0),
            "queue_running": queue_counts.get("running", 0) + queue_counts.get("stopping", 0),
            "queue_waiting": queue_counts.get("waiting_standby", 0),
            "queue_failed": queue_counts.get("failed", 0),
            "user_authorized": bool(auth.get("user_authorized")),
            "bot_authorized": bool(auth.get("bot_authorized")),
            "update_repo": self.settings.update_repo,
        }

    async def _send_running_status(self, chat_id: int, message_id: int | None = None) -> None:
        summary = await self._running_summary()
        text = messages.running_status_text(summary)
        keyboard = messages.running_status_keyboard()
        if message_id:
            await self._edit_or_send(chat_id, message_id, text, keyboard)
        else:
            await self._send_text(chat_id, text, keyboard)

    async def _send_account_status(self, chat_id: int, message_id: int | None = None) -> None:
        status = await self.telegram.get_auth_status()
        text = messages.account_status_text(status)
        keyboard = messages.account_status_keyboard()
        if message_id:
            await self._edit_or_send(chat_id, message_id, text, keyboard)
        else:
            await self._send_text(chat_id, text, keyboard)

    # ---------- 任务组管理 ----------

    async def _send_groups_list(self, chat_id: int, message_id: int | None = None) -> None:
        groups = await self.db.list_source_groups()
        text = messages.groups_list_text(groups, shown=8)
        keyboard = messages.groups_list_keyboard(groups, shown=8)
        if message_id:
            await self._edit_or_send(chat_id, message_id, text, keyboard)
        else:
            await self._send_text(chat_id, text, keyboard)

    async def _send_group_detail(
        self,
        chat_id: int,
        message_id: int | None,
        group_id: int,
    ) -> None:
        group = await self.db.get_source_group_by_id(group_id)
        if group is None:
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.action_result_text(
                    "⚠️ 任务组不存在",
                    [("任务组编号", group_id)],
                ),
                messages.groups_list_keyboard([], shown=8),
            )
            return
        topics = await self.db.list_topics(group_id)
        bindings = await self.db.list_bindings(group_id)
        runtime = await self.clone_settings_service.get_settings()
        text = messages.group_detail_text(
            group,
            topic_count=len(topics),
            binding_count=len(bindings),
            global_md5_enabled=runtime.md5_mutation_enabled,
        )
        keyboard = messages.group_detail_keyboard(group)
        await self._edit_or_send(chat_id, message_id, text, keyboard)

    async def _dispatch_group_callback(
        self,
        user_id: int,
        chat_id: int,
        message_id: int,
        data: str,
    ) -> None:
        try:
            action, raw_id = data.split(":", 2)[1:]
            group_id = int(raw_id)
        except Exception:
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.action_result_text(
                    "⚠️ 操作已失效",
                    [("说明", "任务组参数无效。")],
                ),
                messages.main_menu_keyboard(),
            )
            return

        if action == "view":
            await self._send_group_detail(chat_id, message_id, group_id)
            return

        if action == "toggle":
            group = await self.db.get_source_group_by_id(group_id)
            if group is None:
                await self._send_group_detail(chat_id, message_id, group_id)
                return
            new_enabled = int(group.get("enabled", 0)) != 1
            await self.topic_service.set_source_group_enabled(group_id, new_enabled)
            await self._send_group_detail(chat_id, message_id, group_id)
            return

        if action == "sync":
            group = await self.db.get_source_group_by_id(group_id)
            if group is None:
                await self._send_group_detail(chat_id, message_id, group_id)
                return
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.action_result_text(
                    "🔄 正在同步话题",
                    [
                        ("任务组", group.get("title") or f"任务组 #{group_id}"),
                        ("状态", "正在从 Telegram 拉取话题列表，请稍候..."),
                    ],
                ),
                messages.inline_keyboard([]),
            )
            self._spawn(
                self._task_sync_group_topics(chat_id, message_id, group_id),
                name=f"bot-sync-group-{group_id}",
            )
            return

        if action == "delete_confirm":
            group = await self.db.get_source_group_by_id(group_id)
            if group is None:
                await self._send_group_detail(chat_id, message_id, group_id)
                return
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.group_delete_confirm_text(group),
                messages.group_delete_confirm_keyboard(group),
            )
            return

        if action == "delete":
            group = await self.db.get_source_group_by_id(group_id)
            if group is None:
                await self._send_group_detail(chat_id, message_id, group_id)
                return
            try:
                result = await self.topic_service.delete_source_group(group_id)
            except Exception as exc:
                await self._edit_or_send(
                    chat_id,
                    message_id,
                    messages.action_result_text(
                        "❌ 删除任务组失败",
                        [("原因", str(exc))],
                    ),
                    messages.group_detail_keyboard(group),
                )
                return
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.action_result_text(
                    "✅ 任务组已删除",
                    [
                        ("任务组", group.get("title") or f"任务组 #{group_id}"),
                        ("删除话题", result.get("topics", 0)),
                        ("删除绑定", result.get("topic_bindings", 0)),
                        ("删除封禁记录", result.get("banned_channels", 0)),
                        ("删除恢复任务", result.get("recovery_queue", 0)),
                    ],
                ),
                messages.inline_keyboard(
                    [
                        [("⬅️ 返回任务组列表", "menu:groups"), ("🏠 主菜单", "menu:main")],
                    ]
                ),
            )
            return

        await self._edit_or_send(
            chat_id,
            message_id,
            messages.action_result_text(
                "⚠️ 操作已失效",
                [("说明", "未知的任务组操作。")],
            ),
            messages.main_menu_keyboard(),
        )

    async def _task_sync_group_topics(
        self,
        chat_id: int,
        message_id: int,
        group_id: int,
    ) -> None:
        group = await self.db.get_source_group_by_id(group_id)
        group_title = (group or {}).get("title") or f"任务组 #{group_id}"
        try:
            topics = await self.topic_service.sync_topics(group_id)
        except Exception as exc:
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.action_result_text(
                    "❌ 同步话题失败",
                    [("任务组", group_title), ("原因", str(exc))],
                ),
                messages.inline_keyboard(
                    [
                        [("⬅️ 返回任务组", f"group:view:{group_id}"), ("🏠 主菜单", "menu:main")],
                    ]
                ),
            )
            return
        await self._edit_or_send(
            chat_id,
            message_id,
            messages.action_result_text(
                "✅ 话题同步完成",
                [("任务组", group_title), ("话题总数", len(topics))],
            ),
            messages.inline_keyboard(
                [
                    [("⬅️ 返回任务组", f"group:view:{group_id}"), ("🏠 主菜单", "menu:main")],
                ]
            ),
        )

    # ---------- 恢复队列管理 ----------

    async def _send_queue_list(self, chat_id: int, message_id: int | None = None) -> None:
        items = await self.db.list_recovery_queue()
        text = messages.queue_list_text(items, shown=8)
        keyboard = messages.queue_list_keyboard(items, shown=8)
        if message_id:
            await self._edit_or_send(chat_id, message_id, text, keyboard)
        else:
            await self._send_text(chat_id, text, keyboard)

    async def _send_queue_detail(
        self,
        chat_id: int,
        message_id: int | None,
        queue_id: int,
    ) -> None:
        item = await self.db.get_recovery_by_id(queue_id)
        if item is None:
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.action_result_text(
                    "⚠️ 任务不存在",
                    [("任务编号", f"#{queue_id}")],
                ),
                messages.queue_result_keyboard(),
            )
            return
        await self._edit_or_send(
            chat_id,
            message_id,
            messages.queue_detail_text(item),
            messages.queue_detail_keyboard(item),
        )

    async def _dispatch_queue_callback(
        self,
        user_id: int,
        chat_id: int,
        message_id: int,
        data: str,
    ) -> None:
        try:
            action, raw_id = data.split(":", 2)[1:]
            queue_id = int(raw_id)
        except Exception:
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.action_result_text(
                    "⚠️ 操作已失效",
                    [("说明", "恢复任务参数无效。")],
                ),
                messages.main_menu_keyboard(),
            )
            return

        item = await self.db.get_recovery_by_id(queue_id)

        if action == "view":
            await self._send_queue_detail(chat_id, message_id, queue_id)
            return

        if action in {"run", "continue", "restart"}:
            if item is None:
                await self._send_queue_detail(chat_id, message_id, queue_id)
                return
            if action == "run" and str(item.get("status") or "") not in {"pending", "waiting_standby"}:
                await self._edit_or_send(
                    chat_id,
                    message_id,
                    messages.action_result_text(
                        "⚠️ 当前状态无法执行",
                        [("任务编号", f"#{queue_id}"), ("当前状态", messages.queue_status_label(str(item.get("status") or "")))],
                    ),
                    messages.queue_detail_keyboard(item),
                )
                return
            if action == "continue" and str(item.get("status") or "") == "done":
                await self._edit_or_send(
                    chat_id,
                    message_id,
                    messages.action_result_text(
                        "⚠️ 任务已完成",
                        [("任务编号", f"#{queue_id}")],
                    ),
                    messages.queue_detail_keyboard(item),
                )
                return
            if action in {"continue", "restart"} and str(item.get("status") or "") in {"running", "stopping"}:
                await self._edit_or_send(
                    chat_id,
                    message_id,
                    messages.action_result_text(
                        "⚠️ 任务正在执行中",
                        [
                            ("任务编号", f"#{queue_id}"),
                            ("说明", "请等待任务结束，或先停止任务后再操作。"),
                        ],
                    ),
                    messages.queue_detail_keyboard(item),
                )
                return
            action_label = {"run": "执行", "continue": "继续（断点）", "restart": "从头重跑"}[action]
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.action_result_text(
                    "⏳ 正在提交恢复任务",
                    [
                        ("任务编号", f"#{queue_id}"),
                        ("操作", action_label),
                        ("状态", "后台正在执行，完成后会发送通知。"),
                    ],
                ),
                messages.inline_keyboard([]),
            )
            self._spawn(
                self._task_run_recovery(chat_id, message_id, queue_id, action),
                name=f"bot-queue-{action}-{queue_id}",
            )
            return

        if action == "stop":
            if item is None:
                await self._send_queue_detail(chat_id, message_id, queue_id)
                return
            try:
                updated = await self.db.stop_recovery_task(queue_id)
            except Exception as exc:
                await self._edit_or_send(
                    chat_id,
                    message_id,
                    messages.action_result_text(
                        "❌ 停止任务失败",
                        [("任务编号", f"#{queue_id}"), ("原因", str(exc))],
                    ),
                    messages.queue_detail_keyboard(item),
                )
                return
            await self._send_queue_detail(chat_id, message_id, queue_id)
            return

        if action == "delete_confirm":
            if item is None:
                await self._send_queue_detail(chat_id, message_id, queue_id)
                return
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.queue_confirm_text("delete", item),
                messages.queue_confirm_keyboard("delete", item),
            )
            return

        if action == "restart_confirm":
            if item is None:
                await self._send_queue_detail(chat_id, message_id, queue_id)
                return
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.queue_confirm_text("restart", item),
                messages.queue_confirm_keyboard("restart", item),
            )
            return

        if action == "delete":
            if item is None:
                await self._send_queue_detail(chat_id, message_id, queue_id)
                return
            try:
                deleted = await self.db.delete_recovery_task(queue_id)
            except Exception as exc:
                await self._edit_or_send(
                    chat_id,
                    message_id,
                    messages.action_result_text(
                        "❌ 删除任务失败",
                        [("任务编号", f"#{queue_id}"), ("原因", str(exc))],
                    ),
                    messages.queue_detail_keyboard(item),
                )
                return
            if deleted is None:
                await self._send_queue_detail(chat_id, message_id, queue_id)
                return
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.queue_result_text("✅ 恢复任务已删除", f"任务 #{queue_id} 已删除。"),
                messages.queue_result_keyboard(),
            )
            return

        await self._edit_or_send(
            chat_id,
            message_id,
            messages.action_result_text(
                "⚠️ 操作已失效",
                [("说明", "未知的恢复队列操作。")],
            ),
            messages.main_menu_keyboard(),
        )

    async def _task_run_recovery(
        self,
        chat_id: int,
        message_id: int,
        queue_id: int,
        action: str,
    ) -> None:
        try:
            if action == "continue":
                task = await self.db.requeue_recovery_task(queue_id=queue_id, restart=False)
                if task is None:
                    raise RuntimeError(f"任务 #{queue_id} 不存在")
            elif action == "restart":
                task = await self.db.requeue_recovery_task(queue_id=queue_id, restart=True)
                if task is None:
                    raise RuntimeError(f"任务 #{queue_id} 不存在")
            result = await self.recovery_worker.run_once_detailed(queue_id=queue_id)
        except Exception as exc:
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.queue_result_text("❌ 恢复任务执行失败", str(exc)),
                messages.queue_result_keyboard(),
            )
            return

        result_titles = {
            "done": "✅ 恢复任务已完成",
            "stopped": "⏹ 恢复任务已停止",
            "failed_retry": "⚠️ 恢复任务失败，将自动重试",
            "failed_final": "❌ 恢复任务失败",
            "waiting_standby": "⏳ 恢复任务等待备用频道",
            "none": "ℹ️ 恢复任务未执行",
        }
        title = result_titles.get(result.outcome, "ℹ️ 恢复任务状态")
        detail = result.message or f"任务 #{queue_id} 当前状态不满足执行条件。"
        await self._edit_or_send(
            chat_id,
            message_id,
            messages.queue_result_text(title, detail),
            messages.inline_keyboard(
                [
                    [("🔁 查看任务", f"queue:view:{queue_id}"), ("⬅️ 返回队列", "menu:queue")],
                    [("🏠 主菜单", "menu:main")],
                ]
            ),
        )

    # ---------- 系统设置 ----------

    async def _send_settings(self, chat_id: int, message_id: int | None = None) -> None:
        runtime = await self.clone_settings_service.get_settings()
        payload = {
            "md5_mutation_enabled": runtime.md5_mutation_enabled,
            "download_group_concurrency": runtime.download_group_concurrency,
        }
        temp_dir = str(getattr(self.settings, "clone_download_temp_dir", "") or "").strip()
        text = messages.settings_text(payload, temp_dir)
        keyboard = messages.settings_keyboard(payload)
        if message_id:
            await self._edit_or_send(chat_id, message_id, text, keyboard)
        else:
            await self._send_text(chat_id, text, keyboard)

    async def _toggle_md5_setting(self, chat_id: int, message_id: int) -> None:
        runtime = await self.clone_settings_service.get_settings()
        await self.clone_settings_service.update_settings(
            md5_mutation_enabled=not runtime.md5_mutation_enabled,
        )
        await self._send_settings(chat_id, message_id)

    async def _cycle_concurrency_setting(self, chat_id: int, message_id: int) -> None:
        runtime = await self.clone_settings_service.get_settings()
        next_value = runtime.download_group_concurrency % 5 + 1
        await self.clone_settings_service.update_settings(
            download_group_concurrency=next_value,
        )
        await self._send_settings(chat_id, message_id)

    # ---------- 更新中心 ----------

    async def _send_update_status(self, chat_id: int, message_id: int | None = None) -> None:
        status = await self.update_service.get_status()
        text = messages.update_status_text(status)
        keyboard = messages.update_status_keyboard(status)
        if message_id:
            await self._edit_or_send(chat_id, message_id, text, keyboard)
        else:
            await self._send_text(chat_id, text, keyboard)

    async def _start_update_check(self, chat_id: int, message_id: int) -> None:
        await self._edit_or_send(
            chat_id,
            message_id,
            messages.update_checking_text(),
            messages.inline_keyboard([]),
        )
        self._spawn(
            self._task_update_check(chat_id, message_id),
            name="bot-update-check",
        )

    async def _task_update_check(self, chat_id: int, message_id: int) -> None:
        try:
            status = await self.update_service.check_and_notify()
        except Exception as exc:
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.action_result_text(
                    "❌ 检查更新失败",
                    [("原因", str(exc))],
                ),
                messages.update_status_keyboard({}),
            )
            return
        await self._edit_or_send(
            chat_id,
            message_id,
            messages.update_status_text(status),
            messages.update_status_keyboard(status),
        )

    async def _confirm_update_apply(self, chat_id: int, message_id: int) -> None:
        status = await self.update_service.get_status()
        if not status.get("can_apply"):
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.update_status_text(status),
                messages.update_status_keyboard(status),
            )
            return
        await self._edit_or_send(
            chat_id,
            message_id,
            messages.update_apply_confirm_text(status),
            messages.update_apply_confirm_keyboard(),
        )

    async def _start_update_apply(self, chat_id: int, message_id: int) -> None:
        await self._edit_or_send(
            chat_id,
            message_id,
            messages.update_applying_text(),
            messages.inline_keyboard([]),
        )
        self._spawn(
            self._task_update_apply(chat_id, message_id),
            name="bot-update-apply",
        )

    async def _task_update_apply(self, chat_id: int, message_id: int) -> None:
        try:
            result = await self.update_service.confirm_and_trigger_update()
        except Exception as exc:
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.update_apply_failed_text(exc),
                messages.inline_keyboard(
                    [
                        [("⬅️ 返回更新中心", "menu:update"), ("🏠 主菜单", "menu:main")],
                    ]
                ),
            )
            return
        if not result.get("triggered"):
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.action_result_text(
                    "ℹ️ 无需更新",
                    [("说明", result.get("message") or "当前已是最新版本")],
                ),
                messages.inline_keyboard(
                    [
                        [("⬅️ 返回更新中心", "menu:update"), ("🏠 主菜单", "menu:main")],
                    ]
                ),
            )
            return
        await self._edit_or_send(
            chat_id,
            message_id,
            messages.update_apply_done_text(result),
            messages.inline_keyboard([]),
        )

    async def _confirm_update_rollback(self, chat_id: int, message_id: int) -> None:
        status = await self.update_service.get_status()
        if not status.get("can_rollback"):
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.update_status_text(status),
                messages.update_status_keyboard(status),
            )
            return
        await self._edit_or_send(
            chat_id,
            message_id,
            messages.update_rollback_confirm_text(status),
            messages.update_rollback_confirm_keyboard(),
        )

    async def _start_update_rollback(self, chat_id: int, message_id: int) -> None:
        await self._edit_or_send(
            chat_id,
            message_id,
            messages.update_rolling_back_text(),
            messages.inline_keyboard([]),
        )
        self._spawn(
            self._task_update_rollback(chat_id, message_id),
            name="bot-update-rollback",
        )

    async def _task_update_rollback(self, chat_id: int, message_id: int) -> None:
        try:
            result = await self.update_service.rollback_and_restart()
        except Exception as exc:
            await self._edit_or_send(
                chat_id,
                message_id,
                messages.update_rollback_failed_text(exc),
                messages.inline_keyboard(
                    [
                        [("⬅️ 返回更新中心", "menu:update"), ("🏠 主菜单", "menu:main")],
                    ]
                ),
            )
            return
        await self._edit_or_send(
            chat_id,
            message_id,
            messages.update_rollback_done_text(result.get("rolled_back_to")),
            messages.inline_keyboard([]),
        )
