from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.db import Database
from app.routers.queue import BackfillRecoveryRequest, create_backfill_recovery


@pytest.mark.asyncio
async def test_recovery_claim_and_retry(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()

    sg = await db.add_or_update_source_group(chat_id=-10030, title="sg")
    await db.upsert_topics(sg["id"], [{"topic_id": 200, "title": "topic"}])

    queue_id = await db.enqueue_recovery(
        source_group_id=sg["id"],
        topic_id=200,
        old_channel_chat_id=-10040,
        reason="fail",
    )

    claimed = await db.claim_next_recovery()
    assert claimed is not None
    assert claimed["id"] == queue_id
    assert claimed["status"] == "running"
    assert claimed["last_cloned_message_id"] == 0

    await db.mark_recovery_failed(queue_id, retry_count=0, error_text="err", max_retry=3)
    row = [x for x in await db.list_recovery_queue() if x["id"] == queue_id][0]
    assert row["status"] == "pending"
    assert row["retry_count"] == 1

    claimed2 = await db.claim_next_recovery()
    assert claimed2 is not None
    await db.mark_recovery_failed(queue_id, retry_count=2, error_text="err2", max_retry=3)
    row2 = [x for x in await db.list_recovery_queue() if x["id"] == queue_id][0]
    assert row2["status"] == "failed"


@pytest.mark.asyncio
async def test_recovery_checkpoint_and_done(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()

    sg = await db.add_or_update_source_group(chat_id=-10031, title="sg2")
    await db.upsert_topics(sg["id"], [{"topic_id": 201, "title": "topic2"}])

    queue_id = await db.enqueue_recovery(
        source_group_id=sg["id"],
        topic_id=201,
        old_channel_chat_id=-10041,
        reason="fail",
    )

    claimed = await db.claim_next_recovery()
    assert claimed is not None

    await db.mark_recovery_assigned_channel(queue_id, -10051)
    await db.update_recovery_progress(queue_id, 12345)
    await db.mark_recovery_done(
        queue_id=queue_id,
        new_channel_chat_id=-10051,
        summary="ok",
        last_cloned_message_id=12345,
    )

    row = [x for x in await db.list_recovery_queue() if x["id"] == queue_id][0]
    assert row["status"] == "done"
    assert row["new_channel_chat_id"] == -10051
    assert row["last_cloned_message_id"] == 12345


@pytest.mark.asyncio
async def test_backfill_range_persists_and_continue_restart_semantics(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()

    sg = await db.add_or_update_source_group(chat_id=-10032, title="sg3")
    await db.upsert_topics(sg["id"], [{"topic_id": 202, "title": "topic3"}])
    await db.upsert_channel(chat_id=-10052, title="channel", is_standby=False, in_use=True)

    queue_id = await db.enqueue_manual_recovery(
        source_group_id=sg["id"],
        topic_id=202,
        channel_chat_id=-10052,
        reason="回补历史消息",
        range_mode="range",
        range_start=1200,
        range_end=1500,
    )
    row = await db.get_recovery_by_id(queue_id)
    assert row["range_mode"] == "range"
    assert row["range_start"] == 1200
    assert row["range_end"] == 1500
    assert row["last_cloned_message_id"] == 0

    claimed = await db.claim_recovery_by_id(queue_id)
    assert claimed is not None
    await db.update_recovery_progress(queue_id, 1300)
    await db.mark_recovery_stopped(queue_id, summary="停止", last_cloned_message_id=1300)

    continued = await db.requeue_recovery_task(queue_id=queue_id, restart=False)
    assert continued["status"] == "pending"
    assert continued["last_cloned_message_id"] == 1300
    assert continued["range_mode"] == "range"
    assert continued["range_start"] == 1200
    assert continued["range_end"] == 1500

    restarted = await db.requeue_recovery_task(queue_id=queue_id, restart=True)
    assert restarted["status"] == "pending"
    assert restarted["last_cloned_message_id"] == 0
    assert restarted["range_mode"] == "range"
    assert restarted["range_start"] == 1200
    assert restarted["range_end"] == 1500

    active = await db.get_active_recovery_task(sg["id"], 202)
    assert active is not None
    assert active["id"] == queue_id


@pytest.mark.asyncio
async def test_enqueue_backfill_atomic_binding_and_active_conflicts(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()

    sg = await db.add_or_update_source_group(chat_id=-10033, title="sg4")
    await db.upsert_topics(sg["id"], [{"topic_id": 203, "title": "topic4"}])
    await db.upsert_channel(chat_id=-10053, title="A", is_standby=False, in_use=True)
    await db.upsert_channel(chat_id=-10063, title="B", is_standby=False, in_use=True)
    await db.upsert_binding(sg["id"], 203, -10053)

    created = await db.enqueue_backfill_recovery(
        source_group_id=sg["id"],
        topic_id=203,
        expected_channel_chat_id=-10053,
        reason="backfill",
        range_mode="range",
        range_start=101,
        range_end=110,
    )
    assert created["created"] is True
    queue_id = int(created["queue_id"])

    duplicate = await db.enqueue_backfill_recovery(
        source_group_id=sg["id"],
        topic_id=203,
        expected_channel_chat_id=-10053,
        reason="backfill-2",
        range_mode="all",
        range_start=0,
        range_end=200,
    )
    assert duplicate == {
        "created": False,
        "conflict": "active_task",
        "queue_id": queue_id,
    }

    await db.upsert_binding(sg["id"], 203, -10063)
    binding_changed = await db.enqueue_backfill_recovery(
        source_group_id=sg["id"],
        topic_id=203,
        expected_channel_chat_id=-10053,
        reason="backfill-3",
        range_mode="range",
        range_start=101,
        range_end=110,
    )
    assert binding_changed["created"] is False
    assert binding_changed["conflict"] == "binding_changed"


class FakeTopicLatestService:
    def __init__(self, db: Database, *, on_lookup=None):
        self.db = db
        self.on_lookup = on_lookup
        self.calls = 0

    async def get_topic_latest_message_id(self, source_group_id: int, topic_id: int) -> int:
        self.calls += 1
        if self.on_lookup is not None:
            await self.on_lookup()
        return 110


def fake_request(state):
    return SimpleNamespace(app=SimpleNamespace(state=state))


@pytest.mark.asyncio
async def test_backfill_endpoint_conflicts_return_409(tmp_path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()
    sg = await db.add_or_update_source_group(chat_id=-10034, title="sg5")
    await db.upsert_topics(
        sg["id"],
        [
            {"topic_id": 204, "title": "topic5"},
            {"topic_id": 205, "title": "topic6"},
        ],
    )
    await db.upsert_channel(chat_id=-10054, title="A", is_standby=False, in_use=True)
    await db.upsert_channel(chat_id=-10064, title="B", is_standby=False, in_use=True)
    await db.upsert_binding(sg["id"], 204, -10054)
    await db.upsert_binding(sg["id"], 205, -10054)

    latest_service = FakeTopicLatestService(db)
    state = SimpleNamespace(db=db, topic_service=latest_service)
    req = fake_request(state)
    payload = BackfillRecoveryRequest(
        source_group_id=sg["id"],
        topic_id=204,
        mode="range",
        start_message_id=101,
        end_message_id=110,
    )
    first = await create_backfill_recovery(payload, req)
    assert first["ok"] is True
    assert first["queue_id"]

    with pytest.raises(HTTPException) as exc_info:
        await create_backfill_recovery(payload, req)
    assert exc_info.value.status_code == 409
    assert f"#{first['queue_id']}" in str(exc_info.value.detail)

    # 查询最新消息期间发生换绑：入队事务会发现绑定变化并拒绝创建。
    async def rebind_during_lookup():
        await db.upsert_binding(sg["id"], 205, -10064)

    state.topic_service = FakeTopicLatestService(db, on_lookup=rebind_during_lookup)
    changed_payload = BackfillRecoveryRequest(
        source_group_id=sg["id"],
        topic_id=205,
        mode="all",
        start_message_id=0,
    )
    with pytest.raises(HTTPException) as exc_info2:
        await create_backfill_recovery(changed_payload, req)
    assert exc_info2.value.status_code == 409
    assert "绑定已变更" in str(exc_info2.value.detail)
    assert await db.get_active_recovery_task(sg["id"], 205) is None
