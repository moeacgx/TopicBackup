"""账号、每日创建进度和已解散频道。旧会话继续使用固定的首个发布号。"""

import json
import uuid

import aiosqlite


PRIMARY = 1
SCHEMA = """
CREATE TABLE IF NOT EXISTS telegram_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL CHECK(role IN ('publish','create','receive')),
    name TEXT NOT NULL UNIQUE,
    session_name TEXT NOT NULL UNIQUE,
    user_id INTEGER UNIQUE,
    enabled INTEGER NOT NULL DEFAULT 1,
    public_limit INTEGER NOT NULL DEFAULT 10,
    public_count INTEGER,
    private_count INTEGER,
    checked_at TEXT,
    factor_cipher BLOB,
    factor_state TEXT NOT NULL DEFAULT 'empty'
);
INSERT OR IGNORE INTO telegram_accounts(id, role, name, session_name)
    VALUES (1, 'publish', '原发布号', 'user');
CREATE TABLE IF NOT EXISTS channel_schedule (
    id INTEGER PRIMARY KEY CHECK(id=1),
    enabled INTEGER NOT NULL DEFAULT 0,
    daily_time TEXT NOT NULL DEFAULT '09:00',
    publisher_id INTEGER NOT NULL REFERENCES telegram_accounts(id)
);
INSERT OR IGNORE INTO channel_schedule(id,publisher_id) VALUES (1,1);
CREATE TABLE IF NOT EXISTS channel_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL,
    creator_id INTEGER NOT NULL REFERENCES telegram_accounts(id),
    publisher_id INTEGER NOT NULL REFERENCES telegram_accounts(id),
    receiver_id INTEGER REFERENCES telegram_accounts(id),
    title TEXT NOT NULL,
    chat_id INTEGER UNIQUE,
    step TEXT NOT NULL DEFAULT 'queued',
    problem TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    retry_at INTEGER,
    updated_at TEXT NOT NULL,
    UNIQUE(day,creator_id)
);
CREATE TABLE IF NOT EXISTS dissolved_channels (
    chat_id INTEGER PRIMARY KEY,
    receiver_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    was_public INTEGER NOT NULL,
    deleted_at TEXT NOT NULL
);
"""


class AutomationStore:
    def __init__(self, db):
        self.db = db

    async def accounts(self):
        return await self.db._fetch_all(
            """SELECT id, role, name, user_id, enabled, public_limit, public_count, private_count,
                      checked_at, factor_state, session_name
               FROM telegram_accounts ORDER BY id"""
        )

    async def account(self, account_id):
        row = await self.db._fetch_one(
            "SELECT * FROM telegram_accounts WHERE id=?", (account_id,)
        )
        if not row:
            raise ValueError("账号不存在")
        return row

    async def add_account(self, name, role, enabled, public_limit):
        return await self.db._execute(
            """INSERT INTO telegram_accounts(name,role,enabled,public_limit,session_name)
               VALUES(?,?,?,?,?)""",
            (name, role, enabled, public_limit, 'account_' + uuid.uuid4().hex),
        )

    async def edit_account(self, account_id, name, enabled, public_limit):
        await self.db._execute(
            "UPDATE telegram_accounts SET name=?, enabled=?, public_limit=? WHERE id=?",
            (name, enabled, public_limit, account_id),
        )

    async def identify(self, account_id, user_id):
        # 旧主会话仍支持换号。一旦分配了频道，重新登录必须是原来的发布者。
        async with self.db._write_lock, aiosqlite.connect(self.db.db_path) as conn:
            try:
                result = await conn.execute(
                    """UPDATE telegram_accounts SET user_id=?, factor_cipher=NULL, factor_state='empty',
                              public_count=NULL, private_count=NULL, checked_at=NULL
                       WHERE id=? AND user_id IS NOT ? AND (user_id IS NULL OR (
                           id=1 AND NOT EXISTS (
                               SELECT 1 FROM channel_jobs j LEFT JOIN dissolved_channels d ON d.chat_id=j.chat_id
                               WHERE j.publisher_id=1 AND j.step!='skipped' AND d.chat_id IS NULL
                           )
                       ))""",
                    (user_id, account_id, user_id),
                )
            except aiosqlite.IntegrityError as exc:
                raise ValueError("这个 Telegram 账号已经在其他账号位登录") from exc
            if result.rowcount == 0:
                row = await (await conn.execute(
                    "SELECT user_id FROM telegram_accounts WHERE id=?", (account_id,)
                )).fetchone()
                if not row or row[0] != user_id:
                    raise ValueError("登录账号与原账号不一致，请使用原账号重新登录")
            await conn.commit()

    async def set_factor(self, account_id, user_id, cipher, state):
        await self.db._execute(
            """UPDATE telegram_accounts SET factor_cipher=?, factor_state=?
               WHERE id=? AND user_id IS ?""",
            (cipher, state, account_id, user_id),
        )

    async def counts(self, account_id, public, private=None):
        await self.db._execute(
            """UPDATE telegram_accounts SET public_count=?, private_count=COALESCE(?,private_count),
                      checked_at=? WHERE id=?""",
            (public, private, self.db._now(), account_id),
        )

    async def record_publication(self, account_id, public_count):
        await self.db._execute(
            """UPDATE telegram_accounts SET public_count=?, private_count=MAX(private_count-1,0),
                      checked_at=? WHERE id=?""", (public_count, self.db._now(), account_id)
        )

    async def schedule(self):
        return await self.db._fetch_one("SELECT * FROM channel_schedule WHERE id=1")

    async def set_schedule(self, enabled, daily_time, publisher_id):
        await self.db._execute(
            "UPDATE channel_schedule SET enabled=?,daily_time=?,publisher_id=? WHERE id=1",
            (enabled, daily_time, publisher_id),
        )

    async def schedule_day(self, day, publisher_id):
        # 一次写入当天全部名额。重启、手动执行和定时触发共用同一个唯一约束。
        await self.db._execute(
            """INSERT OR IGNORE INTO channel_jobs(day,creator_id,publisher_id,title,updated_at)
               SELECT ?,id,?,'私密备用 · ' || ? || ' · ' || lower(hex(randomblob(6))),?
               FROM telegram_accounts WHERE role='create' AND enabled=1
                 AND NOT EXISTS (SELECT 1 FROM channel_jobs WHERE day=?)""",
            (day, publisher_id, day.replace('-', ''), self.db._now(), day),
        )

    async def skip_expired(self, day):
        # 跨天只继续已发出创建请求的任务，避免把停机期间的名额集中到今天。
        await self.db._execute(
            """UPDATE channel_jobs SET step='skipped',problem='',retry_at=NULL,
                      detail='当日未开始创建，已跳过',updated_at=?
               WHERE day<? AND step='queued'""", (self.db._now(), day)
        )

    async def jobs(self, day):
        return await self.db._fetch_all(
            """SELECT j.*, c.title AS current_title, c.is_standby, c.in_use, d.deleted_at
               FROM channel_jobs j LEFT JOIN channels c ON c.chat_id=j.chat_id
               LEFT JOIN dissolved_channels d ON d.chat_id=j.chat_id
               WHERE j.day=? OR j.step NOT IN ('done','skipped')
                  OR j.id IN (SELECT id FROM channel_jobs ORDER BY id DESC LIMIT 50)
               ORDER BY j.day DESC,j.id""", (day,)
        )

    async def runnable_jobs(self, now):
        return await self.db._fetch_all(
            """SELECT id FROM channel_jobs WHERE step NOT IN ('done','skipped')
                  AND (problem='' OR retry_at<=?) ORDER BY day DESC,id""", (now,)
        )

    async def job(self, job_id):
        row = await self.db._fetch_one("SELECT * FROM channel_jobs WHERE id=?", (job_id,))
        if not row:
            raise ValueError("找不到这条交接任务")
        return row

    async def save_job(self, job, step, *, problem='', detail='', retry_at=None):
        job.update(step=step, problem=problem, detail=detail, retry_at=retry_at, updated_at=self.db._now())
        await self.db._execute(
            """UPDATE channel_jobs SET receiver_id=?,chat_id=?,step=?,problem=?,detail=?,retry_at=?,
                      updated_at=? WHERE id=?""",
            (job['receiver_id'], job['chat_id'], step, problem, detail, retry_at, job['updated_at'], job['id']),
        )

    async def complete(self, job):
        now = self.db._now()
        async with self.db._write_lock, aiosqlite.connect(self.db.db_path) as conn:
            # Bot 加入时可能已经收到候选事件。交接完成与入池必须一起提交。
            saved = await conn.execute(
                """INSERT INTO channels(chat_id,title,is_standby,in_use,admin_check_at,last_seen_at,created_at,updated_at)
                   VALUES (?,?,1,0,?,?,?,?)
                   ON CONFLICT(chat_id) DO UPDATE SET is_standby=1,admin_check_at=excluded.admin_check_at,
                       updated_at=excluded.updated_at WHERE channels.in_use=0""",
                (job['chat_id'], job['title'], now, now, now, now),
            )
            if not saved.rowcount:
                raise ValueError("频道正在使用，无法放入备用池")
            await conn.execute(
                """UPDATE channel_jobs SET step='done',problem='',detail='',retry_at=NULL,updated_at=?
                   WHERE id=?""", (now, job['id'])
            )
            await conn.commit()

    async def managed_channels(self):
        return await self.db._fetch_all(
            """SELECT id,chat_id,receiver_id,publisher_id,step,title FROM channel_jobs
               WHERE chat_id IS NOT NULL AND chat_id NOT IN (SELECT chat_id FROM dissolved_channels)"""
        )

    async def dissolved(self, chat_id):
        return await self.db._fetch_one("SELECT 1 FROM dissolved_channels WHERE chat_id=?", (chat_id,))

    async def cleanup_history(self):
        rows = await self.db._fetch_all(
            """WITH bans AS (
                   SELECT channel_chat_id AS chat_id, MAX(id) AS latest FROM banned_channels GROUP BY channel_chat_id
               ), known AS (
                   SELECT chat_id FROM channel_jobs WHERE chat_id IS NOT NULL
                   UNION SELECT chat_id FROM bans
                   UNION SELECT chat_id FROM dissolved_channels
                   UNION SELECT chat_id FROM channels WHERE is_standby!=0
               )
               SELECT k.chat_id, COALESCE(d.title,c.title,j.title) AS title, c.username, c.is_standby,
                      COALESCE(d.receiver_id,j.receiver_id) AS receiver_id, j.publisher_id,j.step,
                      b.reason AS history,d.deleted_at,d.was_public
               FROM known k LEFT JOIN channels c USING(chat_id) LEFT JOIN channel_jobs j USING(chat_id)
               LEFT JOIN bans USING(chat_id) LEFT JOIN banned_channels b ON b.id=bans.latest
               LEFT JOIN dissolved_channels d ON d.chat_id=k.chat_id"""
        )
        return {row['chat_id']: row for row in rows}

    async def occupied(self, chat_id=None):
        # 暂停的绑定仍保留目标。旧频道换绑后可能残留 in_use，以实际绑定和任务为准。
        sql = """WITH active AS (
                     SELECT old_channel_chat_id,new_channel_chat_id FROM recovery_queue
                     WHERE status IN ('pending','running','stopping','waiting_standby')
                 ), occupied AS (
                     SELECT channel_chat_id AS chat_id,'bound' AS reason FROM topic_bindings
                     UNION ALL SELECT old_channel_chat_id,'busy' FROM active
                     UNION ALL SELECT new_channel_chat_id,'busy' FROM active
                     UNION ALL SELECT chat_id,'finishing' FROM channel_jobs WHERE step!='done'
                 ) SELECT * FROM occupied WHERE chat_id IS NOT NULL"""
        if chat_id is not None:
            sql += " AND chat_id=?"
        rows = await self.db._fetch_all(sql, (chat_id,) if chat_id is not None else ())
        reasons = {row['chat_id']: row['reason'] for row in rows}
        folders = await self.db._fetch_all(
            "SELECT payload FROM folder_jobs WHERE status IN ('pending','running','retry','deferred')"
        )
        for row in folders:
            payload = json.loads(row['payload'])
            for key in (*payload.get('add', []), *payload.get('remove', []), *payload.get('chats', [])):
                reasons[int(key)] = 'busy'
        return reasons

    async def finish_delete(self, chat_id, receiver_id, title, was_public):
        now = self.db._now()
        async with self.db._write_lock, aiosqlite.connect(self.db.db_path) as conn:
            await conn.execute(
                """INSERT INTO dissolved_channels(chat_id,receiver_id,title,was_public,deleted_at)
                   VALUES (?,?,?,?,?)""", (chat_id, receiver_id, title, was_public, now)
            )
            await conn.execute("DELETE FROM channels WHERE chat_id=?", (chat_id,))
            await conn.execute(
                """UPDATE telegram_accounts SET public_count=MAX(public_count-?,0),
                          private_count=MAX(private_count-?,0),checked_at=? WHERE id=?""",
                (int(was_public), int(not was_public), now, receiver_id),
            )
            await conn.commit()
