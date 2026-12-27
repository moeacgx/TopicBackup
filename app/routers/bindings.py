from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from telethon.tl.types import Channel
from telethon.utils import get_peer_id

from app.deps import get_state, require_panel_auth
from app.services.telegram_links import extract_public_username

router = APIRouter(prefix="/api/bindings", tags=["bindings"], dependencies=[Depends(require_panel_auth)])


class BindRequest(BaseModel):
    source_group_id: int
    topic_id: int
    channel_chat_id: int | None = None
    channel_ref: str | None = None


class BindingActiveRequest(BaseModel):
    active: bool


async def _resolve_bind_channel(state, channel_ref: str) -> tuple[int, str, str]:
    try:
        entity = await state.telegram.resolve_chat(channel_ref, prefer_user=True)
    except Exception as user_exc:
        try:
            entity = await state.telegram.resolve_chat(channel_ref, prefer_user=False)
        except Exception as bot_exc:
            raise HTTPException(
                status_code=400,
                detail=f"无法解析频道: {channel_ref}, user={user_exc}, bot={bot_exc}",
            ) from bot_exc

    if not isinstance(entity, Channel) or not bool(getattr(entity, "broadcast", False)):
        raise HTTPException(status_code=400, detail="仅支持绑定频道")

    channel_chat_id = int(get_peer_id(entity))
    channel_title = str(getattr(entity, "title", None) or channel_chat_id).strip()
    channel_username = extract_public_username(entity)
    return channel_chat_id, channel_title, channel_username


@router.get("")
async def list_bindings(request: Request, source_group_id: int | None = None):
    state = get_state(request)
    return await state.db.list_bindings(source_group_id)


@router.post("")
async def bind_topic(payload: BindRequest, request: Request):
    state = get_state(request)
    topic = await state.db.get_topic(payload.source_group_id, payload.topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="话题不存在")

    channel_ref = (payload.channel_ref or "").strip()
    if not channel_ref and payload.channel_chat_id is not None:
        channel_ref = str(payload.channel_chat_id)
    if not channel_ref:
        raise HTTPException(status_code=400, detail="请提供频道ID/@用户名/频道链接")

    channel_chat_id, _, channel_username = await _resolve_bind_channel(state, channel_ref)

    ok, error_text = await state.channel_service.check_channel_access(channel_chat_id)
    if not ok:
        raise HTTPException(
            status_code=400,
            detail=error_text or "Bot 无法访问或无权限发送到该频道，请确认 Bot 已在频道内且具备管理员发送权限",
        )

    topic_title = str(topic.get("title") or payload.topic_id)
    await state.channel_service.apply_topic_profile(
        channel_chat_id=channel_chat_id,
        topic_title=topic_title,
        topic_avatar_path=str(topic.get("avatar_path") or ""),
    )

    await state.db.upsert_channel(
        chat_id=channel_chat_id,
        title=topic_title,
        is_standby=False,
        in_use=True,
        username=channel_username or None,
        username_checked=True,
    )
    existing_binding = await state.db.get_binding(payload.source_group_id, payload.topic_id)
    binding_was_active = bool(
        existing_binding and int(existing_binding.get("active", 0)) == 1
    )
    same_target = bool(
        existing_binding
        and int(existing_binding.get("channel_chat_id") or 0) == int(channel_chat_id)
    )
    reactivated = bool(same_target and not binding_was_active)
    binding = await state.db.upsert_binding(
        source_group_id=payload.source_group_id,
        topic_id=payload.topic_id,
        channel_chat_id=channel_chat_id,
    )

    if same_target:
        cleanup = {
            "banned_deleted": 0,
            "queue_deleted": 0,
            "running_marked_stopping": 0,
        }
    else:
        cleanup = await state.db.resolve_topic_recovery_state(
            source_group_id=payload.source_group_id,
            topic_id=payload.topic_id,
        )
    return {
        "ok": True,
        "binding": binding,
        "cleanup": cleanup,
        "same_target": same_target,
        "channel_changed": not same_target,
        "reactivated": reactivated,
    }


@router.post("/preview")
async def preview_bind_topic(payload: BindRequest, request: Request):
    state = get_state(request)
    channel_ref = (payload.channel_ref or "").strip()
    if not channel_ref and payload.channel_chat_id is not None:
        channel_ref = str(payload.channel_chat_id)
    if not channel_ref:
        raise HTTPException(status_code=400, detail="请提供频道ID/@用户名/频道链接")

    channel_chat_id, channel_title, channel_username = await _resolve_bind_channel(
        state,
        channel_ref,
    )
    existing_binding = await state.db.get_binding(payload.source_group_id, payload.topic_id)
    has_binding = existing_binding is not None
    binding_active = bool(
        existing_binding and int(existing_binding.get("active", 0)) == 1
    )
    current_channel_chat_id = (
        int(existing_binding["channel_chat_id"]) if existing_binding else None
    )
    same_target = bool(
        existing_binding and current_channel_chat_id == channel_chat_id
    )
    reactivated = bool(same_target and not binding_active)
    impact = await state.db.get_topic_recovery_impact(
        payload.source_group_id,
        payload.topic_id,
    )
    return {
        "ok": True,
        "channel_chat_id": channel_chat_id,
        "channel_title": channel_title,
        "channel_username": channel_username or None,
        "current_channel_chat_id": current_channel_chat_id,
        "existing_binding": has_binding,
        "binding_active": binding_active,
        "same_target": same_target,
        "reactivated": reactivated,
        "requires_cleanup": not same_target,
        "impact": impact,
    }


@router.post("/{source_group_id}/{topic_id}/active")
async def set_binding_active(
    source_group_id: int,
    topic_id: int,
    payload: BindingActiveRequest,
    request: Request,
):
    state = get_state(request)
    await state.db.set_binding_active(source_group_id, topic_id, payload.active)
    return {"ok": True}


@router.delete("/{source_group_id}/{topic_id}")
async def unbind_topic(source_group_id: int, topic_id: int, request: Request):
    state = get_state(request)
    removed = await state.db.unbind_topic(source_group_id=source_group_id, topic_id=topic_id)
    if removed is None:
        raise HTTPException(status_code=404, detail="绑定不存在")

    cleanup = await state.db.resolve_topic_recovery_state(
        source_group_id=source_group_id,
        topic_id=topic_id,
    )
    return {"ok": True, "removed": removed, "cleanup": cleanup}
