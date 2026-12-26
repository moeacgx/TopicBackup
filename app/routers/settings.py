import logging
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.deps import get_state, require_panel_auth

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/settings", tags=["settings"], dependencies=[Depends(require_panel_auth)])


class CloneSettingsPayload(BaseModel):
    md5_mutation_enabled: bool = False
    download_group_concurrency: int = Field(default=2, ge=1, le=5)


def _extract_user_id(payload: Any) -> object:
    if not isinstance(payload, dict):
        raise ValueError("请求体必须是包含 user_id 的 JSON 对象")
    if "user_id" not in payload:
        raise ValueError("请求体缺少 user_id")
    return payload["user_id"]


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


@router.get("/bot-admins")
async def get_bot_admins(request: Request):
    state = get_state(request)
    try:
        return await state.bot_admin_registry.list_admins()
    except Exception as exc:
        logger.exception("读取 Bot 管理员列表失败")
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/bot-admins")
async def add_bot_admin(request: Request, payload: Any = Body(...)):
    state = get_state(request)
    try:
        result = await state.bot_admin_registry.add_admin(_extract_user_id(payload))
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
