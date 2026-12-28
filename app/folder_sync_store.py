"""文件夹同步表及与业务状态一起落库的增量任务。"""

import json
import logging
import uuid

import aiosqlite

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS folder_service (
    id INTEGER PRIMARY KEY CHECK(id=1),
    root TEXT NOT NULL,
    token TEXT NOT NULL,
    service_id TEXT NOT NULL
);
INSERT OR IGNORE INTO folder_service VALUES (1, 'http://127.0.0.1:8767', '', lower(hex(randomblob(16))));

CREATE TABLE IF NOT EXISTS folder_config (
    source_group_id INTEGER PRIMARY KEY REFERENCES source_groups(id) ON DELETE CASCADE,
    service_id TEXT NOT NULL,
    revision TEXT NOT NULL,
    account TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    folder_id INTEGER NOT NULL,
    invite_slug TEXT NOT NULL,
    enabled INTEGER NOT NULL,
    remove_invalid INTEGER NOT NULL,
    add_completed INTEGER NOT NULL,
    sync_link INTEGER NOT NULL,
    notify_failure INTEGER NOT NULL
);

-- 保留旧版按四列写入的连接表。内置模式下旧版也不能用远程凭据投递内置任务。
CREATE TABLE IF NOT EXISTS folder_mode (
    id INTEGER PRIMARY KEY CHECK(id=1),
    mode TEXT NOT NULL CHECK(mode IN ('builtin', 'remote')),
    inactive_root TEXT NOT NULL DEFAULT '',
    inactive_token TEXT NOT NULL DEFAULT ''
);
INSERT OR IGNORE INTO folder_mode(id, mode)
SELECT id, CASE WHEN token<>'' OR EXISTS (SELECT 1 FROM folder_config) THEN 'remote'
                ELSE 'builtin' END FROM folder_service;

CREATE TABLE IF NOT EXISTS folder_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_group_id INTEGER NOT NULL REFERENCES source_groups(id) ON DELETE CASCADE,
    service_id TEXT NOT NULL,
    revision TEXT NOT NULL,
    event_key TEXT UNIQUE,
    kind TEXT NOT NULL,
    folder_id INTEGER NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    due INTEGER NOT NULL DEFAULT 0,
    notice_due INTEGER,
    detail TEXT NOT NULL DEFAULT '',
    result TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_folder_jobs_due ON folder_jobs(status, due);
CREATE INDEX IF NOT EXISTS idx_folder_jobs_group ON folder_jobs(source_group_id, id);

-- 记录恢复开始时的目标，避免克隆期间切换文件夹后把旧事件发到新目标。
CREATE TRIGGER IF NOT EXISTS folder_recovery_target AFTER INSERT ON recovery_queue
BEGIN
    UPDATE recovery_queue SET folder_revision=COALESCE((
        SELECT revision FROM folder_config JOIN folder_service USING(service_id)
        WHERE source_group_id=NEW.source_group_id AND enabled=1
    ), '') WHERE id=NEW.id;
END;
"""

# 换绑恢复由绑定标记保护。同频道回补沿用原绑定，也要等当前回补结束才能新增到文件夹。
VALID_CHANNELS = """
SELECT DISTINCT b.channel_chat_id FROM topic_bindings b
WHERE b.source_group_id=? AND b.active=1 AND b.failed_at IS NULL AND b.folder_pending_old_id IS NULL
  AND NOT EXISTS (
      SELECT 1 FROM recovery_queue q
      WHERE q.source_group_id=b.source_group_id AND q.topic_id=b.topic_id
        AND q.new_channel_chat_id=b.channel_chat_id
        AND q.status IN ('pending','running','stopping','waiting_standby')
  )
ORDER BY b.channel_chat_id
"""


async def valid_ids(db, group_id):
    rows = await db._fetch_all(VALID_CHANNELS, (group_id,))
    return [row["channel_chat_id"] for row in rows]


async def applicable_changes(db, job, payload):
    """出队和内置写入前按当前绑定核对同一份增量。"""
    add, remove = payload["add"], payload["remove"]
    if add:
        valid = set(await valid_ids(db, job["source_group_id"]))
        add = [channel for channel in add if channel in valid]
    if remove:
        # 同一频道可能被多个话题或同一文件夹的其他任务组共用。
        bound = await db._fetch_one(
            """SELECT 1 FROM topic_bindings b JOIN folder_config c USING(source_group_id)
               WHERE c.service_id=? AND c.user_id=? AND c.folder_id=? AND c.enabled=1
                 AND b.active=1 AND b.failed_at IS NULL AND b.channel_chat_id=? LIMIT 1""",
            (job["service_id"], payload["user_id"], job["folder_id"], remove[0]),
        )
        if bound:
            remove = []
    return add, remove


def sync_payload(config, add, remove):
    payload = {
        "account": config["account"], "user_id": config["user_id"],
        "add": add, "remove": remove,
    }
    if config["sync_link"]:
        payload["invite_slug"] = config["invite_slug"]
    return payload


INSERT_JOB = """
INSERT INTO folder_jobs(source_group_id, service_id, revision, event_key, kind, folder_id, payload)
VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(event_key) DO NOTHING
"""


async def enqueue_change(conn, group_id, kind, *, old_id=None, new_id=None, event_key=None,
                         expected_revision=None):
    """调用方已在同一事务中核对绑定。同步异常不能把恢复任务退回克隆队列。"""
    try:
        async with conn.execute(
            """SELECT c.* FROM folder_config c JOIN folder_service s USING(service_id)
               WHERE c.source_group_id=? AND c.enabled=1""", (group_id,),
        ) as cursor:
            config = await cursor.fetchone()
        if not config:
            return
        if expected_revision is not None and expected_revision != config["revision"]:
            return
        add = [new_id] if new_id and config["add_completed"] else []
        remove = [old_id] if old_id and old_id != new_id and config["remove_invalid"] else []
        if not add and not remove:
            return
        payload = sync_payload(config, add, remove)
        payload["request_id"] = uuid.uuid4().hex
        await conn.execute(INSERT_JOB, (
            group_id, config["service_id"], config["revision"], event_key, kind,
            config["folder_id"], json.dumps(payload),
        ))
    except aiosqlite.Error:
        logger.exception("文件夹同步任务写入失败，任务组 %s，事件 %s", group_id, kind)
