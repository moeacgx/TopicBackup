from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from telethon.tl.types import Channel, ChatPhotoEmpty
from telethon.utils import get_peer_id

from app.db import Database
from app.services.topic_service import TopicService


class FakeUserClient:
    def __init__(self, topics):
        self.topics = topics
        self.requests = []

    async def __call__(self, request):
        self.requests.append(request)
        return SimpleNamespace(topics=self.topics)


class FakeTelegram:
    def __init__(self, entity, user_client):
        self.entity = entity
        self.user_client = user_client

    async def resolve_chat(self, _chat_ref, prefer_user=True):
        return self.entity


@pytest.mark.asyncio
async def test_preview_source_group_is_read_only(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()
    entity = Channel(
        id=1234567891,
        title="来源群",
        photo=ChatPhotoEmpty(),
        date=datetime.now(timezone.utc),
        megagroup=True,
        broadcast=False,
    )
    chat_id = int(get_peer_id(entity))
    existing = await db.add_or_update_source_group(
        chat_id=chat_id,
        title="旧标题",
        username="old_name",
        username_checked=True,
    )
    user_client = FakeUserClient(
        [
            SimpleNamespace(id=10, title="话题十", top_message=1000),
            SimpleNamespace(id=20, title="话题二十", top_message=2000),
        ]
    )
    service = TopicService(
        db,
        FakeTelegram(entity, user_client),
        str(tmp_path / "avatars"),
    )

    preview = await service.preview_source_group("@example")

    assert preview["chat_id"] == chat_id
    assert preview["title"] == "来源群"
    assert preview["username"] is None
    assert preview["existing_group_id"] == existing["id"]
    assert preview["topics"] == [
        {"topic_id": 10, "title": "话题十"},
        {"topic_id": 20, "title": "话题二十"},
    ]
    # 预览不修改已有任务组，也不写入任何话题。
    saved_groups = await db.list_source_groups()
    assert len(saved_groups) == 1
    assert saved_groups[0]["title"] == "旧标题"
    assert saved_groups[0]["username"] == "old_name"
    assert await db.list_topics(existing["id"]) == []


@pytest.mark.asyncio
async def test_preview_source_group_does_not_create_group(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()
    entity = Channel(
        id=1234567892,
        title="新来源群",
        photo=ChatPhotoEmpty(),
        date=datetime.now(timezone.utc),
        megagroup=True,
        broadcast=False,
    )
    service = TopicService(
        db,
        FakeTelegram(
            entity,
            FakeUserClient([SimpleNamespace(id=30, title="新话题", top_message=3000)]),
        ),
        str(tmp_path / "avatars"),
    )

    preview = await service.preview_source_group("@new_group")

    assert preview["existing_group_id"] is None
    assert preview["topics"] == [{"topic_id": 30, "title": "新话题"}]
    assert await db.list_source_groups() == []
    assert await db.list_topics() == []
