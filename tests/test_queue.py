import pytest

from app.db import Database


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
