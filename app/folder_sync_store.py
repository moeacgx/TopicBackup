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
VALID_BINDINGS = """
WHERE b.source_group_id=? AND b.active=1 AND b.failed_at IS NULL AND b.folder_pending_old_id IS NULL
  AND NOT EXISTS (
      SELECT 1 FROM recovery_queue q
      WHERE q.source_group_id=b.source_group_id AND q.topic_id=b.topic_id
        AND q.new_channel_chat_id=b.channel_chat_id
        AND q.status IN ('pending','running','stopping','waiting_standby')
  )
"""


async def valid_ids(db, group_id):
    rows = await db._fetch_all(
        f"SELECT DISTINCT b.channel_chat_id FROM topic_bindings b {VALID_BINDINGS} ORDER BY b.channel_chat_id",
        (group_id,),
    )
    return [row["channel_chat_id"] for row in rows]


async def valid_channel_titles(db, group_id):
    rows = await db._fetch_all(
        f"""SELECT b.channel_chat_id, group_concat(t.title, '、') AS title FROM topic_bindings b
            LEFT JOIN topics t USING(source_group_id, topic_id) {VALID_BINDINGS}
            GROUP BY b.channel_chat_id ORDER BY b.channel_chat_id""", (group_id,),
    )
    return {row["channel_chat_id"]: row["title"] for row in rows}


async def applicable_changes(db, job, payload):
    """出队和内置写入前按当前绑定核对同一份增量。"""
    add, remove = payload["add"], payload["remove"]
    if job["kind"] == "collect":
        # 重新绑定为有效频道后，跳过尚未执行的失效归集。
        active = await db._fetch_one(
            """SELECT 1 FROM topic_bindings WHERE channel_chat_id=? AND active=1 AND failed_at IS NULL LIMIT 1""",
            (add[0],),
        )
        return ([] if active else add), []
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
    if add and config["archive_after_add"]:
        payload["archive_after_add"] = True
    return payload


INSERT_JOB = """
INSERT INTO folder_jobs(source_group_id, service_id, revision, event_key, kind, folder_id, payload)
VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(event_key) DO NOTHING
"""


async def enqueue_change(conn, group_id, kind, *, old_id=None, new_id=None, event_key=None,
                         expected_revision=None, topic_title=None) -> str:
    """返回本次入队结果供恢复通知展示。文件夹写入由独立队列完成。"""
    try:
        async with conn.execute(
            """SELECT c.*, s.service_id AS current_service FROM folder_config c CROSS JOIN folder_service s
               WHERE c.source_group_id=? AND s.id=1""", (group_id,),
        ) as cursor:
            config = await cursor.fetchone()
        if not config or not config["enabled"]:
            return "任务组未开启文件夹自动同步。"
        if config["service_id"] != config["current_service"]:
            return "同步服务已切换，请重新选择文件夹并预览初始化。"
        if expected_revision is not None and expected_revision != config["revision"]:
            reason = "恢复入队时未启用当前配置" if not expected_revision else "恢复期间同步配置已变更"
            detail = f"{reason}，请在文件夹同步中预览初始化。"
            if kind == "completed" and config["add_completed"]:
                # 恢复记录会被清理。仅保留跳过原因，不生成可重试的写入请求。
                payload = {"account": config["account"], "user_id": config["user_id"], "add": [], "remove": []}
                await conn.execute(
                    """INSERT INTO folder_jobs(source_group_id, service_id, revision, event_key, kind,
                                               folder_id, payload, status, detail)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'skipped', ?) ON CONFLICT(event_key) DO NOTHING""",
                    (group_id, config["service_id"], config["revision"], event_key, kind, config["folder_id"],
                     json.dumps(payload), f"{topic_title} · 频道 {new_id}。{detail}"),
                )
            return detail
        add = [new_id] if new_id and config["add_completed"] else []
        remove = [old_id] if old_id and old_id != new_id and config["remove_invalid"] else []
        if not add and not remove:
            return "文件夹未开启克隆完成后添加。" if new_id else "文件夹未开启失效移除。"
        payload = sync_payload(config, add, remove)
        payload["request_id"] = uuid.uuid4().hex
        async with conn.execute(INSERT_JOB, (
            group_id, config["service_id"], config["revision"], event_key, kind,
            config["folder_id"], json.dumps(payload),
        )) as inserted:
            if not inserted.rowcount:
                return "文件夹同步事件已记录，请查看同步记录。"
            job_id = inserted.lastrowid
        if not add:
            return f"仅提交旧频道移除任务 #{job_id}，未开启自动添加。"
        target = f"文件夹 #{config['folder_id']}" + (" 和固定链接" if config["sync_link"] else "")
        return f"{target}已提交同步任务 #{job_id}，结果请查看同步记录。"
    except aiosqlite.Error:
        logger.exception("文件夹同步任务写入失败，任务组 %s，事件 %s", group_id, kind)
        return "文件夹同步入队失败，请核对同步记录并预览初始化。"
