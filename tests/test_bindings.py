from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from telethon.tl.types import Channel, ChatPhotoEmpty
from telethon.utils import get_peer_id

from app.db import Database
from app.routers.bindings import BindRequest, bind_topic


def make_channel(channel_id: int, title: str) -> Channel:
    return Channel(
        id=channel_id,
        title=title,
        photo=ChatPhotoEmpty(),
        date=datetime.now(timezone.utc),
        broadcast=True,
    )


class FakeTelegram:
    def __init__(self, entity: Channel):
        self.entity = entity

    async def resolve_chat(self, _ref, prefer_user=True):
        return self.entity


class FakeChannelService:
    def __init__(self):
        self.profile_calls = []

    async def check_channel_access(self, channel_chat_id: int):
        return True, None

    async def apply_topic_profile(self, **kwargs):
        self.profile_calls.append(kwargs)


def fake_request(state):
    return SimpleNamespace(app=SimpleNamespace(state=state))


@pytest.mark.asyncio
async def test_bind_same_channel_preserves_recovery_state_and_rebind_cleans(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()
    sg = await db.add_or_update_source_group(chat_id=-10035, title="sg6")
    await db.upsert_topics(sg["id"], [{"topic_id": 206, "title": "topic7"}])

    entity_a = make_channel(1111111001, "频道 A")
    entity_b = make_channel(1111111002, "频道 B")
    chat_a = int(get_peer_id(entity_a))
    chat_b = int(get_peer_id(entity_b))
    await db.upsert_channel(chat_id=chat_a, title="频道 A", is_standby=False, in_use=True)
    await db.upsert_binding(sg["id"], 206, chat_a)
    queue_id = await db.enqueue_manual_recovery(
        source_group_id=sg["id"],
        topic_id=206,
        channel_chat_id=chat_a,
        reason="active",
    )
    await db.add_banned_channel(
        source_group_id=sg["id"],
        topic_id=206,
        channel_chat_id=chat_a,
        reason="失效",
    )
    state = SimpleNamespace(
        db=db,
        telegram=FakeTelegram(entity_a),
        channel_service=FakeChannelService(),
    )

    same_result = await bind_topic(
        BindRequest(source_group_id=sg["id"], topic_id=206, channel_ref=str(chat_a)),
        fake_request(state),
    )
    assert same_result["same_target"] is True
    assert same_result["channel_changed"] is False
    assert same_result["cleanup"] == {
        "banned_deleted": 0,
        "queue_deleted": 0,
        "running_marked_stopping": 0,
    }
    active = await db.get_active_recovery_task(sg["id"], 206)
    assert active is not None
    assert active["id"] == queue_id
    assert len(await db.list_banned_channels()) == 1

    state.telegram = FakeTelegram(entity_b)
    changed_result = await bind_topic(
        BindRequest(source_group_id=sg["id"], topic_id=206, channel_ref=str(chat_b)),
        fake_request(state),
    )
    assert changed_result["same_target"] is False
    assert changed_result["channel_changed"] is True
    assert changed_result["cleanup"]["queue_deleted"] == 1
    assert changed_result["cleanup"]["banned_deleted"] == 1
    assert await db.get_active_recovery_task(sg["id"], 206) is None
    assert await db.list_banned_channels() == []
    binding = await db.get_binding(sg["id"], 206)
    assert binding is not None
    assert int(binding["channel_chat_id"]) == chat_b
