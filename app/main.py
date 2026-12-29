import asyncio
import logging
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import get_settings
from app.db import Database
from app.routers import automation, folder_sync
from app.routers import auth, bindings, channels, dashboard, panel_auth, queue, settings, source_groups, topics, update
from app.services.app_restart_service import AppRestartService
from app.services.bot_admin_registry import BotAdminRegistry
from app.services.bot_admin_service import BotAdminService
from app.services.panel_auth_service import PanelAuthService
from app.services.channel_automation import ChannelAutomation
from app.services.channel_cleanup import ChannelCleanup
from app.services.channel_owners import ChannelOwners
from app.services.channel_service import ChannelService
from app.services.clone_settings_service import CloneSettingsService
from app.services.clone_service import CloneService
from app.services.folder_sync_service import FolderSyncService
from app.services.folder_sync_worker import FolderSyncWorker
from app.services.listener_service import ListenerService
from app.services.monitor_service import MonitorService
from app.services.notification_settings_service import NotificationSettingsService
from app.services.bot_channel_sync_service import BotChannelSyncService
from app.services.recovery_worker import RecoveryWorker
from app.services.telegram_accounts import TelegramAccounts
from app.services.telegram_manager import TelegramManager
from app.services.topic_service import TopicService
from app.services.update_service import UpdateService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

def _resolve_app_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings_obj = get_settings()

    db = Database(settings_obj.database_path)
    await db.init()

    notification_settings_service = NotificationSettingsService(db, settings_obj)
    await notification_settings_service.load()
    telegram = TelegramManager(
        settings_obj,
        notification_settings=notification_settings_service,
    )

    accounts = TelegramAccounts(db, telegram)
    await accounts.load()
    owners = ChannelOwners(accounts)
    topic_service = TopicService(db, telegram, settings_obj.topic_avatar_dir)
    channel_service = ChannelService(db, telegram, owners=owners)
    channel_automation = ChannelAutomation(accounts, owners, channel_service)
    bot_channel_sync_service = BotChannelSyncService(db, settings_obj, accounts=accounts)
    clone_settings_service = CloneSettingsService(db)
    clone_service = CloneService(
        telegram,
        db,
        clone_settings_service,
        download_temp_dir=settings_obj.clone_download_temp_dir,
        accounts=accounts,
    )
    await clone_service.refresh_runtime_limits()
    listener_service = ListenerService(db, telegram, clone_service)
    monitor_service = MonitorService(db, telegram, channel_service, settings_obj.monitor_interval_seconds)
    operation_guard = asyncio.Lock()
    recovery_worker = RecoveryWorker(
        db,
        telegram,
        clone_service,
        channel_service,
        settings_obj,
        operation_guard=operation_guard,
    )
    restart_service = AppRestartService()
    update_service = UpdateService(
        db,
        settings_obj,
        telegram,
        restart_service,
        operation_guard=operation_guard,
    )
    panel_auth_service = PanelAuthService(settings_obj)
    bot_admin_registry = BotAdminRegistry(db, settings_obj)
    await bot_admin_registry.load()
    bot_admin_service = BotAdminService(
        db=db,
        settings=settings_obj,
        telegram=telegram,
        topic_service=topic_service,
        clone_settings_service=clone_settings_service,
        recovery_worker=recovery_worker,
        update_service=update_service,
        admin_registry=bot_admin_registry,
    )

    app_root = _resolve_app_root()
    templates = Jinja2Templates(directory=str(app_root / "app" / "templates"))

    app.state.settings = settings_obj
    app.state.db = db
    app.state.folder_sync = FolderSyncService(db, telegram)
    app.state.folder_worker = FolderSyncWorker(app.state.folder_sync, telegram)
    app.state.telegram = telegram
    app.state.accounts = accounts
    app.state.automation = channel_automation
    app.state.channel_cleanup = ChannelCleanup(accounts, owners, channel_service)
    app.state.notification_settings = notification_settings_service
    app.state.topic_service = topic_service
    app.state.channel_service = channel_service
    app.state.clone_settings_service = clone_settings_service
    app.state.clone_service = clone_service
    app.state.bot_channel_sync_service = bot_channel_sync_service
    app.state.listener_service = listener_service
    app.state.monitor_service = monitor_service
    app.state.recovery_worker = recovery_worker
    app.state.app_restart_service = restart_service
    app.state.update_service = update_service
    app.state.panel_auth = panel_auth_service
    app.state.bot_admin_registry = bot_admin_registry
    app.state.bot_admin_service = bot_admin_service
    app.state.templates = templates
    app.state.asset_version = str(int(time.time()))

    await listener_service.start()

    async def monitor_loop():
        while True:
            try:
                await clone_service.cleanup_stale_temp_dirs_if_due()
                await telegram.cleanup()
                await accounts.cleanup()
                if await telegram.is_bot_authorized():
                    result = await monitor_service.scan_once()
                    logger.info(
                        "monitor_loop 完成: scanned=%s transient_errors=%s unavailable=%s enqueued=%s already_queued=%s skipped_source_disabled=%s",
                        result.get("scanned", 0),
                        result.get("transient_errors", 0),
                        result.get("unavailable", 0),
                        result.get("enqueued", 0),
                        result.get("already_queued", 0),
                        result.get("skipped_source_disabled", 0),
                    )
            except Exception as exc:
                logger.exception("monitor_loop 异常: %s", exc)
            await asyncio.sleep(settings_obj.monitor_interval_seconds)

    async def standby_loop():
        while True:
            try:
                if await telegram.is_bot_authorized():
                    await channel_service.refresh_standby_channels()
            except Exception as exc:
                logger.exception("standby_loop 异常: %s", exc)
            await asyncio.sleep(settings_obj.standby_refresh_seconds)

    async def bot_updates_loop():
        while True:
            try:
                result = await bot_channel_sync_service.sync_once(
                    timeout_seconds=20,
                    admin_service=bot_admin_service,
                )
                if result.get("warning"):
                    await asyncio.sleep(5)
                    continue
                if result.get("tracked_channels", 0) > 0 and await telegram.is_bot_authorized():
                    await channel_service.refresh_standby_channels()
            except Exception as exc:
                logger.exception("bot_updates_loop 异常: %s", exc)
                await asyncio.sleep(3)

    async def recovery_loop():
        while True:
            try:
                if not (await telegram.is_bot_authorized()) or not (await telegram.is_user_authorized()):
                    await asyncio.sleep(2)
                    continue
                result = await recovery_worker.run_once_detailed()
                if not result.processed:
                    await asyncio.sleep(2)
            except Exception as exc:
                logger.exception("recovery_loop 异常: %s", exc)
                await asyncio.sleep(2)

    async def update_check_loop():
        while True:
            try:
                await update_service.check_and_notify()
            except Exception as exc:
                logger.exception("update_check_loop 异常: %s", exc)
            await asyncio.sleep(max(30, int(settings_obj.update_check_interval_seconds)))

    tasks = [
        # 先注册监听，再在后台连接 Telegram，避免重启时面板等待网络超时。
        asyncio.create_task(telegram.start(), name="telegram_start"),
        asyncio.create_task(accounts.connect_saved(), name="accounts_connect"),
        asyncio.create_task(channel_automation.run(), name="channel_automation"),
        asyncio.create_task(app.state.folder_worker.run(), name="folder_sync_loop"),
        asyncio.create_task(monitor_loop(), name="monitor_loop"),
        asyncio.create_task(bot_updates_loop(), name="bot_updates_loop"),
        asyncio.create_task(standby_loop(), name="standby_loop"),
        asyncio.create_task(recovery_loop(), name="recovery_loop"),
        asyncio.create_task(update_check_loop(), name="update_check_loop"),
    ]

    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await bot_admin_service.stop()
        await listener_service.stop()
        await accounts.stop()
        await telegram.stop()


app = FastAPI(title="TopicBackup", lifespan=lifespan)

_app_root = _resolve_app_root()
app.mount("/static", StaticFiles(directory=str(_app_root / "app" / "static")), name="static")

app.include_router(dashboard.router)
app.include_router(folder_sync.router)
app.include_router(panel_auth.router)
app.include_router(auth.router)
app.include_router(automation.router)
app.include_router(source_groups.router)
app.include_router(topics.router)
app.include_router(bindings.router)
app.include_router(channels.router)
app.include_router(queue.router)
app.include_router(settings.router)
app.include_router(update.router)
