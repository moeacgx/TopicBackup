import asyncio
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

from app import automation_store, folder_sync_store


class RecoveryConflictError(RuntimeError):
    """恢复任务状态冲突（可用于路由返回 409）。"""


class Database:
    def __init__(self, db_path: str):
        self.db_path = Path(db_path)
        self._write_lock = asyncio.Lock()
        self.dissolving: set[int] = set()
        self._topic_locks: dict[tuple[int, int], asyncio.Lock] = {}

    def topic_lock(self, source_group_id: int, topic_id: int) -> asyncio.Lock:
        """按话题复用异步锁，串行化同一话题的绑定、解除与恢复换绑。"""
        key = (int(source_group_id), int(topic_id))
        lock = self._topic_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._topic_locks[key] = lock
        return lock

    async def init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.executescript(
                """
                PRAGMA foreign_keys = ON;

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS source_groups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    username TEXT,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    md5_mutation_override INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS topics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_group_id INTEGER NOT NULL,
                    topic_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    avatar_path TEXT,
                    avatar_updated_at TEXT,
                    auto_username_enabled INTEGER NOT NULL DEFAULT 0,
                    auto_username_pattern TEXT NOT NULL DEFAULT '{字母}{数字}',
                    auto_username_retries INTEGER NOT NULL DEFAULT 3,
                    enabled INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(source_group_id, topic_id),
                    FOREIGN KEY(source_group_id) REFERENCES source_groups(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS channels (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    username TEXT,
                    is_standby INTEGER NOT NULL DEFAULT 0,
                    in_use INTEGER NOT NULL DEFAULT 0,
                    consumed_at TEXT,
                    admin_check_at TEXT,
                    last_seen_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS topic_bindings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_group_id INTEGER NOT NULL,
                    topic_id INTEGER NOT NULL,
                    channel_chat_id INTEGER NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    binding_revision TEXT,
                    bound_at TEXT,
                    restored_at TEXT,
                    failed_at TEXT,
                    previous_channel_chat_id INTEGER,
                    previous_bound_at TEXT,
                    previous_restored_at TEXT,
                    previous_failed_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(source_group_id, topic_id),
                    FOREIGN KEY(source_group_id) REFERENCES source_groups(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS banned_channels (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_group_id INTEGER NOT NULL,
                    topic_id INTEGER NOT NULL,
                    channel_chat_id INTEGER NOT NULL,
                    reason TEXT,
                    detected_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS recovery_queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_group_id INTEGER NOT NULL,
                    topic_id INTEGER NOT NULL,
                    old_channel_chat_id INTEGER NOT NULL,
                    new_channel_chat_id INTEGER,
                    reason TEXT,
                    status TEXT NOT NULL,
                    retry_count INTEGER NOT NULL DEFAULT 0,
                    last_cloned_message_id INTEGER NOT NULL DEFAULT 0,
                    range_mode TEXT NOT NULL DEFAULT 'auto',
                    range_start INTEGER NOT NULL DEFAULT 0,
                    range_end INTEGER,
                    profile_channel_id INTEGER,
                    username_required INTEGER NOT NULL DEFAULT 0,
                    username_result TEXT,
                    last_error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            await self._ensure_column(conn, "recovery_queue", "folder_revision", "TEXT")
            await conn.executescript(folder_sync_store.SCHEMA)
            await conn.executescript(automation_store.SCHEMA)
            await self._ensure_column(conn, "folder_config", "archive_after_add", "INTEGER NOT NULL DEFAULT 0")
            await self._ensure_column(conn, "folder_config", "invalid_folder_id", "INTEGER NOT NULL DEFAULT 0")
            await self._ensure_column(conn, "folder_jobs", "creation_state", "TEXT")
            migrate_bindings = await self._ensure_column(conn, "topic_bindings", "folder_pending_old_id", "INTEGER")
            await self._ensure_column(conn, "channels", "admin_check_at", "TEXT")
            await self._ensure_column(conn, "channels", "username", "TEXT")
            await self._ensure_column(conn, "source_groups", "username", "TEXT")
            await self._ensure_column(conn, "topics", "avatar_path", "TEXT")
            await self._ensure_column(conn, "topics", "avatar_updated_at", "TEXT")
            await self._ensure_column(
                conn,
                "topics",
                "auto_username_enabled",
                "INTEGER NOT NULL DEFAULT 0",
            )
            await self._ensure_column(
                conn,
                "topics",
                "auto_username_pattern",
                "TEXT NOT NULL DEFAULT '{字母}{数字}'",
            )
            await self._ensure_column(
                conn,
                "topics",
                "auto_username_retries",
                "INTEGER NOT NULL DEFAULT 3",
            )
            await self._ensure_column(conn, "topic_bindings", "bound_at", "TEXT")
            await self._ensure_column(conn, "topic_bindings", "binding_revision", "TEXT")
            await self._ensure_column(conn, "topic_bindings", "restored_at", "TEXT")
            await self._ensure_column(conn, "topic_bindings", "failed_at", "TEXT")
            await self._ensure_column(
                conn, "topic_bindings", "previous_channel_chat_id", "INTEGER"
            )
            await self._ensure_column(conn, "topic_bindings", "previous_bound_at", "TEXT")
            await self._ensure_column(
                conn, "topic_bindings", "previous_restored_at", "TEXT"
            )
            await self._ensure_column(
                conn, "topic_bindings", "previous_failed_at", "TEXT"
            )
            await self._ensure_column(conn, "source_groups", "md5_mutation_override", "INTEGER")
            await self._ensure_column(
                conn,
                "recovery_queue",
                "last_cloned_message_id",
                "INTEGER NOT NULL DEFAULT 0",
            )
            await self._ensure_column(
                conn,
                "recovery_queue",
                "range_mode",
                "TEXT NOT NULL DEFAULT 'auto'",
            )
            await self._ensure_column(
                conn,
                "recovery_queue",
                "range_start",
                "INTEGER NOT NULL DEFAULT 0",
            )
            await self._ensure_column(
                conn,
                "recovery_queue",
                "range_end",
                "INTEGER",
            )
            await self._ensure_column(
                conn,
                "recovery_queue",
                "username_required",
                "INTEGER NOT NULL DEFAULT 0",
            )
            await self._ensure_column(conn, "recovery_queue", "username_result", "TEXT")
            if await self._ensure_column(conn, "recovery_queue", "profile_channel_id", "INTEGER"):
                # 旧任务即使在第一条消息失败，也已完成频道资料同步。仅按明确的阶段证据补记。
                await conn.execute(
                    """
                    UPDATE recovery_queue SET profile_channel_id=new_channel_chat_id
                    WHERE new_channel_chat_id<>old_channel_chat_id
                      AND (last_cloned_message_id>0 OR username_result IS NOT NULL
                           OR last_error LIKE '单条克隆失败:%' OR last_error LIKE '相册克隆失败:%')
                    """
                )
            # 升级前已换绑但尚未克隆完成的频道也要排除在初始化之外。
            if migrate_bindings:
                await conn.execute(
                    """
                    UPDATE topic_bindings AS b SET folder_pending_old_id=(
                        SELECT old_channel_chat_id FROM recovery_queue q
                        WHERE q.source_group_id=b.source_group_id AND q.topic_id=b.topic_id
                          AND q.new_channel_chat_id=b.channel_chat_id
                          AND q.old_channel_chat_id<>q.new_channel_chat_id AND q.status<>'done'
                        ORDER BY q.id DESC LIMIT 1
                    ) WHERE restored_at IS NOT NULL
                    """
                )
            await conn.execute(
                """
                UPDATE topic_bindings
                SET binding_revision=lower(hex(randomblob(16)))
                WHERE binding_revision IS NULL OR binding_revision=''
                """
            )
            # 清理历史重复活跃任务，避免后续唯一索引创建失败。
            await conn.execute(
                """
                WITH ranked AS (
                    SELECT
                        id,
                        ROW_NUMBER() OVER (
                            PARTITION BY source_group_id, topic_id
                            ORDER BY
                                CASE status
                                    WHEN 'running' THEN 0
                                    WHEN 'stopping' THEN 1
                                    WHEN 'waiting_standby' THEN 2
                                    WHEN 'pending' THEN 3
                                    ELSE 9
                                END,
                                id DESC
                        ) AS rn
                    FROM recovery_queue
                    WHERE status IN ('pending','running','stopping','waiting_standby')
                )
                DELETE FROM recovery_queue
                WHERE id IN (SELECT id FROM ranked WHERE rn > 1)
                """
            )
            await conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_recovery_active_topic_unique
                ON recovery_queue(source_group_id, topic_id)
                WHERE status IN ('pending','running','stopping','waiting_standby')
                """
            )
            await conn.commit()

    async def _ensure_column(
        self,
        conn: aiosqlite.Connection,
        table: str,
        column: str,
        definition: str,
    ) -> bool:
        cur = await conn.execute(f"PRAGMA table_info({table})")
        rows = await cur.fetchall()
        await cur.close()
        existing_columns = {row[1] for row in rows}
        if column not in existing_columns:
            await conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            return True
        return False

    async def _fetch_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(sql, params)
            rows = await cur.fetchall()
            await cur.close()
            return [dict(row) for row in rows]

    async def _fetch_one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(sql, params)
            row = await cur.fetchone()
            await cur.close()
            return dict(row) if row else None

    async def _execute(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                cur = await conn.execute(sql, params)
                await conn.commit()
                lastrowid = cur.lastrowid
                await cur.close()
                return lastrowid

    async def _executemany(self, sql: str, rows: list[tuple[Any, ...]]) -> None:
        if not rows:
            return
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.executemany(sql, rows)
                await conn.commit()

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    async def save_folder_service(self, mode: str, root: str, token: str, service_id: str) -> None:
        """同时切换任务目标和凭据，远程凭据仅保留一份。"""
        async with self._write_lock, aiosqlite.connect(self.db_path) as conn:
            await conn.execute(
                "UPDATE folder_service SET root=?, token=?, service_id=? WHERE id=1",
                (root, token if mode == "remote" else "", service_id),
            )
            await conn.execute(
                "UPDATE folder_mode SET mode=?, inactive_root=?, inactive_token=? WHERE id=1",
                (mode, root if mode == "builtin" else "", token if mode == "builtin" else ""),
            )
            await conn.commit()

    async def set_setting(self, key: str, value: str) -> None:
        now = self._now()
        await self._execute(
            """
            INSERT INTO settings(key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value=excluded.value,
                updated_at=excluded.updated_at
            """,
            (key, value, now),
        )

    async def get_setting(self, key: str) -> str | None:
        row = await self._fetch_one("SELECT value FROM settings WHERE key=?", (key,))
        return row["value"] if row else None

    async def get_settings_map(self, keys: list[str] | tuple[str, ...]) -> dict[str, str]:
        key_list = [str(key) for key in keys]
        if not key_list:
            return {}
        placeholders = ",".join("?" for _ in key_list)
        rows = await self._fetch_all(
            f"SELECT key, value FROM settings WHERE key IN ({placeholders})",
            tuple(key_list),
        )
        return {str(row["key"]): str(row["value"]) for row in rows}

    async def set_settings(self, values: dict[str, str]) -> None:
        if not values:
            return
        now = self._now()
        rows = [(str(key), str(value), now) for key, value in values.items()]
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.executemany(
                    """
                    INSERT INTO settings(key, value, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value=excluded.value,
                        updated_at=excluded.updated_at
                    """,
                    rows,
                )
                await conn.commit()

    async def add_or_update_source_group(
        self,
        chat_id: int,
        title: str,
        username: str | None = None,
        *,
        username_checked: bool = False,
    ) -> dict[str, Any]:
        now = self._now()
        username_update = (
            "username=excluded.username"
            if username_checked
            else "username=COALESCE(excluded.username, source_groups.username)"
        )
        await self._execute(
            f"""
            INSERT INTO source_groups(chat_id, title, username, enabled, created_at, updated_at)
            VALUES (?, ?, ?, 1, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                title=excluded.title,
                {username_update},
                updated_at=excluded.updated_at
            """,
            (chat_id, title, (username or "").strip().lstrip("@") or None, now, now),
        )
        return await self.get_source_group_by_chat_id(chat_id)

    async def get_source_group_by_chat_id(self, chat_id: int) -> dict[str, Any] | None:
        return await self._fetch_one(
            "SELECT * FROM source_groups WHERE chat_id=?",
            (chat_id,),
        )

    async def get_source_group_by_id(self, source_group_id: int) -> dict[str, Any] | None:
        return await self._fetch_one(
            "SELECT * FROM source_groups WHERE id=?",
            (source_group_id,),
        )

    async def list_source_groups(self) -> list[dict[str, Any]]:
        return await self._fetch_all(
            "SELECT * FROM source_groups ORDER BY id DESC"
        )

    async def set_source_group_enabled(self, source_group_id: int, enabled: bool) -> None:
        await self._execute(
            "UPDATE source_groups SET enabled=?, updated_at=? WHERE id=?",
            (1 if enabled else 0, self._now(), source_group_id),
        )

    async def set_source_group_username(self, source_group_id: int, username: str | None) -> None:
        value = (username or "").strip().lstrip("@") or None
        await self._execute(
            "UPDATE source_groups SET username=?, updated_at=? WHERE id=?",
            (value, self._now(), source_group_id),
        )

    async def set_source_group_md5_override(self, source_group_id: int, override: bool | None) -> None:
        value = None if override is None else (1 if override else 0)
        await self._execute(
            "UPDATE source_groups SET md5_mutation_override=?, updated_at=? WHERE id=?",
            (value, self._now(), source_group_id),
        )

    async def get_source_group_md5_override(self, source_group_id: int) -> bool | None:
        row = await self._fetch_one(
            "SELECT md5_mutation_override FROM source_groups WHERE id=?",
            (source_group_id,),
        )
        if not row:
            return None
        raw = row.get("md5_mutation_override")
        if raw is None:
            return None
        return bool(int(raw))

    async def delete_source_group(self, source_group_id: int) -> dict[str, int]:
        now = self._now()
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.execute("PRAGMA foreign_keys = ON")
                conn.row_factory = aiosqlite.Row

                cur = await conn.execute(
                    "SELECT id FROM source_groups WHERE id=?",
                    (source_group_id,),
                )
                exists = await cur.fetchone()
                await cur.close()
                if not exists:
                    return {
                        "source_groups": 0,
                        "topics": 0,
                        "topic_bindings": 0,
                        "banned_channels": 0,
                        "recovery_queue": 0,
                        "released_channels": 0,
                        "running_jobs": 0,
                    }

                cur = await conn.execute(
                    """
                    SELECT COUNT(1)
                    FROM recovery_queue
                    WHERE source_group_id=? AND status IN ('running','stopping')
                    """,
                    (source_group_id,),
                )
                running_row = await cur.fetchone()
                await cur.close()
                running_count = int((running_row[0] if running_row else 0) or 0)
                if running_count > 0:
                    raise ValueError(f"该任务组存在 {running_count} 个运行中的恢复任务，请先停止后再删除")

                cur = await conn.execute(
                    "SELECT DISTINCT channel_chat_id FROM topic_bindings WHERE source_group_id=?",
                    (source_group_id,),
                )
                bound_rows = await cur.fetchall()
                await cur.close()
                bound_channel_ids = [int(row[0]) for row in bound_rows]

                counts: dict[str, int] = {}
                for table in ("recovery_queue", "banned_channels", "topic_bindings", "topics"):
                    cur = await conn.execute(
                        f"DELETE FROM {table} WHERE source_group_id=?",
                        (source_group_id,),
                    )
                    counts[table] = int(cur.rowcount if cur.rowcount is not None else 0)
                    await cur.close()

                cur = await conn.execute(
                    "DELETE FROM source_groups WHERE id=?",
                    (source_group_id,),
                )
                counts["source_groups"] = int(cur.rowcount if cur.rowcount is not None else 0)
                await cur.close()

                released_channels = 0
                for channel_chat_id in bound_channel_ids:
                    cur = await conn.execute(
                        "SELECT COUNT(1) FROM topic_bindings WHERE channel_chat_id=? AND active=1",
                        (channel_chat_id,),
                    )
                    row = await cur.fetchone()
                    await cur.close()
                    active_count = int((row[0] if row else 0) or 0)
                    if active_count == 0:
                        await conn.execute(
                            "UPDATE channels SET in_use=0, updated_at=? WHERE chat_id=?",
                            (now, channel_chat_id),
                        )
                        released_channels += 1

                await conn.commit()
                return {
                    "source_groups": counts.get("source_groups", 0),
                    "topics": counts.get("topics", 0),
                    "topic_bindings": counts.get("topic_bindings", 0),
                    "banned_channels": counts.get("banned_channels", 0),
                    "recovery_queue": counts.get("recovery_queue", 0),
                    "released_channels": released_channels,
                    "running_jobs": running_count,
                }

    async def upsert_topics(self, source_group_id: int, topics: list[dict[str, Any]]) -> None:
        now = self._now()
        rows = [
            (
                source_group_id,
                topic["topic_id"],
                topic["title"],
                now,
                now,
            )
            for topic in topics
        ]
        await self._executemany(
            """
            INSERT INTO topics(source_group_id, topic_id, title, auto_username_pattern, enabled, created_at, updated_at)
            VALUES (?, ?, ?, '{字母}{数字}', 0, ?, ?)
            ON CONFLICT(source_group_id, topic_id) DO UPDATE SET
                title=excluded.title,
                updated_at=excluded.updated_at
            """,
            rows,
        )

    async def list_topics(self, source_group_id: int | None = None) -> list[dict[str, Any]]:
        if source_group_id is None:
            return await self._fetch_all(
                "SELECT * FROM topics ORDER BY source_group_id ASC, topic_id ASC"
            )
        return await self._fetch_all(
            "SELECT * FROM topics WHERE source_group_id=? ORDER BY topic_id ASC",
            (source_group_id,),
        )

    async def get_topic(self, source_group_id: int, topic_id: int) -> dict[str, Any] | None:
        return await self._fetch_one(
            "SELECT * FROM topics WHERE source_group_id=? AND topic_id=?",
            (source_group_id, topic_id),
        )

    async def set_topic_enabled(self, source_group_id: int, topic_id: int, enabled: bool) -> None:
        await self._execute(
            "UPDATE topics SET enabled=?, updated_at=? WHERE source_group_id=? AND topic_id=?",
            (1 if enabled else 0, self._now(), source_group_id, topic_id),
        )

    async def set_topic_avatar(
        self,
        source_group_id: int,
        topic_id: int,
        avatar_path: str | None,
    ) -> None:
        now = self._now()
        await self._execute(
            """
            UPDATE topics
            SET avatar_path=?, avatar_updated_at=?, updated_at=?
            WHERE source_group_id=? AND topic_id=?
            """,
            (avatar_path, now, now, source_group_id, topic_id),
        )

    async def set_topic_username_rule(
        self,
        source_group_id: int,
        topic_id: int,
        *,
        enabled: bool,
        pattern: str,
        retries: int,
    ) -> dict[str, Any] | None:
        now = self._now()
        await self._execute(
            """
            UPDATE topics
            SET auto_username_enabled=?,
                auto_username_pattern=?,
                auto_username_retries=?,
                updated_at=?
            WHERE source_group_id=? AND topic_id=?
            """,
            (
                1 if enabled else 0,
                str(pattern),
                int(retries),
                now,
                source_group_id,
                topic_id,
            ),
        )
        return await self.get_topic(source_group_id, topic_id)

    async def list_enabled_topics(self, source_group_id: int) -> list[dict[str, Any]]:
        return await self._fetch_all(
            "SELECT * FROM topics WHERE source_group_id=? AND enabled=1 ORDER BY topic_id ASC",
            (source_group_id,),
        )

    async def _check_channel_target(self, conn, chat_id: int) -> None:
        if chat_id in self.dissolving:
            raise RecoveryConflictError("频道正在解散")
        blocked = await (await conn.execute(
            """SELECT 1 FROM channel_jobs WHERE chat_id=? AND step!='done'
               UNION ALL SELECT 1 FROM dissolved_channels WHERE chat_id=?""", (chat_id, chat_id)
        )).fetchone()
        if blocked:
            raise RecoveryConflictError("频道尚未完成交接或已解散")

    async def upsert_binding(
        self,
        source_group_id: int,
        topic_id: int,
        channel_chat_id: int,
        *,
        start_kind: str = "bind",
        started_at: str | None = None,
        standby_queue_id: int | None = None,
        username_required: bool = False,
    ) -> dict[str, Any]:
        now = self._now()
        revision = uuid.uuid4().hex
        kind = "restore" if str(start_kind or "").strip().lower() == "restore" else "bind"
        start_time = str(started_at or now)
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                conn.row_factory = aiosqlite.Row
                await conn.execute("BEGIN IMMEDIATE")
                try:
                    await self._check_channel_target(conn, channel_chat_id)
                    cur = await conn.execute(
                        """
                        SELECT * FROM topic_bindings
                        WHERE source_group_id=? AND topic_id=?
                        LIMIT 1
                        """,
                        (source_group_id, topic_id),
                    )
                    existing_row = await cur.fetchone()
                    await cur.close()
                    existing = dict(existing_row) if existing_row else None

                    if standby_queue_id is not None:
                        # 权限探测期间可能移除备用频道或停止任务，取用、换绑、记录目标必须一起提交。
                        if not existing or not existing["active"]:
                            raise RecoveryConflictError("话题绑定已变更")
                        assignment = await conn.execute(
                            """
                            UPDATE recovery_queue SET new_channel_chat_id=?, username_required=?, updated_at=?
                            WHERE id=? AND status='running' AND new_channel_chat_id IS NULL
                              AND source_group_id=? AND topic_id=? AND old_channel_chat_id=?
                            """,
                            (channel_chat_id, int(username_required), now, standby_queue_id,
                             source_group_id, topic_id, existing["channel_chat_id"]),
                        )
                        if assignment.rowcount != 1:
                            raise RecoveryConflictError("恢复任务已变更")
                    if standby_queue_id is not None or start_kind == "standby":
                        claimed = await conn.execute(
                            """
                            UPDATE channels SET consumed_at=?
                            WHERE chat_id=? AND is_standby=1 AND in_use=0
                              AND NOT EXISTS (SELECT 1 FROM topic_bindings WHERE channel_chat_id=? AND active=1)
                            """,
                            (now, channel_chat_id, channel_chat_id),
                        )
                        if claimed.rowcount != 1:
                            raise RecoveryConflictError("备用频道已移除或已被占用")

                    if existing and int(existing["channel_chat_id"]) == int(channel_chat_id):
                        # 同频道重绑/保存设置/暂停后恢复：只恢复 active，不改写生命周期时间。
                        await conn.execute(
                            """
                            UPDATE topic_bindings
                            SET active=1,
                                binding_revision=?,
                                updated_at=?
                            WHERE id=?
                            """,
                            (revision, now, int(existing["id"])),
                        )
                    elif existing:
                        if kind == "restore":
                            new_bound_at = existing.get("bound_at")
                            new_restored_at = start_time
                        else:
                            new_bound_at = start_time
                            new_restored_at = None
                        await conn.execute(
                            """
                            UPDATE topic_bindings
                            SET channel_chat_id=?,
                                active=1,
                                binding_revision=?,
                                bound_at=?,
                                restored_at=?,
                                failed_at=NULL,
                                previous_channel_chat_id=?,
                                previous_bound_at=?,
                                previous_restored_at=?,
                                previous_failed_at=?,
                                updated_at=?
                            WHERE id=?
                            """,
                            (
                                channel_chat_id,
                                revision,
                                new_bound_at,
                                new_restored_at,
                                existing.get("channel_chat_id"),
                                existing.get("bound_at"),
                                existing.get("restored_at"),
                                existing.get("failed_at"),
                                now,
                                int(existing["id"]),
                            ),
                        )
                    else:
                        new_bound_at = start_time if kind == "bind" else None
                        new_restored_at = start_time if kind == "restore" else None
                        await conn.execute(
                            """
                            INSERT INTO topic_bindings(
                                source_group_id, topic_id, channel_chat_id, active,
                                binding_revision, bound_at, restored_at, failed_at,
                                previous_channel_chat_id, previous_bound_at,
                                previous_restored_at, previous_failed_at,
                                created_at, updated_at
                            )
                            VALUES (?, ?, ?, 1, ?, ?, ?, NULL, NULL, NULL, NULL, NULL, ?, ?)
                            """,
                            (
                                source_group_id,
                                topic_id,
                                channel_chat_id,
                                revision,
                                new_bound_at,
                                new_restored_at,
                                now,
                                now,
                            ),
                        )

                    await conn.execute(
                        """
                        UPDATE channels
                        SET in_use=1, is_standby=0, updated_at=?
                        WHERE chat_id=?
                        """,
                        (now, channel_chat_id),
                    )
                    if not existing or int(existing["channel_chat_id"]) != int(channel_chat_id):
                        # 手动恢复也会先换绑。0 表示首次绑定，完成后无需移除旧频道。
                        pending_old = None
                        if start_kind in ("restore", "manual"):
                            pending_old = existing["channel_chat_id"] if existing else 0
                        await conn.execute(
                            "UPDATE topic_bindings SET folder_pending_old_id=? WHERE source_group_id=? AND topic_id=?",
                            (pending_old, source_group_id, topic_id),
                        )
                        if pending_old is None:
                            await folder_sync_store.enqueue_change(
                                conn, source_group_id, "bind", new_id=channel_chat_id,
                            )
                    out_cur = await conn.execute(
                        "SELECT * FROM topic_bindings WHERE source_group_id=? AND topic_id=?",
                        (source_group_id, topic_id),
                    )
                    out_row = await out_cur.fetchone()
                    await out_cur.close()
                    await conn.commit()
                except Exception:
                    await conn.rollback()
                    raise
        if not out_row:
            raise RuntimeError("绑定保存失败")
        return dict(out_row)

    async def mark_binding_failed(
        self,
        source_group_id: int,
        topic_id: int,
        channel_chat_id: int,
        failed_at: str | None = None,
    ) -> None:
        """只写首次检测到的失效时间；重复巡检不会覆盖已有值。"""
        now = failed_at or self._now()
        revision = uuid.uuid4().hex
        await self._execute(
            """
            UPDATE topic_bindings
            SET failed_at=?,
                binding_revision=?
            WHERE source_group_id=?
              AND topic_id=?
              AND channel_chat_id=?
              AND active=1
              AND failed_at IS NULL
            """,
            (now, revision, source_group_id, topic_id, channel_chat_id),
        )

    async def get_binding(self, source_group_id: int, topic_id: int) -> dict[str, Any] | None:
        return await self._fetch_one(
            "SELECT * FROM topic_bindings WHERE source_group_id=? AND topic_id=?",
            (source_group_id, topic_id),
        )

    async def list_bindings(self, source_group_id: int | None = None) -> list[dict[str, Any]]:
        sql = """
        SELECT
            b.*,
            t.title AS topic_title,
            s.title AS source_title,
            c.title AS channel_title,
            c.username AS channel_username,
            j.id AS job_id, j.publisher_id, j.receiver_id,
            pc.title AS previous_channel_title,
            pc.username AS previous_channel_username
        FROM topic_bindings b
        LEFT JOIN topics t ON t.source_group_id=b.source_group_id AND t.topic_id=b.topic_id
        LEFT JOIN source_groups s ON s.id=b.source_group_id
        LEFT JOIN channels c ON c.chat_id=b.channel_chat_id
        LEFT JOIN channel_jobs j ON j.chat_id=b.channel_chat_id AND j.step='done'
        LEFT JOIN channels pc ON pc.chat_id=b.previous_channel_chat_id
        """
        if source_group_id is None:
            return await self._fetch_all(sql + " ORDER BY b.id DESC")
        return await self._fetch_all(sql + " WHERE b.source_group_id=? ORDER BY b.id DESC", (source_group_id,))

    async def list_active_bindings(self) -> list[dict[str, Any]]:
        return await self._fetch_all(
            """
            SELECT
                b.*,
                t.title AS topic_title,
                t.enabled AS topic_enabled,
                s.chat_id AS source_chat_id,
                s.title AS source_title,
                s.username AS source_username,
                s.enabled AS source_enabled,
                c.title AS channel_title,
                c.username AS channel_username
            FROM topic_bindings b
            JOIN topics t ON t.source_group_id=b.source_group_id AND t.topic_id=b.topic_id
            JOIN source_groups s ON s.id=b.source_group_id
            LEFT JOIN channels c ON c.chat_id=b.channel_chat_id
            WHERE b.active=1
            """
        )

    async def set_binding_active(self, source_group_id: int, topic_id: int, active: bool) -> None:
        await self._execute(
            """
            UPDATE topic_bindings
            SET active=?, binding_revision=?, updated_at=?
            WHERE source_group_id=? AND topic_id=?
            """,
            (
                1 if active else 0,
                uuid.uuid4().hex,
                self._now(),
                source_group_id,
                topic_id,
            ),
        )

    async def unbind_topic(self, source_group_id: int, topic_id: int) -> dict[str, Any] | None:
        now = self._now()
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                conn.row_factory = aiosqlite.Row
                cur = await conn.execute(
                    """
                    SELECT * FROM topic_bindings
                    WHERE source_group_id=? AND topic_id=?
                    LIMIT 1
                    """,
                    (source_group_id, topic_id),
                )
                row = await cur.fetchone()
                await cur.close()
                if not row:
                    return None

                binding_id = int(row["id"])
                channel_chat_id = int(row["channel_chat_id"])
                await conn.execute("DELETE FROM topic_bindings WHERE id=?", (binding_id,))

                active_cur = await conn.execute(
                    "SELECT COUNT(1) AS cnt FROM topic_bindings WHERE channel_chat_id=? AND active=1",
                    (channel_chat_id,),
                )
                active_row = await active_cur.fetchone()
                await active_cur.close()
                remaining_active = int((active_row["cnt"] if active_row else 0) or 0)
                released = remaining_active == 0
                if released:
                    await conn.execute(
                        "UPDATE channels SET in_use=0, updated_at=? WHERE chat_id=?",
                        (now, channel_chat_id),
                    )

                await conn.commit()
                return {
                    "source_group_id": int(row["source_group_id"]),
                    "topic_id": int(row["topic_id"]),
                    "channel_chat_id": channel_chat_id,
                    "released": released,
                }

    async def upsert_channel(
        self,
        chat_id: int,
        title: str,
        is_standby: bool,
        in_use: bool = False,
        consumed: bool = False,
        admin_check_at: str | None = None,
        username: str | None = None,
        username_checked: bool = False,
        pending_standby: bool = False,
    ) -> dict[str, Any]:
        now = self._now()
        consumed_at = now if consumed else None
        username_update = (
            "username=excluded.username"
            if username_checked
            else "username=COALESCE(excluded.username, channels.username)"
        )
        sql = f"""
            INSERT INTO channels(
                chat_id, title, username, is_standby, in_use, consumed_at,
                admin_check_at, last_seen_at, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                title=excluded.title,
                {username_update},
                is_standby=excluded.is_standby,
                in_use=excluded.in_use,
                admin_check_at=COALESCE(excluded.admin_check_at, channels.admin_check_at),
                last_seen_at=excluded.last_seen_at,
                updated_at=excluded.updated_at
            WHERE excluded.is_standby=0 OR NOT EXISTS (
                SELECT 1 FROM topic_bindings WHERE channel_chat_id=excluded.chat_id AND active=1
            )
            """
        params = (
            chat_id, title, (username or "").strip().lstrip("@") or None,
            2 if pending_standby else int(is_standby), int(in_use), consumed_at,
            admin_check_at, now, now, now,
        )
        # 权限探测和 Bot 事件可能晚于解散返回，写入时再次核对频道状态。
        async with self._write_lock, aiosqlite.connect(self.db_path) as conn:
            await self._check_channel_target(conn, chat_id)
            await conn.execute(sql, params)
            await conn.commit()
        return await self.get_channel(chat_id)

    async def get_channel(self, chat_id: int) -> dict[str, Any] | None:
        return await self._fetch_one("SELECT * FROM channels WHERE chat_id=?", (chat_id,))

    async def list_channels(self) -> list[dict[str, Any]]:
        return await self._fetch_all("SELECT * FROM channels ORDER BY id DESC")

    async def list_standby_channels(self, *, include_pending: bool = False) -> list[dict[str, Any]]:
        # 沿用原整数列，0 为非备用、1 为可取用、2 为等待双账号权限核对。
        return await self._fetch_all(
            """
            SELECT * FROM channels WHERE (is_standby=1 OR (? AND is_standby=2)) AND in_use=0
              AND NOT EXISTS (SELECT 1 FROM topic_bindings WHERE channel_chat_id=channels.chat_id AND active=1)
              AND NOT EXISTS (SELECT 1 FROM channel_jobs WHERE chat_id=channels.chat_id AND step!='done')
              AND NOT EXISTS (SELECT 1 FROM dissolved_channels WHERE chat_id=channels.chat_id)
            ORDER BY id ASC
            """,
            (include_pending,),
        )

    async def set_standby_ready(self, chat_id: int, ready: bool) -> None:
        await self._execute(
            """UPDATE channels SET is_standby=?, updated_at=?
               WHERE chat_id=? AND in_use=0 AND is_standby=?
                 AND NOT EXISTS (SELECT 1 FROM topic_bindings WHERE channel_chat_id=? AND active=1)""",
            (1 if ready else 2, self._now(), chat_id, 2 if ready else 1, chat_id),
        )

    async def reset_available_standby_channels(self) -> None:
        await self._execute(
            "UPDATE channels SET is_standby=0, updated_at=? WHERE in_use=0",
            (self._now(),),
        )

    async def delete_channel(self, chat_id: int) -> None:
        await self._execute(
            """DELETE FROM channels WHERE chat_id=?
               AND NOT EXISTS (SELECT 1 FROM topic_bindings WHERE channel_chat_id=? AND active=1)""",
            (chat_id, chat_id),
        )

    async def clear_standby_channels(self) -> None:
        # 清空备用池时同步清理所有未占用频道缓存，避免旧缓存在后续校验中回灌。
        await self._execute("DELETE FROM channels WHERE in_use=0")

    async def mark_channel_last_seen(
        self,
        chat_id: int,
        title: str | None = None,
        username: str | None = None,
        username_checked: bool = False,
    ) -> None:
        now = self._now()
        sets = ["last_seen_at=?", "updated_at=?"]
        params: list[Any] = [now, now]
        if title:
            sets.append("title=?")
            params.append(title)
        normalized_username = (username or "").strip().lstrip("@")
        if username_checked:
            sets.append("username=?")
            params.append(normalized_username or None)
        elif normalized_username:
            sets.append("username=?")
            params.append(normalized_username)
        params.append(chat_id)
        await self._execute(
            f"UPDATE channels SET {', '.join(sets)} WHERE chat_id=?",
            tuple(params),
        )

    async def set_channel_username(self, chat_id: int, username: str | None) -> None:
        normalized = (username or "").strip().lstrip("@") or None
        await self._execute(
            "UPDATE channels SET username=?, updated_at=? WHERE chat_id=?",
            (normalized, self._now(), chat_id),
        )

    async def add_banned_channel(
        self,
        source_group_id: int,
        topic_id: int,
        channel_chat_id: int,
        reason: str,
    ) -> None:
        now = self._now()
        await self.mark_binding_failed(
            source_group_id=source_group_id,
            topic_id=topic_id,
            channel_chat_id=channel_chat_id,
            failed_at=now,
        )
        existing = await self._fetch_all(
            """
            SELECT id
            FROM banned_channels
            WHERE source_group_id=? AND topic_id=? AND channel_chat_id=?
            ORDER BY id DESC
            """,
            (source_group_id, topic_id, channel_chat_id),
        )
        if existing:
            keep_id = int(existing[0]["id"])
            await self._execute(
                """
                UPDATE banned_channels
                SET reason=?
                WHERE id=?
                """,
                (reason, keep_id),
            )
            for row in existing[1:]:
                await self._execute(
                    "DELETE FROM banned_channels WHERE id=?",
                    (int(row["id"]),),
                )
            return

        await self._execute(
            """
            INSERT INTO banned_channels(source_group_id, topic_id, channel_chat_id, reason, detected_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (source_group_id, topic_id, channel_chat_id, reason, now),
        )

    async def list_banned_channels(self) -> list[dict[str, Any]]:
        return await self._fetch_all(
            """
            SELECT
                b.*,
                s.title AS source_title,
                s.username AS source_username,
                t.title AS topic_title,
                c.title AS channel_title,
                c.username AS channel_username
            FROM banned_channels b
            JOIN (
                SELECT source_group_id, topic_id, channel_chat_id, MAX(id) AS latest_id
                FROM banned_channels
                GROUP BY source_group_id, topic_id, channel_chat_id
            ) latest ON latest.latest_id = b.id
            LEFT JOIN source_groups s ON s.id=b.source_group_id
            LEFT JOIN topics t ON t.source_group_id=b.source_group_id AND t.topic_id=b.topic_id
            LEFT JOIN channels c ON c.chat_id=b.channel_chat_id
            ORDER BY b.id DESC
            LIMIT 300
            """
        )

    async def remove_banned_channel(
        self,
        source_group_id: int,
        topic_id: int,
        channel_chat_id: int,
    ) -> int:
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                cur = await conn.execute(
                    """
                    DELETE FROM banned_channels
                    WHERE source_group_id=? AND topic_id=? AND channel_chat_id=?
                    """,
                    (source_group_id, topic_id, channel_chat_id),
                )
                await conn.commit()
                rowcount = cur.rowcount
                await cur.close()
                return int(rowcount if rowcount is not None and rowcount >= 0 else 0)

    async def clear_banned_channels(self) -> int:
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                cur = await conn.execute("DELETE FROM banned_channels")
                await conn.commit()
                rowcount = cur.rowcount
                await cur.close()
                return int(rowcount if rowcount is not None and rowcount >= 0 else 0)

    async def resolve_topic_recovery_state(self, source_group_id: int, topic_id: int) -> dict[str, int]:
        """
        手动重新绑定频道后，清理该话题的旧失效状态，避免后台恢复循环继续干预新绑定频道。
        - 删除该话题封禁记录
        - 删除非运行中的恢复任务
        - 将运行中的恢复任务标记为 stopping，等待安全退出
        """
        now = self._now()
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                banned_cur = await conn.execute(
                    "DELETE FROM banned_channels WHERE source_group_id=? AND topic_id=?",
                    (source_group_id, topic_id),
                )
                banned_deleted = int(
                    banned_cur.rowcount if banned_cur.rowcount is not None and banned_cur.rowcount >= 0 else 0
                )
                await banned_cur.close()

                queue_delete_cur = await conn.execute(
                    """
                    DELETE FROM recovery_queue
                    WHERE source_group_id=? AND topic_id=?
                      AND status NOT IN ('running','stopping')
                    """,
                    (source_group_id, topic_id),
                )
                queue_deleted = int(
                    queue_delete_cur.rowcount
                    if queue_delete_cur.rowcount is not None and queue_delete_cur.rowcount >= 0
                    else 0
                )
                await queue_delete_cur.close()

                queue_stop_cur = await conn.execute(
                    """
                    UPDATE recovery_queue
                    SET status='stopping',
                        last_error='手动绑定频道，已停止旧恢复任务',
                        updated_at=?
                    WHERE source_group_id=? AND topic_id=?
                      AND status='running'
                    """,
                    (now, source_group_id, topic_id),
                )
                running_marked_stopping = int(
                    queue_stop_cur.rowcount
                    if queue_stop_cur.rowcount is not None and queue_stop_cur.rowcount >= 0
                    else 0
                )
                await queue_stop_cur.close()

                await conn.commit()

                return {
                    "banned_deleted": banned_deleted,
                    "queue_deleted": queue_deleted,
                    "running_marked_stopping": running_marked_stopping,
                }

    async def enqueue_recovery_with_status(
        self,
        source_group_id: int,
        topic_id: int,
        old_channel_chat_id: int,
        reason: str,
        *,
        range_mode: str = "auto",
        range_start: int = 0,
        range_end: int | None = None,
        require_active_binding: bool = False,
        expected_binding_revision: str | None = None,
    ) -> tuple[int | None, bool]:
        now = self._now()
        revision = uuid.uuid4().hex

        async def record_failure(queue_id, expected_revision=None):
            if require_active_binding:
                await folder_sync_store.enqueue_change(
                    conn, source_group_id, "invalid", old_id=old_channel_chat_id,
                    expected_revision=expected_revision,
                    event_key=f"invalid:{queue_id}:{old_channel_chat_id}",
                )

        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                conn.row_factory = aiosqlite.Row
                if require_active_binding:
                    binding_cur = await conn.execute(
                        """
                        SELECT channel_chat_id, active, binding_revision
                        FROM topic_bindings
                        WHERE source_group_id=? AND topic_id=?
                        LIMIT 1
                        """,
                        (source_group_id, topic_id),
                    )
                    binding_row = await binding_cur.fetchone()
                    await binding_cur.close()
                    revision_matches = (
                        expected_binding_revision is None
                        or str(
                            (dict(binding_row) if binding_row else {}).get(
                                "binding_revision"
                            )
                            or ""
                        )
                        == str(expected_binding_revision)
                    )
                    if (
                        not binding_row
                        or int(binding_row["active"] or 0) != 1
                        or int(binding_row["channel_chat_id"] or 0)
                        != int(old_channel_chat_id)
                        or not revision_matches
                    ):
                        await conn.commit()
                        return None, False
                existing_cur = await conn.execute(
                    """
                    SELECT id, folder_revision FROM recovery_queue
                    WHERE source_group_id=? AND topic_id=?
                      AND status IN ('pending','running','stopping','waiting_standby')
                    ORDER BY id DESC
                    LIMIT 1
                    """,
                    (source_group_id, topic_id),
                )
                existing = await existing_cur.fetchone()
                await existing_cur.close()
                if existing:
                    await conn.execute(
                        """
                        UPDATE topic_bindings
                        SET failed_at=?, binding_revision=?
                        WHERE source_group_id=?
                          AND topic_id=?
                          AND channel_chat_id=?
                          AND active=1
                          AND failed_at IS NULL
                        """,
                        (
                            now,
                            revision,
                            source_group_id,
                            topic_id,
                            old_channel_chat_id,
                        ),
                    )
                    await record_failure(existing["id"], existing["folder_revision"] or "")
                    await conn.commit()
                    return int(existing["id"]), False

                try:
                    cur = await conn.execute(
                        """
                        INSERT INTO recovery_queue(
                            source_group_id, topic_id, old_channel_chat_id, reason,
                            status, retry_count, last_cloned_message_id,
                            range_mode, range_start, range_end, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, 'pending', 0, 0, ?, ?, ?, ?, ?)
                        """,
                        (
                            source_group_id,
                            topic_id,
                            old_channel_chat_id,
                            reason,
                            range_mode,
                            range_start,
                            range_end,
                            now,
                            now,
                        ),
                    )
                    queue_id = int(cur.lastrowid)
                    await cur.close()
                    await conn.execute(
                        """
                        UPDATE topic_bindings
                        SET failed_at=?, binding_revision=?
                        WHERE source_group_id=?
                          AND topic_id=?
                          AND channel_chat_id=?
                          AND active=1
                          AND failed_at IS NULL
                        """,
                        (
                            now,
                            revision,
                            source_group_id,
                            topic_id,
                            old_channel_chat_id,
                        ),
                    )
                    await record_failure(queue_id)
                    await conn.commit()
                    return queue_id, True
                except aiosqlite.IntegrityError:
                    # 并发场景下唯一索引兜底，返回已存在任务。
                    existing_cur = await conn.execute(
                        """
                        SELECT id, folder_revision FROM recovery_queue
                        WHERE source_group_id=? AND topic_id=?
                          AND status IN ('pending','running','stopping','waiting_standby')
                        ORDER BY id DESC
                        LIMIT 1
                        """,
                        (source_group_id, topic_id),
                    )
                    existing = await existing_cur.fetchone()
                    await existing_cur.close()
                    if existing:
                        await conn.execute(
                            """
                            UPDATE topic_bindings
                            SET failed_at=?, binding_revision=?
                            WHERE source_group_id=?
                              AND topic_id=?
                              AND channel_chat_id=?
                              AND active=1
                              AND failed_at IS NULL
                            """,
                            (
                                now,
                                revision,
                                source_group_id,
                                topic_id,
                                old_channel_chat_id,
                            ),
                        )
                        await record_failure(existing["id"], existing["folder_revision"] or "")
                        await conn.commit()
                        return int(existing["id"]), False
                    raise

    async def enqueue_recovery_if_binding_active(
        self,
        source_group_id: int,
        topic_id: int,
        old_channel_chat_id: int,
        reason: str,
        *,
        expected_binding_revision: str | None = None,
        range_mode: str = "auto",
        range_start: int = 0,
        range_end: int | None = None,
    ) -> tuple[int | None, bool]:
        return await self.enqueue_recovery_with_status(
            source_group_id=source_group_id,
            topic_id=topic_id,
            old_channel_chat_id=old_channel_chat_id,
            reason=reason,
            range_mode=range_mode,
            range_start=range_start,
            range_end=range_end,
            require_active_binding=True,
            expected_binding_revision=expected_binding_revision,
        )

    async def enqueue_recovery(
        self,
        source_group_id: int,
        topic_id: int,
        old_channel_chat_id: int,
        reason: str,
    ) -> int:
        queue_id, _ = await self.enqueue_recovery_with_status(
            source_group_id=source_group_id,
            topic_id=topic_id,
            old_channel_chat_id=old_channel_chat_id,
            reason=reason,
        )
        return queue_id

    async def enqueue_manual_recovery(
        self,
        source_group_id: int,
        topic_id: int,
        channel_chat_id: int,
        reason: str = "手动触发恢复任务",
        *,
        range_mode: str = "auto",
        range_start: int = 0,
        range_end: int | None = None,
    ) -> int:
        now = self._now()
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                conn.row_factory = aiosqlite.Row
                existing_cur = await conn.execute(
                    """
                    SELECT id FROM recovery_queue
                    WHERE source_group_id=? AND topic_id=?
                      AND status IN ('pending','running','stopping','waiting_standby')
                    ORDER BY id DESC
                    LIMIT 1
                    """,
                    (source_group_id, topic_id),
                )
                existing = await existing_cur.fetchone()
                await existing_cur.close()
                if existing:
                    return int(existing["id"])

                try:
                    cur = await conn.execute(
                        """
                        INSERT INTO recovery_queue(
                            source_group_id, topic_id, old_channel_chat_id, new_channel_chat_id, reason,
                            status, retry_count, last_cloned_message_id,
                            range_mode, range_start, range_end, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, 'pending', 0, 0, ?, ?, ?, ?, ?)
                        """,
                        (
                            source_group_id,
                            topic_id,
                            channel_chat_id,
                            channel_chat_id,
                            reason,
                            range_mode,
                            range_start,
                            range_end,
                            now,
                            now,
                        ),
                    )
                    queue_id = int(cur.lastrowid)
                    await cur.close()
                    await conn.commit()
                    return queue_id
                except aiosqlite.IntegrityError:
                    existing_cur = await conn.execute(
                        """
                        SELECT id FROM recovery_queue
                        WHERE source_group_id=? AND topic_id=?
                          AND status IN ('pending','running','stopping','waiting_standby')
                        ORDER BY id DESC
                        LIMIT 1
                        """,
                        (source_group_id, topic_id),
                    )
                    existing = await existing_cur.fetchone()
                    await existing_cur.close()
                    if existing:
                        return int(existing["id"])
                    raise

    async def enqueue_manual_recovery_checked(
        self,
        source_group_id: int,
        topic_id: int,
        channel_chat_id: int,
        reason: str = "手动触发恢复任务",
        *,
        expected_binding_revision: str | None = None,
        range_mode: str = "auto",
        range_start: int = 0,
        range_end: int | None = None,
    ) -> dict[str, Any]:
        """手动恢复入队：核对当前绑定与活跃任务，冲突时不复用旧任务。"""
        now = self._now()
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                conn.row_factory = aiosqlite.Row
                await conn.execute("BEGIN IMMEDIATE")
                try:
                    binding_cur = await conn.execute(
                        """
                        SELECT channel_chat_id, active, binding_revision
                        FROM topic_bindings
                        WHERE source_group_id=? AND topic_id=?
                        LIMIT 1
                        """,
                        (source_group_id, topic_id),
                    )
                    binding_row = await binding_cur.fetchone()
                    await binding_cur.close()
                    if (
                        not binding_row
                        or int(binding_row["active"] or 0) != 1
                        or int(binding_row["channel_chat_id"] or 0)
                        != int(channel_chat_id)
                        or (
                            expected_binding_revision is not None
                            and str(binding_row["binding_revision"] or "")
                            != str(expected_binding_revision)
                        )
                    ):
                        await conn.rollback()
                        return {
                            "created": False,
                            "conflict": "binding_changed",
                            "queue_id": None,
                        }

                    existing_cur = await conn.execute(
                        """
                        SELECT id FROM recovery_queue
                        WHERE source_group_id=? AND topic_id=?
                          AND status IN ('pending','running','stopping','waiting_standby')
                        ORDER BY id DESC
                        LIMIT 1
                        """,
                        (source_group_id, topic_id),
                    )
                    existing = await existing_cur.fetchone()
                    await existing_cur.close()
                    if existing:
                        await conn.rollback()
                        return {
                            "created": False,
                            "conflict": "active_task",
                            "queue_id": int(existing["id"]),
                        }

                    try:
                        insert_cur = await conn.execute(
                            """
                            INSERT INTO recovery_queue(
                                source_group_id, topic_id, old_channel_chat_id, new_channel_chat_id, reason,
                                status, retry_count, last_cloned_message_id,
                                range_mode, range_start, range_end, created_at, updated_at
                            )
                            VALUES (?, ?, ?, ?, ?, 'pending', 0, 0, ?, ?, ?, ?, ?)
                            """,
                            (
                                source_group_id,
                                topic_id,
                                channel_chat_id,
                                channel_chat_id,
                                reason,
                                range_mode,
                                range_start,
                                range_end,
                                now,
                                now,
                            ),
                        )
                        queue_id = int(insert_cur.lastrowid)
                        await insert_cur.close()
                        await conn.commit()
                        return {
                            "created": True,
                            "conflict": "",
                            "queue_id": queue_id,
                        }
                    except aiosqlite.IntegrityError:
                        existing_cur = await conn.execute(
                            """
                            SELECT id FROM recovery_queue
                            WHERE source_group_id=? AND topic_id=?
                              AND status IN ('pending','running','stopping','waiting_standby')
                            ORDER BY id DESC
                            LIMIT 1
                            """,
                            (source_group_id, topic_id),
                        )
                        existing = await existing_cur.fetchone()
                        await existing_cur.close()
                        await conn.rollback()
                        if existing:
                            return {
                                "created": False,
                                "conflict": "active_task",
                                "queue_id": int(existing["id"]),
                            }
                        raise
                except Exception:
                    await conn.rollback()
                    raise

    async def enqueue_backfill_recovery(
        self,
        *,
        source_group_id: int,
        topic_id: int,
        expected_channel_chat_id: int,
        reason: str,
        range_mode: str,
        range_start: int,
        range_end: int,
    ) -> dict[str, Any]:
        """固定范围回补入队：在同一写事务内核对当前绑定与活跃任务。"""
        now = self._now()
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                conn.row_factory = aiosqlite.Row
                await conn.execute("BEGIN IMMEDIATE")
                try:
                    binding_cur = await conn.execute(
                        """
                        SELECT channel_chat_id, active
                        FROM topic_bindings
                        WHERE source_group_id=? AND topic_id=?
                        LIMIT 1
                        """,
                        (source_group_id, topic_id),
                    )
                    binding_row = await binding_cur.fetchone()
                    await binding_cur.close()
                    if (
                        not binding_row
                        or int(binding_row["active"] or 0) != 1
                        or int(binding_row["channel_chat_id"] or 0)
                        != int(expected_channel_chat_id)
                    ):
                        await conn.rollback()
                        return {
                            "created": False,
                            "conflict": "binding_changed",
                            "queue_id": None,
                        }

                    existing_cur = await conn.execute(
                        """
                        SELECT id FROM recovery_queue
                        WHERE source_group_id=? AND topic_id=?
                          AND status IN ('pending','running','stopping','waiting_standby')
                        ORDER BY id DESC
                        LIMIT 1
                        """,
                        (source_group_id, topic_id),
                    )
                    existing = await existing_cur.fetchone()
                    await existing_cur.close()
                    if existing:
                        await conn.rollback()
                        return {
                            "created": False,
                            "conflict": "active_task",
                            "queue_id": int(existing["id"]),
                        }

                    try:
                        insert_cur = await conn.execute(
                            """
                            INSERT INTO recovery_queue(
                                source_group_id, topic_id, old_channel_chat_id, new_channel_chat_id, reason,
                                status, retry_count, last_cloned_message_id,
                                range_mode, range_start, range_end, created_at, updated_at
                            )
                            VALUES (?, ?, ?, ?, ?, 'pending', 0, 0, ?, ?, ?, ?, ?)
                            """,
                            (
                                source_group_id,
                                topic_id,
                                int(expected_channel_chat_id),
                                int(expected_channel_chat_id),
                                reason,
                                range_mode,
                                range_start,
                                range_end,
                                now,
                                now,
                            ),
                        )
                        queue_id = int(insert_cur.lastrowid)
                        await insert_cur.close()
                        await conn.commit()
                        return {
                            "created": True,
                            "conflict": "",
                            "queue_id": queue_id,
                        }
                    except aiosqlite.IntegrityError:
                        existing_cur = await conn.execute(
                            """
                            SELECT id FROM recovery_queue
                            WHERE source_group_id=? AND topic_id=?
                              AND status IN ('pending','running','stopping','waiting_standby')
                            ORDER BY id DESC
                            LIMIT 1
                            """,
                            (source_group_id, topic_id),
                        )
                        existing = await existing_cur.fetchone()
                        await existing_cur.close()
                        await conn.rollback()
                        if existing:
                            return {
                                "created": False,
                                "conflict": "active_task",
                                "queue_id": int(existing["id"]),
                            }
                        raise
                except Exception:
                    await conn.rollback()
                    raise

    async def list_recovery_queue(self) -> list[dict[str, Any]]:
        return await self._fetch_all(
            """
            SELECT
                q.*,
                s.title AS source_title,
                s.username AS source_username,
                t.title AS topic_title,
                old_c.title AS old_channel_title,
                old_c.username AS old_channel_username,
                new_c.title AS new_channel_title,
                new_c.username AS new_channel_username
            FROM recovery_queue q
            LEFT JOIN source_groups s ON s.id=q.source_group_id
            LEFT JOIN topics t ON t.source_group_id=q.source_group_id AND t.topic_id=q.topic_id
            LEFT JOIN channels old_c ON old_c.chat_id=q.old_channel_chat_id
            LEFT JOIN channels new_c ON new_c.chat_id=q.new_channel_chat_id
            ORDER BY q.id DESC
            LIMIT 500
            """
        )

    async def get_active_recovery_task(
        self,
        source_group_id: int,
        topic_id: int,
    ) -> dict[str, Any] | None:
        return await self._fetch_one(
            """
            SELECT * FROM recovery_queue
            WHERE source_group_id=? AND topic_id=?
              AND status IN ('pending','running','stopping','waiting_standby')
            ORDER BY id DESC
            LIMIT 1
            """,
            (source_group_id, topic_id),
        )

    async def get_topic_recovery_impact(
        self,
        source_group_id: int,
        topic_id: int,
    ) -> dict[str, int]:
        row = await self._fetch_one(
            """
            SELECT
                (SELECT COUNT(1) FROM recovery_queue
                 WHERE source_group_id=? AND topic_id=?
                   AND status NOT IN ('running','stopping')) AS queued_tasks,
                (SELECT COUNT(1) FROM recovery_queue
                 WHERE source_group_id=? AND topic_id=?
                   AND status='running') AS running_tasks,
                (SELECT COUNT(1) FROM recovery_queue
                 WHERE source_group_id=? AND topic_id=?
                   AND status='stopping') AS stopping_tasks,
                (SELECT COUNT(1) FROM banned_channels
                 WHERE source_group_id=? AND topic_id=?) AS banned_records
            """,
            (
                source_group_id,
                topic_id,
                source_group_id,
                topic_id,
                source_group_id,
                topic_id,
                source_group_id,
                topic_id,
            ),
        )
        row = row or {}
        return {
            "queued_tasks": int(row.get("queued_tasks") or 0),
            "running_tasks": int(row.get("running_tasks") or 0),
            "stopping_tasks": int(row.get("stopping_tasks") or 0),
            "banned_records": int(row.get("banned_records") or 0),
        }

    async def get_recovery_by_id(self, queue_id: int) -> dict[str, Any] | None:
        return await self._fetch_one(
            """
            SELECT
                q.*,
                s.title AS source_title,
                s.username AS source_username,
                t.title AS topic_title,
                old_c.title AS old_channel_title,
                old_c.username AS old_channel_username,
                new_c.title AS new_channel_title,
                new_c.username AS new_channel_username
            FROM recovery_queue q
            LEFT JOIN source_groups s ON s.id=q.source_group_id
            LEFT JOIN topics t ON t.source_group_id=q.source_group_id AND t.topic_id=q.topic_id
            LEFT JOIN channels old_c ON old_c.chat_id=q.old_channel_chat_id
            LEFT JOIN channels new_c ON new_c.chat_id=q.new_channel_chat_id
            WHERE q.id=?
            """,
            (queue_id,),
        )

    async def requeue_recovery_task(self, queue_id: int, restart: bool = False) -> dict[str, Any] | None:
        # 面板和 Bot 共用该入口。先取话题锁，再和手动换绑按相同顺序取写锁。
        owner = await self._fetch_one(
            "SELECT source_group_id, topic_id FROM recovery_queue WHERE id=?", (queue_id,)
        )
        if not owner:
            return None
        async with self.topic_lock(owner["source_group_id"], owner["topic_id"]):
            return await self._requeue_locked(queue_id, restart)

    async def _requeue_locked(self, queue_id: int, restart: bool) -> dict[str, Any] | None:
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                conn.row_factory = aiosqlite.Row
                await conn.execute("BEGIN IMMEDIATE")
                try:
                    cur = await conn.execute("SELECT * FROM recovery_queue WHERE id=?", (queue_id,))
                    row = await cur.fetchone()
                    await cur.close()
                    if not row:
                        await conn.commit()
                        return None

                    status = str(row["status"] or "")
                    if status in {"running", "stopping"}:
                        raise RuntimeError(
                            f"任务 #{queue_id} 正在执行或停止中，请等待结束后再操作"
                        )
                    if status == "done":
                        raise RuntimeError(f"任务 #{queue_id} 已完成，不能继续执行")

                    if row["old_channel_chat_id"] in self.dissolving:
                        raise RecoveryConflictError("原频道正在解散，请稍后再试")
                    await self._check_channel_target(conn, row["new_channel_chat_id"] or row["old_channel_chat_id"])

                    source_group_id = int(row["source_group_id"])
                    topic_id = int(row["topic_id"])
                    range_mode = str(row["range_mode"] or "auto").strip().lower()
                    raw_range_end = row["range_end"]
                    try:
                        range_end = int(raw_range_end) if raw_range_end not in (None, "", 0, "0") else 0
                    except (TypeError, ValueError):
                        range_end = 0
                    if range_mode in {"all", "range", "from_to_latest"} and range_end > 0:
                        binding_cur = await conn.execute(
                            """
                            SELECT channel_chat_id, active
                            FROM topic_bindings
                            WHERE source_group_id=? AND topic_id=?
                            LIMIT 1
                            """,
                            (source_group_id, topic_id),
                        )
                        binding_row = await binding_cur.fetchone()
                        await binding_cur.close()
                        target_channel = int(
                            row["new_channel_chat_id"]
                            or row["old_channel_chat_id"]
                            or 0
                        )
                        if (
                            not binding_row
                            or int(binding_row["active"] or 0) != 1
                            or int(binding_row["channel_chat_id"] or 0) != target_channel
                        ):
                            raise RecoveryConflictError(
                                "目标频道绑定已变更，该历史回补任务已失效，请刷新后重新创建"
                            )

                    other_cur = await conn.execute(
                        """
                        SELECT id FROM recovery_queue
                        WHERE source_group_id=? AND topic_id=?
                          AND id<>?
                          AND status IN ('pending','running','stopping','waiting_standby')
                        ORDER BY id DESC
                        LIMIT 1
                        """,
                        (source_group_id, topic_id, queue_id),
                    )
                    other_row = await other_cur.fetchone()
                    await other_cur.close()
                    if other_row:
                        raise RecoveryConflictError(
                            f"该话题已有其他恢复任务（#{int(other_row['id'])}），请先继续或删除该任务"
                        )

                    now = self._now()
                    retry_count = 0 if restart else int(row["retry_count"] or 0)
                    last_cloned_message_id = 0 if restart else int(row["last_cloned_message_id"] or 0)
                    action_text = "手动重新执行(从头)" if restart else "手动继续执行(断点)"
                    try:
                        update_cur = await conn.execute(
                            """
                            UPDATE recovery_queue
                            SET status='pending',
                                retry_count=?,
                                last_cloned_message_id=?,
                                last_error=?,
                                updated_at=?
                            WHERE id=? AND status NOT IN ('running','stopping')
                            """,
                            (retry_count, last_cloned_message_id, action_text, now, queue_id),
                        )
                    except aiosqlite.IntegrityError as exc:
                        raise RecoveryConflictError(
                            "该话题已有其他活跃恢复任务，请刷新后重试"
                        ) from exc
                    changed = int(update_cur.rowcount or 0)
                    await update_cur.close()
                    if changed == 0:
                        raise RuntimeError(f"任务 #{queue_id} 状态已变化，请刷新后重试")
                    await conn.commit()
                except Exception:
                    await conn.rollback()
                    raise
        return await self.get_recovery_by_id(queue_id)

    async def stop_recovery_task(self, queue_id: int) -> dict[str, Any] | None:
        row = await self.get_recovery_by_id(queue_id)
        if not row:
            return None

        status = str(row.get("status") or "")
        now = self._now()
        if status in {"pending", "waiting_standby"}:
            await self._execute(
                """
                UPDATE recovery_queue
                SET status='stopped', last_error='手动停止(未执行)', updated_at=?
                WHERE id=?
                """,
                (now, queue_id),
            )
        elif status == "running":
            await self._execute(
                """
                UPDATE recovery_queue
                SET status='stopping', last_error='已请求停止，等待当前步骤结束', updated_at=?
                WHERE id=?
                """,
                (now, queue_id),
            )
        elif status == "stopping":
            await self._execute(
                """
                UPDATE recovery_queue
                SET status='stopped', last_error='已强制停止(可能仍在执行)', updated_at=?
                WHERE id=?
                """,
                (now, queue_id),
            )
        elif status in {"done", "failed", "stopped"}:
            raise RuntimeError(f"任务 #{queue_id} 当前状态为 {status}，无需停止")
        else:
            raise RuntimeError(f"任务 #{queue_id} 状态异常: {status}")

        return await self.get_recovery_by_id(queue_id)

    async def delete_recovery_task(self, queue_id: int) -> bool | None:
        row = await self.get_recovery_by_id(queue_id)
        if not row:
            return None

        status = str(row.get("status") or "")
        if status in {"running", "stopping"}:
            raise RuntimeError(f"任务 #{queue_id} 正在执行/停止中，请先等待停止完成")

        await self._execute("DELETE FROM recovery_queue WHERE id=?", (queue_id,))
        return True

    async def clear_recovery_queue(self, include_running: bool = False) -> dict[str, int]:
        running_count_row = await self._fetch_one(
            "SELECT COUNT(1) AS count FROM recovery_queue WHERE status IN ('running','stopping')"
        )
        running_count = int((running_count_row or {}).get("count") or 0)

        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                if include_running:
                    cur = await conn.execute("DELETE FROM recovery_queue")
                else:
                    cur = await conn.execute(
                        "DELETE FROM recovery_queue WHERE status NOT IN ('running','stopping')"
                    )
                await conn.commit()
                deleted = int(cur.rowcount if cur.rowcount is not None and cur.rowcount >= 0 else 0)
                await cur.close()

        return {
            "deleted": deleted,
            "skipped_running": 0 if include_running else running_count,
        }

    async def count_running_recovery_jobs(self) -> int:
        row = await self._fetch_one(
            "SELECT COUNT(1) AS count FROM recovery_queue WHERE status IN ('running','stopping')"
        )
        return int((row or {}).get("count") or 0)

    async def is_recovery_stop_requested(self, queue_id: int) -> bool:
        row = await self._fetch_one(
            "SELECT status FROM recovery_queue WHERE id=?",
            (queue_id,),
        )
        if not row:
            return True

        status = str(row.get("status") or "")
        return status in {"stopping", "stopped"}

    async def reset_running_recovery_tasks(self) -> int:
        now = self._now()
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                cur = await conn.execute(
                    """
                    UPDATE recovery_queue
                    SET status='pending',
                        last_error='手动重置运行中任务为待执行',
                        updated_at=?
                    WHERE status IN ('running','stopping')
                    """,
                    (now,),
                )
                await conn.commit()
                rowcount = cur.rowcount
                await cur.close()
                return int(rowcount if rowcount is not None and rowcount >= 0 else 0)

    async def claim_next_recovery(self) -> dict[str, Any] | None:
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                conn.row_factory = aiosqlite.Row
                await conn.execute("BEGIN IMMEDIATE")
                cur = await conn.execute(
                    """
                    SELECT q.id
                    FROM recovery_queue q
                    JOIN source_groups s ON s.id = q.source_group_id
                    WHERE q.status IN ('pending','waiting_standby')
                      AND s.enabled = 1
                    ORDER BY (q.new_channel_chat_id IS NULL), q.id ASC
                    LIMIT 1
                    """
                )
                row = await cur.fetchone()
                await cur.close()
                if not row:
                    await conn.commit()
                    return None

                queue_id = int(row["id"])
                now = self._now()
                update_cur = await conn.execute(
                    """
                    UPDATE recovery_queue
                    SET status='running', updated_at=?
                    WHERE id=? AND status IN ('pending','waiting_standby')
                    """,
                    (now, queue_id),
                )
                changed = int(
                    update_cur.rowcount if update_cur.rowcount is not None and update_cur.rowcount >= 0 else 0
                )
                await update_cur.close()
                if changed == 0:
                    await conn.commit()
                    return None

                data_cur = await conn.execute(
                    "SELECT * FROM recovery_queue WHERE id=?",
                    (queue_id,),
                )
                data_row = await data_cur.fetchone()
                await data_cur.close()
                await conn.commit()
                return dict(data_row) if data_row else None

    async def claim_recovery_by_id(self, queue_id: int) -> dict[str, Any] | None:
        async with self._write_lock:
            async with aiosqlite.connect(self.db_path) as conn:
                conn.row_factory = aiosqlite.Row
                await conn.execute("BEGIN IMMEDIATE")
                cur = await conn.execute(
                    "SELECT * FROM recovery_queue WHERE id=?",
                    (queue_id,),
                )
                row = await cur.fetchone()
                await cur.close()
                if not row:
                    await conn.commit()
                    return None

                status = str(row["status"])
                if status not in {"pending", "waiting_standby"}:
                    await conn.commit()
                    return None

                now = self._now()
                update_cur = await conn.execute(
                    """
                    UPDATE recovery_queue
                    SET status='running', updated_at=?
                    WHERE id=? AND status IN ('pending','waiting_standby')
                    """,
                    (now, int(row["id"])),
                )
                changed = int(
                    update_cur.rowcount if update_cur.rowcount is not None and update_cur.rowcount >= 0 else 0
                )
                await update_cur.close()
                if changed == 0:
                    await conn.commit()
                    return None

                data_cur = await conn.execute(
                    "SELECT * FROM recovery_queue WHERE id=?",
                    (int(row["id"]),),
                )
                data_row = await data_cur.fetchone()
                await data_cur.close()
                await conn.commit()
                return dict(data_row) if data_row else None

    async def mark_recovery_assigned_channel(
        self,
        queue_id: int,
        new_channel_chat_id: int,
        *,
        username_required: bool = False,
    ) -> None:
        await self._execute(
            """
            UPDATE recovery_queue
            SET new_channel_chat_id=?,
                username_required=CASE WHEN ? THEN 1 ELSE username_required END,
                updated_at=?
            WHERE id=?
            """,
            (new_channel_chat_id, 1 if username_required else 0, self._now(), queue_id),
        )

    async def mark_recovery_profile_applied(self, queue_id: int, channel_chat_id: int) -> None:
        await self._execute(
            """UPDATE recovery_queue SET profile_channel_id=new_channel_chat_id, updated_at=?
               WHERE id=? AND new_channel_chat_id=?""",
            (self._now(), queue_id, channel_chat_id),
        )

    async def mark_recovery_username_result(
        self,
        queue_id: int,
        username_result: dict[str, Any] | None,
    ) -> None:
        payload = (
            json.dumps(username_result, ensure_ascii=False, default=str)
            if username_result is not None
            else None
        )
        await self._execute(
            """
            UPDATE recovery_queue
            SET username_result=?, updated_at=?
            WHERE id=?
            """,
            (payload, self._now(), queue_id),
        )

    async def update_recovery_progress(self, queue_id: int, last_cloned_message_id: int) -> None:
        await self._execute(
            """
            UPDATE recovery_queue
            SET last_cloned_message_id=?, updated_at=?
            WHERE id=?
            """,
            (last_cloned_message_id, self._now(), queue_id),
        )

    async def mark_recovery_done(
        self,
        queue_id: int,
        new_channel_chat_id: int,
        summary: str = "",
        last_cloned_message_id: int | None = None,
    ) -> str:
        async with self._write_lock, aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            # 最后一次停止检查和提交之间仍可能收到停止请求，只有当前运行目标能发布完成事件。
            changed = await conn.execute(
                """UPDATE recovery_queue SET status='done', last_error=?,
                   last_cloned_message_id=COALESCE(?, last_cloned_message_id), updated_at=?
                   WHERE id=? AND status='running' AND new_channel_chat_id=?""",
                (summary, last_cloned_message_id, self._now(), queue_id, new_channel_chat_id),
            )
            if changed.rowcount != 1:
                raise RuntimeError("任务已手动停止或恢复目标已变更")
            # 完成记录会被立即清理，必须在提交时留下独立任务。新绑定或再次失效优先。
            async with conn.execute(
                """SELECT b.id, b.source_group_id, b.active, b.folder_pending_old_id,
                          q.old_channel_chat_id, q.folder_revision, q.topic_id, t.title
                   FROM recovery_queue q JOIN topic_bindings b USING(source_group_id, topic_id)
                   LEFT JOIN topics t USING(source_group_id, topic_id)
                   WHERE q.id=? AND b.channel_chat_id=q.new_channel_chat_id AND b.failed_at IS NULL""",
                (queue_id,),
            ) as cursor:
                binding = await cursor.fetchone()
            folder_status = "频道绑定已变更、停用或再次失效，已跳过文件夹同步。"
            if binding:
                await conn.execute(
                    "UPDATE topic_bindings SET folder_pending_old_id=NULL WHERE id=?", (binding["id"],),
                )
                if binding["active"]:
                    # 空版本表示入队时没有已确认的目标，不能套用后来保存的配置。
                    folder_status = await folder_sync_store.enqueue_change(
                        conn, binding["source_group_id"], "completed",
                        old_id=binding["folder_pending_old_id"] or binding["old_channel_chat_id"],
                        expected_revision=binding["folder_revision"] or "",
                        topic_title=binding["title"] or f"话题 {binding['topic_id']}",
                        new_id=new_channel_chat_id, event_key=f"completed:{queue_id}",
                    )
            await conn.commit()
            return folder_status

    async def mark_recovery_stopped(
        self,
        queue_id: int,
        summary: str = "",
        last_cloned_message_id: int | None = None,
    ) -> None:
        await self._execute(
            """
            UPDATE recovery_queue
            SET status='stopped',
                last_error=?,
                last_cloned_message_id=COALESCE(?, last_cloned_message_id),
                updated_at=?
            WHERE id=?
            """,
            (
                (summary or "任务已手动停止")[:500],
                last_cloned_message_id,
                self._now(),
                queue_id,
            ),
        )

    async def mark_recovery_failed(
        self,
        queue_id: int,
        retry_count: int,
        error_text: str,
        max_retry: int,
    ) -> None:
        now = self._now()
        if retry_count + 1 < max_retry:
            await self._execute(
                """
                UPDATE recovery_queue
                SET status='pending', retry_count=?, last_error=?, updated_at=?
                WHERE id=?
                """,
                (retry_count + 1, error_text[:500], now, queue_id),
            )
        else:
            await self._execute(
                """
                UPDATE recovery_queue
                SET status='failed', retry_count=?, last_error=?, updated_at=?
                WHERE id=?
                """,
                (retry_count + 1, error_text[:500], now, queue_id),
            )

    async def mark_recovery_waiting_standby(
        self,
        queue_id: int,
        summary: str = "等待备用频道补充后自动继续",
    ) -> None:
        await self._execute(
            """
            UPDATE recovery_queue
            SET status='waiting_standby',
                last_error=?,
                updated_at=?
            WHERE id=? AND status='running'
            """,
            (summary[:500], self._now(), queue_id),
        )

    async def get_binding_by_channel(self, channel_chat_id: int) -> list[dict[str, Any]]:
        return await self._fetch_all(
            "SELECT * FROM topic_bindings WHERE channel_chat_id=? AND active=1",
            (channel_chat_id,),
        )
