import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, StrictStr

from app.deps import get_state, require_panel_auth
from app.services.notification_examples import NOTIFICATION_EXAMPLES
from app.services.notification_settings_service import NotificationTarget

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/settings", tags=["settings"], dependencies=[Depends(require_panel_auth)])


class CloneSettingsPayload(BaseModel):
    md5_mutation_enabled: bool | None = None
    download_group_concurrency: int | None = Field(default=None, ge=1, le=5)


class AddBotAdminPayload(BaseModel):
    user_id: StrictStr


class TelegramNotifySettingsPayload(BaseModel):
    chat_id: StrictStr
    topic_enabled: bool = False
    message_thread_id: StrictStr = ""


class TelegramNotifyTestPayload(TelegramNotifySettingsPayload):
    template: StrictStr


class PerformanceValuesPayload(BaseModel):
    history_download: Any
    realtime_retransfer: Any
    md5_mutation: Any
    upload_connections: Any


class PerformanceSettingsPayload(BaseModel):
    values: dict[str, Any] | None = None
    cleanup_hours: Any = None
    md5_mutation_enabled: Any = None
    base_profile: Any = None


@router.get("/clone")
async def get_clone_settings(request: Request):
    state = get_state(request)
    try:
        settings = await state.clone_settings_service.get_settings()
        payload = settings.to_dict()
        payload["download_temp_dir"] = str(state.settings.clone_download_temp_dir or "").strip()
        return payload
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/clone")
async def update_clone_settings(payload: CloneSettingsPayload, request: Request):
    state = get_state(request)
    try:
        settings = await state.clone_settings_service.update_settings(
            md5_mutation_enabled=payload.md5_mutation_enabled,
            download_group_concurrency=payload.download_group_concurrency,
        )
        return {"ok": True, **settings.to_dict()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/performance")
async def get_performance_settings(request: Request):
    state = get_state(request)
    try:
        config = await state.clone_settings_service.get_performance_config()
        config["download_temp_dir"] = str(state.settings.clone_download_temp_dir or "").strip()
        return config
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/performance")
async def update_performance_settings(payload: PerformanceSettingsPayload, request: Request):
    state = get_state(request)
    try:
        config = await state.clone_settings_service.update_performance_config(
            values=payload.values,
            cleanup_hours=payload.cleanup_hours,
            md5_mutation_enabled=payload.md5_mutation_enabled,
            base_profile=payload.base_profile,
        )
        config["download_temp_dir"] = str(state.settings.clone_download_temp_dir or "").strip()
        return {"ok": True, **config}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("保存性能设置失败")
        raise HTTPException(status_code=400, detail=f"保存性能设置失败：{exc}") from exc


@router.get("/bot-admins")
async def get_bot_admins(request: Request):
    state = get_state(request)
    return state.bot_admin_registry.list_admins()


@router.get("/telegram-notify")
async def get_telegram_notify_settings(request: Request):
    settings = get_state(request).notification_settings.to_dict()
    return {**settings, "examples": NOTIFICATION_EXAMPLES}


@router.post("/telegram-notify/test")
async def send_telegram_notify_test(payload: TelegramNotifyTestPayload, request: Request):
    example = NOTIFICATION_EXAMPLES.get(payload.template)
    if example is None:
        raise HTTPException(status_code=400, detail="请选择有效的通知模板")
    try:
        target = NotificationTarget.from_panel(
            chat_id=payload.chat_id,
            topic_enabled=payload.topic_enabled,
            message_thread_id=payload.message_thread_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not target.enabled:
        raise HTTPException(status_code=400, detail="请填写接收通知的群或频道 ID")

    telegram = get_state(request).telegram
    try:
        await telegram.send_rich_notification(target, example.render())
    except Exception as exc:
        logger.error("发送 Telegram 测试通知失败，模板 %s，错误 %s", payload.template, exc)
        detail = telegram.describe_notification_error(exc, target.message_thread_id)
        raise HTTPException(status_code=502, detail=detail) from exc
    return {"ok": True}


@router.put("/telegram-notify")
async def update_telegram_notify_settings(
    payload: TelegramNotifySettingsPayload,
    request: Request,
):
    state = get_state(request)
    try:
        result = await state.notification_settings.update(
            chat_id=payload.chat_id,
            topic_enabled=payload.topic_enabled,
            message_thread_id=payload.message_thread_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("保存 Telegram 通知设置失败")
        raise HTTPException(
            status_code=500,
            detail="保存 Telegram 通知设置失败，请查看服务日志",
        ) from exc
    return {"ok": True, **result}


@router.post("/bot-admins")
async def add_bot_admin(payload: AddBotAdminPayload, request: Request):
    state = get_state(request)
    try:
        result = await state.bot_admin_registry.add_admin(payload.user_id)
        return {"ok": True, **result}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("添加 Bot 管理员失败")
        raise HTTPException(status_code=400, detail=f"保存 Bot 管理员失败：{exc}") from exc


@router.delete("/bot-admins/{user_id}")
async def remove_bot_admin(user_id: str, request: Request):
    state = get_state(request)
    try:
        result = await state.bot_admin_registry.remove_admin(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("删除 Bot 管理员失败")
        raise HTTPException(status_code=400, detail=f"保存 Bot 管理员失败：{exc}") from exc
    try:
        await state.bot_admin_service.revoke_admin_access(int(result["user_id"]))
    except Exception:
        logger.exception("清理被移除 Bot 管理员登录状态失败(user_id=%s)", result.get("user_id"))
    return {"ok": True, **result}
