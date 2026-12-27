import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from telethon.tl.types import DocumentAttributeVideo, InputFile, InputMediaUploadedDocument, InputMediaUploadedPhoto

from app.db import Database
from app.services.clone_settings_service import CloneSettingsService
from app.services.clone_service import CloneService, DynamicConcurrencyLimiter


class DummyDB:
    def __init__(self, *, md5_enabled: bool, concurrency: int = 2):
        self.values = {
            "clone.md5_mutation_enabled": "1" if md5_enabled else "0",
            "clone.download_group_concurrency": str(concurrency),
        }

    async def get_setting(self, key: str):
        return self.values.get(key)


class DummyBotClient:
    def __init__(self, *, fail_direct_file=None):
        self.fail_direct_file = fail_direct_file
        self.direct_failed = False
        self.forward_calls = []
        self.send_file_calls = []
        self.send_message_calls = []
        self.upload_calls = []
        self._file_id = 10
        self._message_id = 1000

    async def forward_messages(self, **kwargs):
        self.forward_calls.append(kwargs)
        return True

    async def send_file(self, **kwargs):
        self.send_file_calls.append(kwargs)
        if self.fail_direct_file is not None and kwargs.get("file") is self.fail_direct_file and not self.direct_failed:
            self.direct_failed = True
            raise RuntimeError("direct send failed")
        self._message_id += 1
        return SimpleNamespace(id=self._message_id)

    async def send_message(self, **kwargs):
        self.send_message_calls.append(kwargs)
        self._message_id += 1
        return SimpleNamespace(id=self._message_id)

    async def upload_file(self, file):
        self.upload_calls.append(file)
        self._file_id += 1
        return InputFile(self._file_id, 1, Path(str(file)).name, "0" * 32)


class DummyUserClient(DummyBotClient):
    def __init__(
        self,
        *,
        history_messages=None,
        group_messages=None,
        fail_direct_file=None,
    ):
        super().__init__(fail_direct_file=fail_direct_file)
        self.history_messages = list(history_messages or [])
        self.group_messages = list(group_messages or [])
        self.download_calls = []

    async def download_media(self, message, file, thumb=None):
        self.download_calls.append({"message_id": int(message.id), "file": file, "thumb": thumb})
        base_dir = Path(str(file))
        base_dir.mkdir(parents=True, exist_ok=True)
        if thumb == -1:
            thumb_path = base_dir / f"thumb_{int(message.id)}.jpg"
            thumb_path.write_bytes(b"thumb")
            return str(thumb_path)

        suffix = ".jpg" if getattr(message, "photo", None) or getattr(getattr(message, "media", None), "photo", None) else ".mp4" if getattr(message, "video", False) else ".bin"
        media_path = base_dir / f"media_{int(message.id)}{suffix}"
        media_path.write_bytes(f"data-{int(message.id)}".encode("utf-8"))
        return str(media_path)

    async def iter_messages(
        self,
        _source_chat_id,
        reverse=False,
        min_id=0,
        max_id=0,
        **_kwargs,
    ):
        messages = self.history_messages if reverse else self.group_messages
        for message in messages:
            message_id = int(getattr(message, "id", 0) or 0)
            if message_id <= int(min_id or 0):
                continue
            if int(max_id or 0) and message_id >= int(max_id):
                continue
            yield message


class NonAcloseAsyncIterator:
    def __init__(self, messages):
        self._iterator = iter(messages)

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return next(self._iterator)
        except StopIteration as exc:
            raise StopAsyncIteration from exc


class NonAcloseUserClient(DummyUserClient):
    def iter_messages(
        self,
        _source_chat_id,
        reverse=False,
        min_id=0,
        max_id=0,
        **_kwargs,
    ):
        messages = self.history_messages if reverse else self.group_messages
        filtered = []
        for message in messages:
            message_id = int(getattr(message, "id", 0) or 0)
            if message_id <= int(min_id or 0):
                continue
            if int(max_id or 0) and message_id >= int(max_id):
                continue
            filtered.append(message)
        return NonAcloseAsyncIterator(filtered)


def build_message(
    message_id: int,
    *,
    text: str = "",
    entities=None,
    media=None,
    grouped_id: int | None = None,
    video: bool = False,
    photo: bool = False,
    reply_to=None,
):
    media_obj = media
    photo_marker = object() if photo else None
    if photo and media_obj is None:
        media_obj = SimpleNamespace(photo=photo_marker)
    return SimpleNamespace(
        id=message_id,
        message=text,
        text=text,
        media=media_obj,
        entities=entities,
        grouped_id=grouped_id,
        video=video,
        action=None,
        deleted=False,
        photo=photo_marker,
        reply_to=reply_to,
    )


@pytest.mark.asyncio
async def test_text_message_keeps_formatting_entities():
    db = DummyDB(md5_enabled=True)
    bot = DummyUserClient()
    tg = SimpleNamespace(bot_client=bot, user_client=bot)
    service = CloneService(tg, db)
    entities = [SimpleNamespace(type="bold")]
    message = build_message(1, text="hello", entities=entities)

    ok = await service.clone_message_no_reference(message, -100123, source_chat_id=-100888)

    assert ok is True
    assert bot.forward_calls == []
    assert len(bot.send_message_calls) == 1
    assert bot.send_message_calls[0]["formatting_entities"] is entities


@pytest.mark.asyncio
async def test_media_with_toggle_off_prefers_direct_send_without_download():
    raw_media = object()
    db = DummyDB(md5_enabled=False)
    bot = DummyUserClient()
    tg = SimpleNamespace(bot_client=bot, user_client=bot)
    service = CloneService(tg, db)
    message = build_message(2, text="caption", entities=[SimpleNamespace()], media=raw_media)

    ok = await service.clone_message_no_reference(message, -100123)

    assert ok is True
    assert len(bot.send_file_calls) == 1
    assert bot.send_file_calls[0]["file"] is raw_media
    assert bot.download_calls == []


@pytest.mark.asyncio
async def test_media_direct_send_failure_falls_back_to_download_upload_and_keeps_video_attrs():
    video_attr = DocumentAttributeVideo(duration=3, w=1280, h=720, round_message=False, supports_streaming=False)
    document = SimpleNamespace(mime_type="video/mp4", attributes=[video_attr])
    media = SimpleNamespace(document=document)
    db = DummyDB(md5_enabled=False)
    bot = DummyUserClient(fail_direct_file=media)
    tg = SimpleNamespace(bot_client=bot, user_client=bot)
    service = CloneService(tg, db)
    message = build_message(3, text="video-caption", entities=[SimpleNamespace()], media=media, video=True)

    ok = await service.clone_message_no_reference(message, -100123)

    assert ok is True
    assert len(bot.download_calls) >= 1
    assert len(bot.send_file_calls) == 2
    uploaded_media = bot.send_file_calls[-1]["file"]
    assert isinstance(uploaded_media, InputMediaUploadedDocument)
    assert uploaded_media.mime_type == "video/mp4"
    assert uploaded_media.thumb is not None
    assert any(isinstance(attr, DocumentAttributeVideo) and attr.supports_streaming for attr in uploaded_media.attributes)


@pytest.mark.asyncio
async def test_media_with_toggle_on_uses_download_and_md5_mutation(monkeypatch, tmp_path: Path):
    db = DummyDB(md5_enabled=True)
    bot = DummyUserClient()
    tg = SimpleNamespace(bot_client=bot, user_client=bot)
    service = CloneService(tg, db)
    media = SimpleNamespace(photo=object())
    message = build_message(4, text="image-caption", entities=[SimpleNamespace()], media=media, photo=True)
    mutate_calls = []

    def fake_mutate(file_path: str, mime_type: str | None, workdir: str) -> str:
        mutate_calls.append((file_path, mime_type, workdir))
        new_path = Path(workdir) / "mutated.jpg"
        new_path.write_bytes(Path(file_path).read_bytes() + b"-mutated")
        return str(new_path)

    monkeypatch.setattr("app.services.clone_service.mutate_media_file_md5", fake_mutate)

    ok = await service.clone_message_no_reference(message, -100123, source_chat_id=-100888)

    assert ok is True
    assert bot.forward_calls == []
    assert len(bot.download_calls) >= 1
    assert len(mutate_calls) == 1
    assert isinstance(bot.send_file_calls[0]["file"], InputMediaUploadedPhoto)


@pytest.mark.asyncio
async def test_clone_topic_history_preserves_album_order_and_text_after_album(monkeypatch):
    db = DummyDB(md5_enabled=True, concurrency=2)
    reply_to = SimpleNamespace(reply_to_top_id=100, forum_topic=False)
    album_1 = build_message(101, text="相册第一条", entities=[SimpleNamespace()], grouped_id=7, media=SimpleNamespace(photo=object()), photo=True, reply_to=reply_to)
    album_2 = build_message(102, text="", entities=[], grouped_id=7, media=SimpleNamespace(photo=object()), photo=True, reply_to=reply_to)
    text_message = build_message(103, text="普通文本", entities=[SimpleNamespace()], reply_to=reply_to)
    bot = DummyUserClient(
        history_messages=[album_1, album_2, text_message],
        group_messages=[album_1, album_2],
    )
    tg = SimpleNamespace(bot_client=bot, user_client=bot)
    service = CloneService(tg, db)
    progress_updates = []

    monkeypatch.setattr("app.services.clone_service.mutate_media_file_md5", lambda file_path, _mime_type, _workdir: file_path)

    result = await service.clone_topic_history(
        source_chat_id=-100001,
        topic_id=100,
        target_channel=-100777,
        progress_hook=lambda checkpoint: _collect_progress(progress_updates, checkpoint),
    )

    assert result["cloned"] == 3
    assert result["last_cloned_message_id"] == 103
    assert len(bot.send_file_calls) == 1
    album_call = bot.send_file_calls[0]
    assert isinstance(album_call["file"], list)
    assert len(album_call["file"]) == 2
    assert all(isinstance(item, InputMediaUploadedPhoto) for item in album_call["file"])
    assert album_call["caption"] == ["相册第一条", ""]
    assert len(bot.send_message_calls) == 1
    assert bot.send_message_calls[0]["message"] == "普通文本"
    assert progress_updates[-1] == 103


async def _collect_progress(container: list[int], checkpoint: int) -> None:
    container.append(checkpoint)


@pytest.mark.asyncio
async def test_clone_topic_history_includes_end_and_clips_album_members():
    db = DummyDB(md5_enabled=True, concurrency=2)
    reply_to = SimpleNamespace(reply_to_top_id=100, forum_topic=False)
    album_1 = build_message(101, text="相册一", entities=[], grouped_id=7, media=SimpleNamespace(photo=object()), photo=True, reply_to=reply_to)
    album_2 = build_message(102, text="", entities=[], grouped_id=7, media=SimpleNamespace(photo=object()), photo=True, reply_to=reply_to)
    album_3 = build_message(103, text="相册三", entities=[], grouped_id=7, media=SimpleNamespace(photo=object()), photo=True, reply_to=reply_to)
    text_103 = build_message(103, text="边界内单条", entities=[SimpleNamespace()], reply_to=reply_to)
    text_104 = build_message(104, text="范围之外", entities=[SimpleNamespace()], reply_to=reply_to)
    bot = DummyUserClient(
        history_messages=[album_1, album_2, album_3, text_104],
        group_messages=[album_1, album_2, album_3],
    )
    tg = SimpleNamespace(bot_client=bot, user_client=bot)
    service = CloneService(tg, db)
    progress_updates = []

    result = await service.clone_topic_history(
        source_chat_id=-100001,
        topic_id=100,
        target_channel=-100777,
        start_message_id=101,
        end_message_id=103,
        progress_hook=lambda checkpoint: _collect_progress(progress_updates, checkpoint),
    )

    assert result["cloned"] == 2
    assert result["last_cloned_message_id"] == 103
    assert len(bot.send_file_calls) == 1
    album_call = bot.send_file_calls[0]
    assert isinstance(album_call["file"], list)
    assert len(album_call["file"]) == 2
    assert bot.send_message_calls == []
    assert progress_updates[-1] == 103

    # 指定起止相同（单条消息）时只回补该条。
    bot_single = DummyUserClient(
        history_messages=[album_1, album_2, text_103],
        group_messages=[],
    )
    tg_single = SimpleNamespace(
        bot_client=bot_single,
        user_client=bot_single,
    )
    service_single = CloneService(tg_single, db)
    single_result = await service_single.clone_topic_history(
        source_chat_id=-100001,
        topic_id=100,
        target_channel=-100777,
        start_message_id=102,
        end_message_id=103,
    )
    assert single_result["cloned"] == 1
    assert single_result["last_cloned_message_id"] == 103
    assert len(bot_single.send_message_calls) == 1
    assert bot_single.send_message_calls[0]["message"] == "边界内单条"


@pytest.mark.asyncio
async def test_dynamic_concurrency_limiter_applies_new_limit():
    limiter = DynamicConcurrencyLimiter(1)
    await limiter.acquire()
    waiter = asyncio.create_task(limiter.acquire())
    await asyncio.sleep(0.01)
    assert not waiter.done()

    # 主动提高共享上限后应唤醒等待者并立即允许进入。
    await limiter.set_limit(2)
    await asyncio.wait_for(waiter, timeout=1)
    assert limiter._active == 2

    # 降低上限不会打断已运行任务，新任务需等待直到低于新上限。
    await limiter.set_limit(1)
    third = asyncio.create_task(limiter.acquire())
    await asyncio.sleep(0.01)
    assert not third.done()
    await limiter.release()
    await asyncio.sleep(0.01)
    assert not third.done()
    await limiter.release()
    await asyncio.wait_for(third, timeout=1)
    assert limiter._active == 1
    await limiter.release()
    assert limiter._active == 0


@pytest.mark.asyncio
async def test_clone_topic_history_saves_every_unit_before_stop():
    db = DummyDB(md5_enabled=False)
    reply_to = SimpleNamespace(reply_to_top_id=100, forum_topic=False)
    first = build_message(101, text="第一条", reply_to=reply_to)
    second = build_message(102, text="第二条", reply_to=reply_to)
    bot = DummyUserClient(history_messages=[first, second])
    service = CloneService(SimpleNamespace(bot_client=bot, user_client=bot), db)
    updates: list[int] = []
    stop_state = {"stop": False}

    async def progress_hook(checkpoint: int) -> None:
        updates.append(checkpoint)
        stop_state["stop"] = True

    async def should_stop() -> bool:
        return stop_state["stop"]

    with pytest.raises(RuntimeError, match="任务已手动停止"):
        await service.clone_topic_history(
            source_chat_id=-100001,
            topic_id=100,
            target_channel=-100777,
            start_message_id=100,
            end_message_id=102,
            progress_hook=progress_hook,
            should_stop=should_stop,
            checkpoint_every_unit=True,
        )

    assert updates == [101]
    assert len(bot.send_message_calls) == 1
    assert bot.send_message_calls[0]["message"] == "第一条"


@pytest.mark.asyncio
async def test_clone_topic_history_flushes_last_success_on_failure():
    class FailingClient(DummyUserClient):
        async def send_message(self, **kwargs):
            if kwargs.get("message") == "失败消息":
                raise RuntimeError("send failed")
            return await super().send_message(**kwargs)

    db = DummyDB(md5_enabled=False)
    reply_to = SimpleNamespace(reply_to_top_id=100, forum_topic=False)
    first = build_message(101, text="成功消息", reply_to=reply_to)
    second = build_message(102, text="失败消息", reply_to=reply_to)
    bot = FailingClient(history_messages=[first, second])
    service = CloneService(SimpleNamespace(bot_client=bot, user_client=bot), db)
    updates: list[int] = []

    async def progress_hook(checkpoint: int) -> None:
        updates.append(checkpoint)

    with pytest.raises(RuntimeError, match="单条克隆失败"):
        await service.clone_topic_history(
            source_chat_id=-100001,
            topic_id=100,
            target_channel=-100777,
            start_message_id=100,
            end_message_id=102,
            progress_hook=progress_hook,
        )

    # 失败单元 (102) 不得被写入断点，已成功的 101 需要落盘。
    assert updates == [101]
    assert len(bot.send_message_calls) == 1


@pytest.mark.asyncio
async def test_clone_service_limit_wakes_after_settings_save(tmp_path):
    from app.services.clone_runtime_settings import CloneRuntimeSettings

    db = Database(str(tmp_path / "test.db"))
    await db.init()
    settings_service = CloneSettingsService(db)
    await settings_service.update_settings(
        md5_mutation_enabled=False,
        download_group_concurrency=2,
        realtime_retransfer_concurrency=1,
        md5_mutation_concurrency=1,
        upload_connections=4,
        temp_cleanup_hours=24,
    )
    telegram = SimpleNamespace(bot_client=SimpleNamespace(), user_client=SimpleNamespace())
    service = CloneService(telegram, db, settings_service)
    await service.apply_runtime_settings(
        CloneRuntimeSettings(
            md5_mutation_enabled=False,
            download_group_concurrency=3,
            realtime_retransfer_concurrency=1,
            md5_mutation_concurrency=2,
            upload_connections=4,
            temp_cleanup_hours=24,
        )
    )
    assert service._history_download_limit == 3
    assert service._mutation_limiter._limit == 2
    assert service._transfer_limiter._limit == 1

    await service._transfer_limiter.acquire()
    waiter = asyncio.create_task(service._transfer_limiter.acquire())
    await asyncio.sleep(0.01)
    assert not waiter.done()

    await settings_service.update_settings(realtime_retransfer_concurrency=3)
    await asyncio.wait_for(waiter, timeout=1)
    assert service._transfer_limiter._active == 2
    await service._transfer_limiter.release()
    await service._transfer_limiter.release()
    await service._transfer_limiter.set_limit(1)


@pytest.mark.asyncio
async def test_clone_topic_history_with_non_aclose_iterator_completes_tail_media(monkeypatch):
    db = DummyDB(md5_enabled=True, concurrency=2)
    reply_to = SimpleNamespace(reply_to_top_id=100, forum_topic=False)
    text_message = build_message(101, text="文本消息", reply_to=reply_to)
    media_message = build_message(
        102,
        text="尾部媒体",
        media=SimpleNamespace(photo=object()),
        photo=True,
        reply_to=reply_to,
    )
    bot = NonAcloseUserClient(history_messages=[text_message, media_message])
    iterator = bot.iter_messages(-100001, reverse=True, min_id=100)
    assert not hasattr(iterator, "aclose")
    service = CloneService(SimpleNamespace(bot_client=bot, user_client=bot), db)
    progress_updates = []

    monkeypatch.setattr(
        "app.services.clone_service.mutate_media_file_md5",
        lambda file_path, _mime_type, _workdir: file_path,
    )

    result = await service.clone_topic_history(
        source_chat_id=-100001,
        topic_id=100,
        target_channel=-100777,
        start_message_id=100,
        end_message_id=102,
        progress_hook=lambda checkpoint: _collect_progress(progress_updates, checkpoint),
    )

    assert result["cloned"] == 2
    assert result["last_cloned_message_id"] == 102
    assert len(bot.send_message_calls) == 1
    assert bot.send_message_calls[0]["message"] == "文本消息"
    assert len(bot.send_file_calls) == 1
    assert isinstance(bot.send_file_calls[0]["file"], InputMediaUploadedPhoto)
    assert progress_updates[-1] == 102


@pytest.mark.asyncio
async def test_clone_topic_history_with_non_aclose_iterator_stop_path():
    db = DummyDB(md5_enabled=False)
    reply_to = SimpleNamespace(reply_to_top_id=100, forum_topic=False)
    first = build_message(101, text="第一条", reply_to=reply_to)
    second = build_message(102, text="第二条", reply_to=reply_to)
    bot = NonAcloseUserClient(history_messages=[first, second])
    service = CloneService(SimpleNamespace(bot_client=bot, user_client=bot), db)
    updates = []
    stop_state = {"stop": False}

    async def progress_hook(checkpoint: int) -> None:
        updates.append(checkpoint)
        stop_state["stop"] = True

    async def should_stop() -> bool:
        return stop_state["stop"]

    with pytest.raises(RuntimeError, match="任务已手动停止"):
        await service.clone_topic_history(
            source_chat_id=-100001,
            topic_id=100,
            target_channel=-100777,
            start_message_id=100,
            end_message_id=102,
            progress_hook=progress_hook,
            should_stop=should_stop,
            checkpoint_every_unit=True,
        )

    assert updates == [101]
    assert len(bot.send_message_calls) == 1
