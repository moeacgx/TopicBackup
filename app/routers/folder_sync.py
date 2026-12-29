from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr

from app.deps import require_panel_auth
from app.services.folder_api import FolderError
from app.services.folder_sync_service import FolderSyncService


async def get_service(request: Request):
    try:
        yield request.app.state.folder_sync
    except FolderError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


router = APIRouter(
    prefix="/api/folder-sync", tags=["folder-sync"], dependencies=[Depends(require_panel_auth)],
)


class Connection(BaseModel):
    service_id: str
    mode: Literal["builtin", "remote"] = "remote"
    root: str = ""
    token: SecretStr = SecretStr("")


class Target(BaseModel):
    service_id: str
    revision: str
    account: str = Field(min_length=1)
    user_id: int = Field(gt=0)
    folder_id: int = Field(ge=0)


class GroupConfig(Target):
    folder_id: int = Field(gt=0)
    invite_slug: str = ""
    enabled: bool
    remove_invalid: bool
    invalid_folder_id: int = Field(default=0, ge=0)
    archive_after_add: bool = False
    add_completed: bool
    sync_link: bool
    notify_failure: bool


class Preview(Target):
    kind: Literal["folder", "link", "initialize"]
    title: str = ""


class Confirmation(BaseModel):
    request_id: str


@router.get("/service")
async def read_connection(service: FolderSyncService = Depends(get_service)):
    return await service.public_connection()


@router.put("/service")
async def save_connection(payload: Connection, service: FolderSyncService = Depends(get_service)):
    return await service.configure(payload)


@router.post("/test")
async def test_connection(payload: Connection, service: FolderSyncService = Depends(get_service)):
    return await service.configure(payload, test=True)


@router.get("/accounts")
async def accounts(service_id: str, service: FolderSyncService = Depends(get_service)):
    client = await service.client(service_id)
    return await client.accounts()


@router.get("/folders")
async def folders(service_id: str, account: str, service: FolderSyncService = Depends(get_service)):
    client = await service.client(service_id)
    return await client.folders(account)


@router.get("/folders/{folder_id}/links")
async def links(service_id: str, account: str, user_id: int, folder_id: int,
                service: FolderSyncService = Depends(get_service)):
    client = await service.client(service_id)
    return await client.links(account, user_id, folder_id)


@router.get("/groups/{group_id}")
async def get_group(group_id: int, service: FolderSyncService = Depends(get_service)):
    return await service.group(group_id)


@router.put("/groups/{group_id}")
async def save_group(group_id: int, payload: GroupConfig, service: FolderSyncService = Depends(get_service)):
    return await service.save(group_id, payload.model_dump())


@router.post("/groups/{group_id}/preview")
async def preview(group_id: int, payload: Preview, service: FolderSyncService = Depends(get_service)):
    if payload.kind == "folder" and not payload.title.strip():
        raise FolderError("请填写文件夹名称")
    if payload.kind != "folder" and not payload.folder_id:
        raise FolderError("请选择文件夹")
    return await service.preview(group_id, payload)


@router.post("/groups/{group_id}/confirm")
async def confirm(group_id: int, payload: Confirmation, service: FolderSyncService = Depends(get_service)):
    return await service.confirm(group_id, payload.request_id)


@router.post("/groups/{group_id}/jobs/{job_id}/retry")
async def retry(group_id: int, job_id: int, request: Request, service: FolderSyncService = Depends(get_service)):
    await request.app.state.folder_worker.retry(group_id, job_id)
    return {"ok": True}
