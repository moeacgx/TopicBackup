from fastapi import HTTPException, Request


def get_state(request: Request):
    return request.app.state


def require_panel_auth(request: Request) -> None:
    """管理接口统一的面板会话校验。"""
    state = get_state(request)
    service = getattr(state, "panel_auth", None)
    if service is None:
        raise HTTPException(status_code=503, detail="后台鉴权服务未就绪")
    token = request.cookies.get(service.cookie_name)
    if not service.verify_session_token(token):
        raise HTTPException(status_code=401, detail="后台会话无效或已过期，请重新登录")
