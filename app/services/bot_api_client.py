import asyncio
import json
import logging
import uuid
from typing import Any
from urllib import error as url_error
from urllib import request as url_request

logger = logging.getLogger(__name__)


class BotApiError(RuntimeError):
    """Telegram Bot API 调用失败。"""

    def __init__(
        self,
        description: str,
        *,
        http_status: int | None = None,
        telegram_error_code: int | None = None,
    ):
        super().__init__(description)
        self.description = str(description)
        self.http_status = http_status
        self.telegram_error_code = telegram_error_code


class BotApiClient:
    """基于标准库的 Telegram Bot API 异步封装，供 Bot 管理交互使用。"""

    def __init__(self, token: str):
        self._token = str(token or "").strip()

    @property
    def enabled(self) -> bool:
        return bool(self._token)

    def _url(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self._token}/{method}"

    @staticmethod
    def _http_error_info(
        exc: url_error.HTTPError,
    ) -> tuple[str, int | None, int | None]:
        http_status = int(getattr(exc, "code", 0) or 0) or None
        description = ""
        telegram_error_code: int | None = None
        try:
            raw = exc.read().decode("utf-8", errors="ignore")
            payload = json.loads(raw)
            description = str(payload.get("description") or "").strip()
            raw_code = int(payload.get("error_code") or 0)
            if raw_code:
                telegram_error_code = raw_code
        except Exception:
            pass
        if not description:
            reason = str(getattr(exc, "reason", "") or "").strip()
            if http_status and reason:
                description = f"HTTP {http_status}: {reason}"
            elif http_status:
                description = f"HTTP {http_status}"
            else:
                description = str(exc)
        return description, http_status, telegram_error_code

    def _request_sync(
        self,
        method: str,
        body: bytes,
        content_type: str,
        timeout_seconds: int,
    ) -> Any:
        if not self._token:
            raise BotApiError("BOT_TOKEN 未配置")
        request = url_request.Request(
            self._url(method),
            data=body,
            headers={"Content-Type": content_type},
            method="POST",
        )
        try:
            with url_request.urlopen(request, timeout=timeout_seconds) as response:
                raw = response.read().decode("utf-8", errors="ignore")
        except url_error.HTTPError as exc:
            description, http_status, telegram_error_code = self._http_error_info(exc)
            raise BotApiError(
                description,
                http_status=http_status,
                telegram_error_code=telegram_error_code,
            ) from exc
        except Exception as exc:
            raise BotApiError(f"Bot 接口请求失败：{exc}") from exc

        try:
            payload = json.loads(raw)
        except Exception as exc:
            raise BotApiError("Bot 接口返回格式异常") from exc
        if not payload.get("ok"):
            raw_code = int(payload.get("error_code") or 0)
            raise BotApiError(
                str(payload.get("description") or "Bot 接口调用失败"),
                http_status=200,
                telegram_error_code=raw_code or None,
            )
        return payload.get("result")

    async def call(
        self,
        method: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout_seconds: int = 15,
    ) -> Any:
        body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        return await asyncio.to_thread(
            self._request_sync,
            method,
            body,
            "application/json",
            timeout_seconds,
        )

    async def send_message(
        self,
        chat_id: int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
        message_thread_id: int | None = None,
    ) -> Any:
        payload: dict[str, Any] = {
            "chat_id": int(chat_id),
            "text": str(text),
            "parse_mode": parse_mode,
            "disable_web_page_preview": True,
        }
        if message_thread_id is not None:
            payload["message_thread_id"] = int(message_thread_id)
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return await self.call("sendMessage", payload)

    @staticmethod
    def _should_fallback_from_rich_message(exc: Exception) -> bool:
        text = str(exc).lower()
        # 目标会话、话题或权限错误属于业务失败，绝不能再降级重发到默认会话。
        no_fallback_markers = (
            "chat not found",
            "message thread",
            "message_thread",
            "thread not found",
            "thread id",
            "thread_invalid",
            "topic not found",
            "topic invalid",
            "topic deleted",
            "topic closed",
            "topic_closed",
            "topic_deleted",
            "topic_id_invalid",
            "message_thread_id_invalid",
            "chat_write_forbidden",
            "chat write forbidden",
            "chat_admin_required",
            "not enough rights",
            "have no rights",
            "forbidden",
            "bot was blocked",
            "bot was kicked",
            "user is deactivated",
        )
        if any(marker in text for marker in no_fallback_markers):
            return False
        if isinstance(exc, BotApiError):
            if exc.http_status == 404 or exc.telegram_error_code == 404:
                return True
        if text.strip() == "not found":
            return True
        markers = (
            "method not found",
            "unknown method",
            "unsupported",
            "not supported",
            "not implemented",
            "sendrichmessage",
            "rich message",
            "rich_message",
        )
        return any(marker in text for marker in markers)

    async def send_rich_message(
        self,
        chat_id: int,
        rich_html: str,
        *,
        fallback_html: str | None = None,
        reply_markup: dict[str, Any] | None = None,
        message_thread_id: int | None = None,
    ) -> Any:
        """发送富文本消息；接口不可用时降级为 sendMessage(parse_mode=HTML)。"""
        payload: dict[str, Any] = {
            "chat_id": int(chat_id),
            "rich_message": {"html": str(rich_html)},
        }
        if message_thread_id is not None:
            payload["message_thread_id"] = int(message_thread_id)
        if reply_markup:
            payload["reply_markup"] = reply_markup
        try:
            return await self.call("sendRichMessage", payload, timeout_seconds=20)
        except BotApiError as exc:
            if not self._should_fallback_from_rich_message(exc):
                raise
            logger.warning("sendRichMessage 不可用，降级为 sendMessage 发送：%s", exc)
            return await self.send_message(
                chat_id,
                fallback_html if fallback_html is not None else rich_html,
                reply_markup=reply_markup,
                parse_mode="HTML",
                message_thread_id=message_thread_id,
            )

    async def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
    ) -> Any:
        payload: dict[str, Any] = {
            "chat_id": int(chat_id),
            "message_id": int(message_id),
            "text": str(text),
            "parse_mode": parse_mode,
            "disable_web_page_preview": True,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        try:
            return await self.call("editMessageText", payload)
        except BotApiError as exc:
            if "message is not modified" in str(exc).lower():
                return True
            raise

    async def answer_callback_query(
        self,
        callback_query_id: str,
        text: str = "",
        *,
        show_alert: bool = False,
    ) -> None:
        payload: dict[str, Any] = {"callback_query_id": str(callback_query_id)}
        if text:
            payload["text"] = str(text)[:190]
        if show_alert:
            payload["show_alert"] = True
        try:
            await self.call("answerCallbackQuery", payload, timeout_seconds=10)
        except Exception as exc:
            logger.warning("回答 Bot 回调失败(callback_id=%s): %s", callback_query_id, exc)

    async def delete_message(self, chat_id: int, message_id: int) -> bool:
        try:
            await self.call(
                "deleteMessage",
                {"chat_id": int(chat_id), "message_id": int(message_id)},
                timeout_seconds=10,
            )
            return True
        except Exception as exc:
            logger.warning(
                "删除 Bot 消息失败(chat_id=%s message_id=%s): %s",
                chat_id,
                message_id,
                exc,
            )
            return False

    async def send_photo(
        self,
        chat_id: int,
        photo_bytes: bytes,
        *,
        caption: str = "",
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
        filename: str = "qr.png",
    ) -> Any:
        boundary = f"----TopicBackup{uuid.uuid4().hex}"
        chunks: list[bytes] = []

        def add_field(name: str, value: str) -> None:
            chunks.append(
                (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                    f"{value}\r\n"
                ).encode("utf-8")
            )

        add_field("chat_id", str(int(chat_id)))
        if caption:
            add_field("caption", str(caption))
            add_field("parse_mode", parse_mode)
        if reply_markup:
            add_field("reply_markup", json.dumps(reply_markup, ensure_ascii=False))
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="photo"; filename="{filename}"\r\n'
                "Content-Type: image/png\r\n\r\n"
            ).encode("utf-8")
        )
        chunks.append(photo_bytes)
        chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
        body = b"".join(chunks)
        content_type = f"multipart/form-data; boundary={boundary}"
        return await asyncio.to_thread(
            self._request_sync,
            "sendPhoto",
            body,
            content_type,
            20,
        )
