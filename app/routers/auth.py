from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.deps import get_state, require_panel_auth
from app.services.telegram_accounts import AccountIssue
from app.services.telegram_manager import user_session_error

router = APIRouter(prefix="/api/auth", tags=["auth"], dependencies=[Depends(require_panel_auth)])


class PhoneCodeRequest(BaseModel):
    phone: str = Field(..., description="手机号，建议 E.164 格式")


class PhoneLoginRequest(BaseModel):
    phone: str
    code: str = ""
    password: str | None = None
    flow_id: str | None = None


class PasswordOnlyLoginRequest(BaseModel):
    password: str
    session_id: str | None = None
    flow_id: str | None = None


class LoginCancelRequest(BaseModel):
    flow_id: str | None = None


@router.get("/status")
async def auth_status(request: Request):
    state = get_state(request)
    return await state.telegram.get_auth_status()


def login_manager(request: Request, account_id: int):
    state = get_state(request)
    if account_id == 1:
        return state.telegram
    try:
        return state.accounts.manager(account_id)
    except AccountIssue as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/login/cancel")
async def cancel_login(payload: LoginCancelRequest, request: Request, account_id: int = 1):
    manager = login_manager(request, account_id)
    if not payload.flow_id:
        return {"ok": True, "cancelled": False}
    cancelled = await manager.cancel_login_flow("panel", payload.flow_id)
    return {"ok": True, "cancelled": bool(cancelled)}


@router.post("/phone/send")
async def send_phone_code(payload: PhoneCodeRequest, request: Request, account_id: int = 1):
    manager = login_manager(request, account_id)
    try:
        return await manager.send_phone_code(payload.phone)
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="连接 Telegram 超时，请先检查是否收到验证码，再重试") from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=user_session_error(exc)) from exc


@router.post("/phone/login")
async def phone_login(payload: PhoneLoginRequest, request: Request, account_id: int = 1):
    manager = login_manager(request, account_id)
    try:
        return await manager.sign_in_with_code(
            payload.phone, payload.code, payload.password, flow_id=payload.flow_id
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=user_session_error(exc)) from exc


@router.post("/password/login")
async def password_login(payload: PasswordOnlyLoginRequest, request: Request, account_id: int = 1):
    manager = login_manager(request, account_id)
    try:
        return await manager.sign_in_with_password_only(
            payload.password, payload.session_id, flow_id=payload.flow_id
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=user_session_error(exc)) from exc


@router.post("/qr/create")
async def create_qr(request: Request, account_id: int = 1):
    manager = login_manager(request, account_id)
    try:
        return await manager.create_qr_login()
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="连接 Telegram 超时，请重新生成二维码") from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=user_session_error(exc)) from exc


@router.get("/qr/poll/{session_id}")
async def poll_qr(session_id: str, request: Request, account_id: int = 1):
    manager = login_manager(request, account_id)
    return await manager.check_qr_login(session_id)
