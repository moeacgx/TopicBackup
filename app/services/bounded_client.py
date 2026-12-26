"""Bound the primary sender's reconnect lifecycle in Telethon 1.41.2."""

import asyncio
import logging

from telethon import TelegramClient
from telethon.errors import InvalidBufferError

logger = logging.getLogger(__name__)


class BoundedClient(TelegramClient):
    connect_timeout = 30
    reconnect_sleep = staticmethod(asyncio.sleep)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._opening = asyncio.Lock()
        self._opening_task = None
        self._closing = False
        self._retry = None
        self._probe = None
        self._failures = 0
        self._next_open = 0.0
        self.reconnects = 0
        self.last_failure = 'none'
        # 1.41.2's default _start_reconnect drops the task handle. Keep it
        # so disconnect cannot race a sleeping retry and resurrect a sender.
        self._sender._start_reconnect = self._schedule_reconnect

    def _schedule_reconnect(self, error):
        sender = self._sender
        if self._closing or not sender.is_connected() or sender._reconnecting:
            return
        self.reconnects += 1
        self._failures = min(6, self._failures + 1)
        self.last_failure = type(error).__name__ if error else 'keepalive'
        if isinstance(error, InvalidBufferError) and error.code in (400, 403, 404, 429, 500):
            self.last_failure += f'_{error.code}'
        sender._reconnecting = True
        self._retry = asyncio.create_task(self._retry_connection(error))

    async def _retry_connection(self, error):
        try:
            await self.reconnect_sleep(min(30, 2 ** (self._failures - 1)))
            if not self._closing and self._sender.is_connected():
                await self._sender._reconnect(error)
        finally:
            if self._retry is asyncio.current_task():
                self._retry = None
                self._sender._reconnecting = False

    async def _handle_auto_reconnect(self):
        # Telethon requeues unacknowledged requests itself. Never enqueue a
        # second get_me while the previous request is still awaiting a reply.
        if self._closing or self._probe is not None or not self.is_connected():
            return
        self._probe = asyncio.current_task()
        try:
            await self.get_me()
            self._failures = 0
        except Exception as exc:
            self.last_failure = type(exc).__name__
            logger.warning('Reconnect probe failed: %s', self.last_failure)
        finally:
            self._probe = None

    async def connect(self):
        # Telethon may reconnect recursively during a DC migration.
        if self._opening_task is asyncio.current_task():
            self._closing = False
            return await super().connect()
        async with self._opening:
            if self.is_connected():
                return
            if self.loop.time() < self._next_open:
                raise ConnectionError('Telegram reconnect cooldown')
            self._closing = False
            self._opening_task = asyncio.current_task()
            try:
                async with asyncio.timeout(self.connect_timeout):
                    await super().connect()
                self._failures = 0
            except (Exception, asyncio.CancelledError) as exc:
                self._next_open = self.loop.time() + 30
                if self.last_failure == 'none':
                    self.last_failure = type(exc).__name__
                # Initialization hasn't finished. Do not persist empty update
                # state over the session's last known checkpoint.
                await self._disconnect()
                if isinstance(exc, asyncio.CancelledError) and not asyncio.current_task().cancelling():
                    raise ConnectionError('Telegram cancelled initialization') from exc
                raise
            finally:
                self._opening_task = None

    async def _disconnect(self):
        self._closing = True
        tasks = [t for t in (self._retry, self._probe) if t and t is not asyncio.current_task()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._sender._reconnecting = False
        try:
            await super()._disconnect()
        finally:
            # Sender._disconnect only clears _pending_state, not unsent or
            # requeued states. These must never replay on a later connect.
            queue = self._sender._send_queue._deque
            while queue:
                queue.popleft().future.cancel()

    def counters(self):
        return dict(ready=self.is_connected() and not self._opening.locked() and not self._sender._reconnecting,
                    authorized=self._authorized is True,
                    reconnects=self.reconnects, probe=int(self._probe is not None),
                    pending=len(self._sender._pending_state), queued=len(self._sender._send_queue._deque),
                    failure=self.last_failure)
