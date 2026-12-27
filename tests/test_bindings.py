from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from telethon.tl.types import Channel, ChatPhotoEmpty
from telethon.utils import get_peer_id

from app.db import Database
from app.routers.bindings import BindRequest, bind_topic, preview_bind_topic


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


@pytest.mark.asyncio
async def test_preview_bind_reports_real_channel_and_cleanup_impact(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()
    sg = await db.add_or_update_source_group(chat_id=-10039, title="sg10")
    await db.upsert_topics(sg["id"], [{"topic_id": 211, "title": "topic12"}])
    entity_a = make_channel(1111111011, "频道 A")
    entity_b = make_channel(1111111012, "频道 B")
    chat_a = int(get_peer_id(entity_a))
    chat_b = int(get_peer_id(entity_b))
    await db.upsert_channel(chat_id=chat_a, title="频道 A", is_standby=False, in_use=True)
    await db.upsert_channel(chat_id=chat_b, title="频道 B", is_standby=False, in_use=True)
    await db.upsert_binding(sg["id"], 211, chat_a)

    stopped_id = await db.enqueue_manual_recovery(
        source_group_id=sg["id"],
        topic_id=211,
        channel_chat_id=chat_a,
        reason="stopped",
    )
    await db.stop_recovery_task(stopped_id)
    failed_id = await db.enqueue_manual_recovery(
        source_group_id=sg["id"],
        topic_id=211,
        channel_chat_id=chat_a,
        reason="failed",
    )
    claimed_failed = await db.claim_recovery_by_id(failed_id)
    assert claimed_failed is not None
    await db.mark_recovery_failed(failed_id, retry_count=2, error_text="err", max_retry=3)
    running_id = await db.enqueue_manual_recovery(
        source_group_id=sg["id"],
        topic_id=211,
        channel_chat_id=chat_a,
        reason="running",
    )
    claimed_running = await db.claim_recovery_by_id(running_id)
    assert claimed_running is not None
    await db.add_banned_channel(
        source_group_id=sg["id"],
        topic_id=211,
        channel_chat_id=chat_a,
        reason="失效",
    )
    state = SimpleNamespace(db=db, telegram=FakeTelegram(entity_a))

    same_preview = await preview_bind_topic(
        BindRequest(source_group_id=sg["id"], topic_id=211, channel_ref=str(chat_a)),
        fake_request(state),
    )
    assert same_preview["channel_chat_id"] == chat_a
    assert same_preview["existing_binding"] is True
    assert same_preview["same_target"] is True
    assert same_preview["requires_cleanup"] is False

    state.telegram = FakeTelegram(entity_b)
    changed_preview = await preview_bind_topic(
        BindRequest(source_group_id=sg["id"], topic_id=211, channel_ref=str(chat_b)),
        fake_request(state),
    )
    assert changed_preview["channel_chat_id"] == chat_b
    assert changed_preview["current_channel_chat_id"] == chat_a
    assert changed_preview["existing_binding"] is True
    assert changed_preview["same_target"] is False
    assert changed_preview["requires_cleanup"] is True
    assert changed_preview["impact"] == {
        "queued_tasks": 2,
        "running_tasks": 1,
        "stopping_tasks": 0,
        "banned_records": 1,
    }


@pytest.mark.asyncio
async def test_reactivating_inactive_same_channel_preserves_recovery_state(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()
    sg = await db.add_or_update_source_group(chat_id=-10040, title="sg11")
    await db.upsert_topics(sg["id"], [{"topic_id": 212, "title": "topic13"}])
    entity_a = make_channel(1111111021, "频道 A")
    chat_a = int(get_peer_id(entity_a))
    await db.upsert_channel(chat_id=chat_a, title="频道 A", is_standby=False, in_use=True)
    await db.upsert_binding(sg["id"], 212, chat_a)
    queue_id = await db.enqueue_manual_recovery(
        source_group_id=sg["id"],
        topic_id=212,
        channel_chat_id=chat_a,
        reason="failed-task",
        range_mode="range",
        range_start=101,
        range_end=110,
    )
    await db.claim_recovery_by_id(queue_id)
    await db.update_recovery_progress(queue_id, 105)
    await db.mark_recovery_failed(queue_id, retry_count=2, error_text="err", max_retry=3)
    await db.add_banned_channel(
        source_group_id=sg["id"],
        topic_id=212,
        channel_chat_id=chat_a,
        reason="失效",
    )
    await db.set_binding_active(sg["id"], 212, False)
    state = SimpleNamespace(
        db=db,
        telegram=FakeTelegram(entity_a),
        channel_service=FakeChannelService(),
    )

    preview = await preview_bind_topic(
        BindRequest(source_group_id=sg["id"], topic_id=212, channel_ref=str(chat_a)),
        fake_request(state),
    )
    assert preview["existing_binding"] is True
    assert preview["binding_active"] is False
    assert preview["same_target"] is True
    assert preview["reactivated"] is True
    assert preview["requires_cleanup"] is False

    result = await bind_topic(
        BindRequest(source_group_id=sg["id"], topic_id=212, channel_ref=str(chat_a)),
        fake_request(state),
    )
    assert result["same_target"] is True
    assert result["channel_changed"] is False
    assert result["reactivated"] is True
    assert result["cleanup"] == {
        "banned_deleted": 0,
        "queue_deleted": 0,
        "running_marked_stopping": 0,
    }
    binding = await db.get_binding(sg["id"], 212)
    assert binding is not None
    assert int(binding["active"]) == 1
    task = await db.get_recovery_by_id(queue_id)
    assert task is not None
    assert task["status"] == "failed"
    assert task["last_cloned_message_id"] == 105
    assert len(await db.list_banned_channels()) == 1
