"""面板中的多账号、频道交接和失效清理。"""

import asyncio
from typing import Literal

import aiosqlite
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr, StrictBool
from telethon import errors

from app.deps import get_state, require_panel_auth
from app.services.telegram_accounts import AccountIssue

router = APIRouter(prefix="/api/automation", tags=["automation"], dependencies=[Depends(require_panel_auth)])


class AccountEdit(BaseModel):
    name: str = Field(min_length=1, max_length=48)
    enabled: bool = True
    public_limit: int = Field(default=10, ge=1, le=2_147_483_647)


class AccountCreate(AccountEdit):
    role: Literal["create", "publish", "receive"]


class FactorEdit(BaseModel):
    mode: Literal["save", "enable", "clear"]
    secret: SecretStr | None = None


class ScheduleEdit(BaseModel):
    enabled: bool
    daily_time: str = Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    publisher_id: int = Field(gt=0)


class DissolveRequest(BaseModel):
    scan_id: str
    chat_ids: list[int] = Field(min_length=1)
    confirmed: StrictBool


def _account_name(payload: AccountEdit) -> str:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="请填写账号备注")
    return name


@router.get("")
async def overview(request: Request):
    state = get_state(request)
    return await state.automation.overview()


@router.post("/scan")
async def scan_channels(request: Request):
    return await get_state(request).channel_cleanup.scan()


@router.post("/dissolve")
async def dissolve_channels(payload: DissolveRequest, request: Request):
    if not payload.confirmed:
        raise HTTPException(status_code=400, detail="请确认永久解散选中的频道")
    try:
        return await get_state(request).channel_cleanup.dissolve(payload.scan_id, payload.chat_ids)
    except AccountIssue as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/accounts")
async def add_account(payload: AccountCreate, request: Request):
    accounts = get_state(request).accounts
    try:
        account_id = await accounts.store.add_account(
            _account_name(payload), payload.role, payload.enabled or payload.role == "publish", payload.public_limit
        )
    except aiosqlite.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="账号备注已使用") from exc
    accounts.register(await accounts.store.account(account_id))
    return {"ok": True, "id": account_id}


@router.put("/accounts/{account_id}")
async def edit_account(account_id: int, payload: AccountEdit, request: Request):
    state = get_state(request)
    store = state.accounts.store
    try:
        async with state.automation.account_lock(account_id):
            account = await store.account(account_id)
            await store.edit_account(
                account_id, _account_name(payload), payload.enabled or account['role'] == 'publish', payload.public_limit
            )
    except aiosqlite.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="账号备注已使用") from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True}


@router.post("/accounts/{account_id}/check")
async def check_account(account_id: int, request: Request):
    state = get_state(request)
    try:
        account = await state.accounts.store.account(account_id)
        issue = await state.accounts.check(account_id)
        if issue:
            raise AccountIssue(issue)
        if account['role'] == 'receive':
            await state.automation.refresh_owner(account_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AccountIssue as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@router.put("/accounts/{account_id}/factor")
async def configure_factor(account_id: int, payload: FactorEdit, request: Request):
    accounts = get_state(request).accounts
    try:
        async with asyncio.timeout(60):
            await accounts.configure_factor(
                account_id, payload.mode, payload.secret.get_secret_value() if payload.secret else ''
            )
    except errors.PasswordHashInvalidError as exc:
        raise HTTPException(status_code=400, detail="二级密码验证失败，请重新输入") from exc
    except errors.FloodWaitError as exc:
        raise HTTPException(status_code=429, detail=f"请等待 {exc.seconds} 秒再验证") from exc
    except AccountIssue as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="验证超时，请检查 Telegram 两步验证状态后重试") from exc
    except Exception as exc:
        # 不把 Telegram 的请求内容、凭据或原始异常返回给浏览器。
        raise HTTPException(status_code=400, detail=f"二级密码配置失败（{type(exc).__name__}）") from exc
    return {"ok": True}


@router.put("/schedule")
async def save_schedule(payload: ScheduleEdit, request: Request):
    state = get_state(request)
    try:
        publisher = await state.accounts.store.account(payload.publisher_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="发布号不存在") from exc
    if publisher['role'] != 'publish':
        raise HTTPException(status_code=400, detail="请选择克隆发布号")
    await state.accounts.store.set_schedule(payload.enabled, payload.daily_time, payload.publisher_id)
    state.automation.wake.set()
    return {"ok": True}


@router.post("/run")
async def run_today(request: Request):
    try:
        await get_state(request).automation.enqueue_today()
    except AccountIssue as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True}


@router.get("/jobs/{job_id}")
async def get_job(job_id: int, request: Request):
    try:
        return await get_state(request).accounts.store.job(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/jobs/{job_id}/resume")
async def resume_job(job_id: int, request: Request):
    try:
        await get_state(request).automation.resume(job_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AccountIssue as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True}
