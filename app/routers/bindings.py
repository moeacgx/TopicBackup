import logging
from contextlib import nullcontext
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from telethon.tl.types import Channel
from telethon.utils import get_peer_id

from app.db import RecoveryConflictError
from app.deps import get_state, require_panel_auth
from app.services.channel_usernames import (
    UsernameRuleError,
    normalize_username_rule,
    topic_lock_guard,
    validate_username_preview,
)
from app.services.notification_messages import channel_username_notice
from app.services.telegram_links import build_channel_url, extract_public_username

router = APIRouter(prefix="/api/bindings", tags=["bindings"], dependencies=[Depends(require_panel_auth)])
logger = logging.getLogger(__name__)


class BindRequest(BaseModel):
    source_group_id: int
    topic_id: int
    channel_chat_id: int | None = None
    channel_ref: str | None = None
    from_standby: bool = False
    standby_visibility: Literal["private", "public"] | None = None
    auto_username_enabled: bool | None = None
    auto_username_pattern: str | None = None
    auto_username_retries: Any = None
    expected_binding_revision: str | None = None
    expected_channel_chat_id: int | None = None


class RenameChannelRequest(BaseModel):
    source_group_id: int
    topic_id: int
    expected_binding_revision: str
    expected_channel_chat_id: int
    pattern: str
    retries: int
    candidate: str


class BindingActiveRequest(BaseModel):
    active: bool


async def _resolve_bind_channel(state, channel_ref: str) -> tuple[int, str, str]:
    accounts = getattr(state, "accounts", None)
    try:
        if accounts:
            entity = await accounts.resolve_target(channel_ref)
        else:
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
    if accounts:
        managed = accounts.channels.get(channel_chat_id)
        if managed and managed['step'] != 'done':
            raise HTTPException(status_code=409, detail="频道尚未完成交接")
    channel_title = str(getattr(entity, "title", None) or channel_chat_id).strip()
    channel_username = extract_public_username(entity)
    return channel_chat_id, channel_title, channel_username


async def _checked_binding(db, payload: BindRequest | RenameChannelRequest) -> dict[str, Any] | None:
    binding = await db.get_binding(payload.source_group_id, payload.topic_id)
    revision = (binding or {}).get("binding_revision") or ""
    if payload.expected_binding_revision is not None and revision != payload.expected_binding_revision:
        raise HTTPException(status_code=409, detail="话题绑定已发生变化，请刷新列表后重新确认")
    return binding


def _binding_view(binding: dict[str, Any]) -> dict[str, Any]:
    data = dict(binding)
    data["channel_url"] = build_channel_url(
        data.get("channel_chat_id"),
        data.get("channel_username"),
    )
    previous_chat_id = data.get("previous_channel_chat_id")
    previous_exists = any(
        data.get(key) not in (None, "")
        for key in (
            "previous_channel_chat_id",
            "previous_bound_at",
            "previous_restored_at",
            "previous_failed_at",
        )
    )
    if previous_exists:
        previous_username = data.get("previous_channel_username")
        data["previous"] = {
            "channel_chat_id": previous_chat_id,
            "channel_title": data.get("previous_channel_title"),
            "channel_username": previous_username,
            "channel_url": (
                build_channel_url(previous_chat_id, previous_username)
                if previous_chat_id not in (None, "")
                else ""
            ),
            "bound_at": data.get("previous_bound_at"),
            "restored_at": data.get("previous_restored_at"),
            "failed_at": data.get("previous_failed_at"),
            "start": (
                data.get("previous_restored_at")
                or data.get("previous_bound_at")
                or ""
            ),
            "end": data.get("previous_failed_at") or "",
        }
    else:
        data["previous"] = None
    # 兼容预览脚本使用的简写字段，真实时间仍以 *_at 列为唯一来源。
    data["bound"] = data.get("bound_at") or ""
    data["restored"] = data.get("restored_at") or ""
    data["failed"] = data.get("failed_at") or ""
    previous = data.get("previous")
    data["previous_start"] = (
        (previous.get("restored_at") or previous.get("bound_at") or "")
        if isinstance(previous, dict)
        else ""
    )
    data["previous_end"] = (
        str(previous.get("failed_at") or "")
        if isinstance(previous, dict)
        else ""
    )
    return data


async def _notify_username_result(
    state,
    *,
    topic: dict[str, Any],
    source_group: dict[str, Any] | None,
    channel_chat_id: int,
    channel_title: str,
    channel_username: str,
    username_result: dict[str, Any] | None,
) -> None:
    if not isinstance(username_result, dict) or not username_result.get("attempted"):
        return
    sender = getattr(state.telegram, "send_notification", None)
    if not callable(sender):
        return
    try:
        final_username = str(
            username_result.get("username") or channel_username or ""
        ).strip().lstrip("@")
        await sender(
            channel_username_notice(
                source_title=(source_group or {}).get("title") or topic.get("source_group_id"),
                source_group_id=topic.get("source_group_id"),
                source_chat_id=(source_group or {}).get("chat_id"),
                source_username=(source_group or {}).get("username"),
                topic_title=topic.get("title") or topic.get("topic_id"),
                topic_id=topic.get("topic_id"),
                channel_title=channel_title,
                channel_chat_id=channel_chat_id,
                channel_username=final_username or None,
                username_result=username_result,
            )
        )
    except Exception:
        logger.exception("发送频道用户名变更通知失败")


@router.get("")
async def list_bindings(request: Request, source_group_id: int | None = None):
    state = get_state(request)
    rows = await state.db.list_bindings(source_group_id)
    return [_binding_view(row) for row in rows]


@router.post("")
async def bind_topic(payload: BindRequest, request: Request):
    state = get_state(request)
    async with topic_lock_guard(state.db, payload.source_group_id, payload.topic_id):
        topic = await state.db.get_topic(payload.source_group_id, payload.topic_id)
        if not topic:
            raise HTTPException(status_code=404, detail="话题不存在")

        channel_ref = (payload.channel_ref or "").strip()
        if not channel_ref and payload.channel_chat_id is not None:
            channel_ref = str(payload.channel_chat_id)
        if not channel_ref:
            raise HTTPException(status_code=400, detail="请提供频道ID/@用户名/频道链接")

        existing_binding = await _checked_binding(state.db, payload)

        rule_fields_provided = any(
            value is not None
            for value in (
                payload.auto_username_enabled,
                payload.auto_username_pattern,
                payload.auto_username_retries,
            )
        )
        try:
            rule = normalize_username_rule(
                enabled=payload.auto_username_enabled,
                pattern=payload.auto_username_pattern,
                retries=payload.auto_username_retries,
                current=topic,
            )
            # 本次取用单独选择是否公开，话题未来的自动换绑仍用已保存的设置。
            binding_rule = rule
            if payload.from_standby and payload.standby_visibility:
                binding_rule = normalize_username_rule(
                    enabled=payload.standby_visibility == "public",
                    pattern=rule["pattern"], retries=rule["retries"],
                )
        except UsernameRuleError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        channel_chat_id, channel_title, channel_username = await _resolve_bind_channel(
            state,
            channel_ref,
        )
        if (
            payload.expected_channel_chat_id is not None
            and int(payload.expected_channel_chat_id) != int(channel_chat_id)
        ):
            raise HTTPException(
                status_code=409,
                detail="目标频道解析结果已变化，请重新确认频道后再保存",
            )

        service = state.channel_service
        topic_title = str(topic.get("title") or payload.topic_id)
        locks = getattr(service, "standby_locks", None)
        standby_guard = locks[channel_chat_id] if locks is not None else nullcontext()
        async with standby_guard:
            accounts = getattr(state, "accounts", None)
            if accounts and await accounts.store.dissolved(channel_chat_id):
                raise HTTPException(status_code=409, detail="频道已解散")
            if payload.from_standby:
                ok, error_text = await service.check_selected_standby(channel_chat_id)
            else:
                ok, error_text = await service.check_channel_access(channel_chat_id)
            if not ok:
                raise HTTPException(
                    status_code=409 if payload.from_standby else 400,
                    detail=error_text or "Bot 无法访问或无权限发送到该频道，请确认 Bot 已在频道内且具备管理员发送权限",
                )

            channel_getter = getattr(state.db, "get_channel", None)
            existing_channel = (
                await channel_getter(channel_chat_id) if callable(channel_getter) else None
            )
            current_username = channel_username or str(
                (existing_channel or {}).get("username") or ""
            ).strip().lstrip("@")
            if payload.from_standby and payload.standby_visibility == "private" and current_username:
                raise HTTPException(status_code=409, detail="该频道已公开，请刷新备用池后重新选择私密频道")
            await service.apply_topic_profile(
                channel_chat_id=channel_chat_id,
                topic_title=topic_title,
                topic_avatar_path=str(topic.get("avatar_path") or ""),
            )

            # 备用频道已有记录，由绑定事务核对并占用，不能提前将其移出备用池。
            if not payload.from_standby:
                await state.db.upsert_channel(
                    chat_id=channel_chat_id,
                    title=topic_title,
                    is_standby=False,
                    in_use=True,
                    username=channel_username or None,
                    username_checked=True,
                )
            try:
                binding = await state.db.upsert_binding(
                    source_group_id=payload.source_group_id,
                    topic_id=payload.topic_id,
                    channel_chat_id=channel_chat_id,
                    start_kind="standby" if payload.from_standby else "bind",
                )
            except RecoveryConflictError as exc:
                raise HTTPException(status_code=409, detail=f"{exc}，请重新选择备用频道") from exc

        binding_was_active = bool(
            existing_binding and int(existing_binding.get("active", 0)) == 1
        )
        same_target = bool(
            existing_binding
            and int(existing_binding.get("channel_chat_id") or 0) == int(channel_chat_id)
        )
        reactivated = bool(same_target and not binding_was_active)

        if rule_fields_provided:
            saved_topic = await state.db.set_topic_username_rule(
                payload.source_group_id,
                payload.topic_id,
                enabled=rule["enabled"],
                pattern=rule["pattern"],
                retries=rule["retries"],
            )
            if saved_topic:
                topic = saved_topic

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

        if same_target or not binding_rule["enabled"]:
            username_result = {
                "attempted": False,
                "ok": True,
                "changed": False,
                "skipped": True,
                "username": current_username or None,
                "previous_username": current_username or None,
                "attempts": 0,
                "reason_code": "",
                "message": "",
            }
        else:
            setter = getattr(state.channel_service, "set_channel_username", None)
            if not callable(setter):
                username_result = {
                    "attempted": True,
                    "ok": False,
                    "changed": False,
                    "skipped": False,
                    "username": current_username or None,
                    "previous_username": current_username or None,
                    "attempts": 0,
                    "reason_code": "unavailable",
                    "message": "当前频道服务不支持修改用户名",
                }
            else:
                try:
                    username_result = await setter(
                        channel_chat_id,
                        binding_rule,
                        current_username=current_username,
                    )
                except Exception as exc:
                    logger.exception(
                        "自动设置频道用户名异常: group=%s topic=%s channel=%s",
                        payload.source_group_id,
                        payload.topic_id,
                        channel_chat_id,
                    )
                    username_result = {
                        "attempted": True,
                        "ok": False,
                        "changed": False,
                        "skipped": False,
                        "username": current_username or None,
                        "previous_username": current_username or None,
                        "attempts": 0,
                        "reason_code": "other",
                        "message": f"修改频道用户名失败：{exc}",
                    }

        final_username = str(
            (username_result or {}).get("username") or current_username or ""
        ).strip().lstrip("@")
        if username_result.get("attempted"):
            group_getter = getattr(state.db, "get_source_group_by_id", None)
            source_group = (
                await group_getter(payload.source_group_id)
                if callable(group_getter)
                else None
            )
            await _notify_username_result(
                state,
                topic=topic,
                source_group=source_group,
                channel_chat_id=channel_chat_id,
                channel_title=channel_title or topic_title,
                channel_username=final_username,
                username_result=username_result,
            )

        return {
            "ok": True,
            "binding": binding,
            "cleanup": cleanup,
            "same_target": same_target,
            "channel_changed": not same_target,
            "reactivated": reactivated,
            "channel_url": build_channel_url(channel_chat_id, final_username),
            "username_result": username_result,
        }


@router.post("/username")
async def rename_bound_channel(payload: RenameChannelRequest, request: Request):
    state = get_state(request)
    try:
        rule = normalize_username_rule(enabled=True, pattern=payload.pattern, retries=payload.retries)
        validate_username_preview(rule["pattern"], payload.candidate)
    except UsernameRuleError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    async with topic_lock_guard(state.db, payload.source_group_id, payload.topic_id):
        binding = await _checked_binding(state.db, payload)
        channel_id = payload.expected_channel_chat_id
        if not binding or not binding["active"] or binding["channel_chat_id"] != channel_id:
            raise HTTPException(status_code=409, detail="当前频道绑定已变化，请刷新后重新确认")
        topic = await state.db.get_topic(payload.source_group_id, payload.topic_id)
        if not topic:
            raise HTTPException(status_code=404, detail="话题不存在")
        source_group = await state.db.get_source_group_by_id(payload.source_group_id)
        # 单次改名不经过绑定流程，避免同步标题、头像或保存尚未提交的自动规则。
        try:
            accounts = getattr(state, "accounts", None)
            managed = accounts.channels.get(channel_id) if accounts else None
            manager = accounts.manager(managed['receiver_id']) if managed else state.telegram
            async with manager.user_session() as client:
                channel = await state.channel_service.user_channel(client, channel_id)
                previous = extract_public_username(channel)
                result = await state.channel_service.set_channel_username(
                    channel_id, rule, current_username=previous, channel_entity=channel,
                    first_candidate=payload.candidate,
                )
        except Exception as exc:
            raise HTTPException(status_code=400, detail="无法修改用户名，请核对用户登录状态及频道权限") from exc
    await _notify_username_result(
        state, topic=topic, source_group=source_group, channel_chat_id=channel_id,
        channel_title=channel.title, channel_username=previous, username_result=result,
    )
    return {"ok": result["ok"], "username_result": result}


@router.post("/preview")
async def preview_bind_topic(payload: BindRequest, request: Request):
    state = get_state(request)
    channel_ref = (payload.channel_ref or "").strip()
    if not channel_ref and payload.channel_chat_id is not None:
        channel_ref = str(payload.channel_chat_id)
    if not channel_ref:
        raise HTTPException(status_code=400, detail="请提供频道ID/@用户名/频道链接")

    async with topic_lock_guard(state.db, payload.source_group_id, payload.topic_id):
        existing_binding = await _checked_binding(state.db, payload)
        channel_chat_id, channel_title, channel_username = await _resolve_bind_channel(
            state,
            channel_ref,
        )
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
        "channel_url": build_channel_url(channel_chat_id, channel_username),
        "current_channel_chat_id": current_channel_chat_id,
        "existing_binding": has_binding,
        "binding_active": binding_active,
        "same_target": same_target,
        "reactivated": reactivated,
        "requires_cleanup": not same_target,
        "impact": impact,
        "binding_revision": (existing_binding or {}).get("binding_revision") or "",
    }


@router.post("/{source_group_id}/{topic_id}/active")
async def set_binding_active(
    source_group_id: int,
    topic_id: int,
    payload: BindingActiveRequest,
    request: Request,
):
    state = get_state(request)
    async with topic_lock_guard(state.db, source_group_id, topic_id):
        await state.db.set_binding_active(source_group_id, topic_id, payload.active)
    return {"ok": True}


@router.delete("/{source_group_id}/{topic_id}")
async def unbind_topic(source_group_id: int, topic_id: int, request: Request):
    state = get_state(request)
    async with topic_lock_guard(state.db, source_group_id, topic_id):
        removed = await state.db.unbind_topic(
            source_group_id=source_group_id,
            topic_id=topic_id,
        )
        if removed is None:
            raise HTTPException(status_code=404, detail="绑定不存在")

        cleanup = await state.db.resolve_topic_recovery_state(
            source_group_id=source_group_id,
            topic_id=topic_id,
        )
    return {"ok": True, "removed": removed, "cleanup": cleanup}
