import asyncio
import io
import logging
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError
from telethon import functions
from telethon.tl.types import Channel
from telethon.utils import get_peer_id

from app.db import Database
from app.services.telegram_links import extract_public_username
from app.services.telegram_manager import TelegramManager


class TopicService:
    def __init__(self, db: Database, telegram: TelegramManager, topic_avatar_dir: str):
        self.db = db
        self.telegram = telegram
        self.logger = logging.getLogger(__name__)
        self.topic_avatar_dir = Path(topic_avatar_dir)
        self.topic_avatar_dir.mkdir(parents=True, exist_ok=True)

    def _topic_avatar_filename(self, source_group_id: int, topic_id: int) -> str:
        return f"{int(source_group_id)}_{int(topic_id)}.jpg"

    def _resolve_avatar_file_path(self, avatar_path: str | None) -> Path | None:
        name = str(avatar_path or "").strip()
        if not name:
            return None
        safe_name = Path(name).name
        if safe_name != name:
            return None
        return self.topic_avatar_dir / safe_name

    @staticmethod
    def _normalize_avatar_image(raw_bytes: bytes) -> bytes:
        # Telegram 频道头像对尺寸/比例较敏感，这里统一做居中裁剪 + 512x512 JPEG 压缩。
        with Image.open(io.BytesIO(raw_bytes)) as image:
            image = ImageOps.exif_transpose(image)
            image = image.convert("RGB")
            width, height = image.size
            if width <= 0 or height <= 0:
                raise ValueError("无效图片尺寸")

            side = min(width, height)
            left = (width - side) // 2
            top = (height - side) // 2
            image = image.crop((left, top, left + side, top + side))
            resampling = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
            image = image.resize((512, 512), resampling)

            output = io.BytesIO()
            image.save(output, format="JPEG", quality=85, optimize=True)
            return output.getvalue()

    async def _get_topics_by_ids(
        self,
        request_cls: Any,
        use_messages_namespace: bool,
        source_chat_id: int,
        topic_ids: list[int],
    ) -> list[Any]:
        if not topic_ids:
            return []
        if use_messages_namespace:
            request = request_cls(
                peer=source_chat_id,
                topics=topic_ids,
            )
        else:
            request = request_cls(
                channel=source_chat_id,
                topics=topic_ids,
            )
        response = await self.telegram.user_client(request)
        return list(response.topics or [])

    async def _get_topics_by_ids_resilient(
        self,
        request_cls: Any,
        use_messages_namespace: bool,
        source_chat_id: int,
        topic_ids: list[int],
    ) -> list[Any]:
        if not topic_ids:
            return []

        result: list[Any] = []
        queue: list[list[int]] = [list(topic_ids)]
        while queue:
            batch = queue.pop(0)
            try:
                chunk = await self._get_topics_by_ids(
                    request_cls=request_cls,
                    use_messages_namespace=use_messages_namespace,
                    source_chat_id=source_chat_id,
                    topic_ids=batch,
                )
                result.extend(chunk)
            except Exception as exc:
                if len(batch) == 1:
                    self.logger.warning("topic_id=%s 回查失败，已跳过: %s", batch[0], exc)
                    continue
                mid = len(batch) // 2
                queue.insert(0, batch[mid:])
                queue.insert(0, batch[:mid])
        return result

    async def _resolve_source_group_entity(self, chat_ref: str | int) -> tuple[int, str, str]:
        entity = await self.telegram.resolve_chat(chat_ref, prefer_user=True)
        if not isinstance(entity, Channel) or not getattr(entity, "megagroup", False):
            raise ValueError("仅支持超级群组")

        chat_id = int(get_peer_id(entity))
        title = entity.title or str(chat_id)
        username = extract_public_username(entity)
        return chat_id, title, username

    async def add_source_group(self, chat_ref: str | int) -> dict[str, Any]:
        chat_id, title, username = await self._resolve_source_group_entity(chat_ref)
        return await self.db.add_or_update_source_group(
            chat_id=chat_id,
            title=title,
            username=username or None,
            username_checked=True,
        )

    async def _fetch_forum_topic_map(
        self,
        source_chat_id: int,
        existing_topic_ids: list[int] | None = None,
    ) -> dict[int, dict[str, Any]]:
        client = self.telegram.user_client

        topic_map: dict[int, dict[str, Any]] = {}
        seen_pages: set[tuple[int, int]] = set()
        offset_topic = 0
        offset_id = 0

        get_topics_request_cls = getattr(functions.messages, "GetForumTopicsRequest", None)
        get_topics_by_id_cls = getattr(functions.messages, "GetForumTopicsByIDRequest", None)
        use_messages_namespace = True
        if get_topics_request_cls is None:
            get_topics_request_cls = getattr(functions.channels, "GetForumTopicsRequest", None)
            get_topics_by_id_cls = getattr(functions.channels, "GetForumTopicsByIDRequest", None)
            use_messages_namespace = False
        if get_topics_request_cls is None:
            raise RuntimeError("当前 Telethon 版本不支持论坛话题同步接口")

        try:
            for _ in range(100):
                page_key = (int(offset_topic), int(offset_id))
                if page_key in seen_pages:
                    break
                seen_pages.add(page_key)

                if use_messages_namespace:
                    request = get_topics_request_cls(
                        peer=source_chat_id,
                        offset_date=None,
                        offset_id=int(offset_id),
                        offset_topic=offset_topic,
                        limit=100,
                        q="",
                    )
                else:
                    request = get_topics_request_cls(
                        channel=source_chat_id,
                        offset_date=None,
                        offset_id=int(offset_id),
                        offset_topic=offset_topic,
                        limit=100,
                        q="",
                    )
                response = await client(request)
                chunk = response.topics or []
                if not chunk:
                    break

                for topic in chunk:
                    topic_id = int(topic.id)
                    topic_title = str(getattr(topic, "title", "") or topic_id)
                    topic_map[topic_id] = {"topic_id": topic_id, "title": topic_title}

                if len(chunk) < 100:
                    break
                last_topic = chunk[-1]
                next_offset_topic = int(getattr(last_topic, "id", 0) or 0)
                next_offset_id = int(getattr(last_topic, "top_message", 0) or 0)

                if next_offset_topic == int(offset_topic) and next_offset_id == int(offset_id):
                    break
                offset_topic = next_offset_topic
                offset_id = next_offset_id
        except Exception as exc:
            self.logger.warning(
                "论坛话题分页拉取失败，降级到按 topic_id 回查: chat_id=%s err=%s",
                source_chat_id,
                exc,
            )

        # 兜底：对已知 topic_id 逐批回查，确保改名后的标题一定能刷新。
        existing_ids = sorted({int(topic_id) for topic_id in (existing_topic_ids or [])})
        if get_topics_by_id_cls is not None:
            for idx in range(0, len(existing_ids), 100):
                topic_ids = existing_ids[idx : idx + 100]
                if not topic_ids:
                    continue
                by_id_chunk = await self._get_topics_by_ids_resilient(
                    request_cls=get_topics_by_id_cls,
                    use_messages_namespace=use_messages_namespace,
                    source_chat_id=source_chat_id,
                    topic_ids=topic_ids,
                )
                for topic in by_id_chunk:
                    topic_id = int(topic.id)
                    topic_title = str(getattr(topic, "title", "") or topic_id)
                    topic_map[topic_id] = {"topic_id": topic_id, "title": topic_title}

        return topic_map

    async def preview_source_group(self, chat_ref: str) -> dict[str, Any]:
        """只读解析来源群与话题清单，不写入任务组或话题表。"""
        chat_id, title, username = await self._resolve_source_group_entity(chat_ref)
        existing_group = await self.db.get_source_group_by_chat_id(chat_id)
        existing_ids: list[int] = []
        if existing_group:
            existing_topics = await self.db.list_topics(int(existing_group["id"]))
            existing_ids = [int(row["topic_id"]) for row in existing_topics]
        topic_map = await self._fetch_forum_topic_map(chat_id, existing_ids)
        topics = [topic_map[key] for key in sorted(topic_map)]
        return {
            "chat_id": chat_id,
            "title": title,
            "username": username or None,
            "existing_group_id": int(existing_group["id"]) if existing_group else None,
            "topics": topics,
        }

    async def sync_topics(self, source_group_id: int) -> list[dict[str, Any]]:
        source_group = await self.db.get_source_group_by_id(source_group_id)
        if not source_group:
            raise ValueError("任务组不存在")

        source_chat_id = int(source_group["chat_id"])
        try:
            source_entity = await self.telegram.resolve_chat(source_chat_id, prefer_user=True)
            source_username = extract_public_username(source_entity)
            await self.db.set_source_group_username(source_group_id, source_username or None)
            source_group["username"] = source_username or None
        except Exception:
            pass
        existing_topics = await self.db.list_topics(source_group_id)
        existing_ids = [int(row["topic_id"]) for row in existing_topics]
        topic_map = await self._fetch_forum_topic_map(source_chat_id, existing_ids)
        await self.db.upsert_topics(source_group_id, list(topic_map.values()))
        return await self.db.list_topics(source_group_id)

    @staticmethod
    def _extract_message_topic_id(message: Any) -> int | None:
        reply_to = getattr(message, "reply_to", None)
        if not reply_to:
            return None
        topic_id = getattr(reply_to, "reply_to_top_id", None)
        if topic_id:
            return int(topic_id)
        if getattr(reply_to, "forum_topic", False):
            fallback = getattr(reply_to, "reply_to_msg_id", None)
            if fallback:
                return int(fallback)
        return None

    async def get_topic_latest_message_id(
        self,
        source_group_id: int,
        topic_id: int,
    ) -> int:
        """获取话题当前最新消息 ID，用于固定回补范围的结束边界。"""
        source_group = await self.db.get_source_group_by_id(source_group_id)
        if not source_group:
            raise ValueError("任务组不存在")
        topic = await self.db.get_topic(source_group_id, topic_id)
        if not topic:
            raise ValueError("话题不存在")
        source_chat_id = int(source_group["chat_id"])

        get_topics_by_id_cls = getattr(functions.messages, "GetForumTopicsByIDRequest", None)
        use_messages_namespace = True
        if get_topics_by_id_cls is None:
            get_topics_by_id_cls = getattr(functions.channels, "GetForumTopicsByIDRequest", None)
            use_messages_namespace = False
        if get_topics_by_id_cls is not None:
            try:
                topic_items = await self._get_topics_by_ids_resilient(
                    request_cls=get_topics_by_id_cls,
                    use_messages_namespace=use_messages_namespace,
                    source_chat_id=source_chat_id,
                    topic_ids=[int(topic_id)],
                )
                for item in topic_items:
                    if int(getattr(item, "id", 0)) != int(topic_id):
                        continue
                    top_message = int(getattr(item, "top_message", 0) or 0)
                    if top_message > 0:
                        return top_message
            except Exception as exc:
                self.logger.warning(
                    "按话题信息读取最新消息失败，改用历史扫描: source_group_id=%s topic_id=%s err=%s",
                    source_group_id,
                    topic_id,
                    exc,
                )

        scanned = 0
        async for message in self.telegram.user_client.iter_messages(
            source_chat_id,
            limit=2000,
        ):
            scanned += 1
            message_id = int(getattr(message, "id", 0) or 0)
            if message_id <= 0:
                continue
            if message_id == int(topic_id) or self._extract_message_topic_id(message) == int(topic_id):
                return message_id
        raise RuntimeError(
            f"无法获取话题最新消息 ID（已扫描 {scanned} 条消息），请确认用户账号已登录且可访问该话题"
        )

    async def list_source_groups(self) -> list[dict[str, Any]]:
        return await self.db.list_source_groups()

    async def delete_source_group(self, source_group_id: int) -> dict[str, int]:
        source_group = await self.db.get_source_group_by_id(source_group_id)
        if not source_group:
            raise ValueError("任务组不存在")
        topics = await self.db.list_topics(source_group_id)
        result = await self.db.delete_source_group(source_group_id)
        for topic in topics:
            avatar_path = self._resolve_avatar_file_path(topic.get("avatar_path"))
            if avatar_path is None or not avatar_path.exists():
                continue
            try:
                await asyncio.to_thread(avatar_path.unlink)
            except FileNotFoundError:
                continue
        return result

    async def list_topics(self, source_group_id: int | None = None) -> list[dict[str, Any]]:
        return await self.db.list_topics(source_group_id)

    async def set_topic_enabled(self, source_group_id: int, topic_id: int, enabled: bool) -> None:
        await self.db.set_topic_enabled(source_group_id, topic_id, enabled)

    async def set_source_group_enabled(self, source_group_id: int, enabled: bool) -> None:
        await self.db.set_source_group_enabled(source_group_id, enabled)

    async def save_topic_avatar(
        self,
        source_group_id: int,
        topic_id: int,
        raw_bytes: bytes,
    ) -> dict[str, Any]:
        topic = await self.db.get_topic(source_group_id, topic_id)
        if not topic:
            raise ValueError("话题不存在")
        if not raw_bytes:
            raise ValueError("头像文件为空")

        try:
            encoded = await asyncio.to_thread(self._normalize_avatar_image, raw_bytes)
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise ValueError("不支持的图片格式（建议 JPG/PNG/WebP）") from exc

        avatar_name = self._topic_avatar_filename(source_group_id, topic_id)
        file_path = self.topic_avatar_dir / avatar_name
        await asyncio.to_thread(file_path.write_bytes, encoded)
        await self.db.set_topic_avatar(source_group_id, topic_id, avatar_name)

        updated_topic = await self.db.get_topic(source_group_id, topic_id)
        if updated_topic is None:
            raise RuntimeError("保存头像后读取话题失败")
        return updated_topic

    async def clear_topic_avatar(self, source_group_id: int, topic_id: int) -> dict[str, Any]:
        topic = await self.db.get_topic(source_group_id, topic_id)
        if not topic:
            raise ValueError("话题不存在")

        old_avatar_path = self._resolve_avatar_file_path(topic.get("avatar_path"))
        await self.db.set_topic_avatar(source_group_id, topic_id, None)
        if old_avatar_path and old_avatar_path.exists():
            try:
                await asyncio.to_thread(old_avatar_path.unlink)
            except FileNotFoundError:
                pass

        updated_topic = await self.db.get_topic(source_group_id, topic_id)
        if updated_topic is None:
            raise RuntimeError("清理头像后读取话题失败")
        return updated_topic

    async def get_topic_avatar_file(self, source_group_id: int, topic_id: int) -> Path | None:
        topic = await self.db.get_topic(source_group_id, topic_id)
        if not topic:
            return None
        avatar_path = self._resolve_avatar_file_path(topic.get("avatar_path"))
        if avatar_path is None or not avatar_path.exists():
            return None
        return avatar_path
