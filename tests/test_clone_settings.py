from pathlib import Path

import pytest

from app.db import Database
from app.services.clone_runtime_settings import CloneSettingsService


@pytest.mark.asyncio
async def test_db_setting_roundtrip(tmp_path: Path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()

    await db.set_setting("sample.key", "sample-value")

    assert await db.get_setting("sample.key") == "sample-value"
    assert await db.get_setting("missing.key") is None


@pytest.mark.asyncio
async def test_db_batch_settings_snapshot(tmp_path: Path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()

    await db.set_settings({"batch.a": "1", "batch.b": "2"})

    assert await db.get_settings_map(["batch.a", "batch.b", "batch.missing"]) == {
        "batch.a": "1",
        "batch.b": "2",
    }


@pytest.mark.asyncio
async def test_clone_settings_defaults(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("FAST_TELETHON_CONNECTIONS", raising=False)
    db = Database(str(tmp_path / "test.db"))
    await db.init()

    service = CloneSettingsService(db)
    settings = await service.get_settings()

    assert settings.md5_mutation_enabled is False
    assert settings.download_group_concurrency == 2
    assert settings.realtime_retransfer_concurrency == 2
    assert settings.md5_mutation_concurrency == 1
    assert settings.upload_connections == 4
    assert settings.temp_cleanup_hours == 24


@pytest.mark.asyncio
async def test_clone_settings_invalid_raw_values_fallback_to_defaults(tmp_path: Path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()

    await db.set_setting(CloneSettingsService.KEY_MD5_MUTATION_ENABLED, "not-bool")
    await db.set_setting(CloneSettingsService.KEY_DOWNLOAD_GROUP_CONCURRENCY, "not-int")

    service = CloneSettingsService(db)
    settings = await service.get_settings()

    assert settings.md5_mutation_enabled is False
    assert settings.download_group_concurrency == 2


@pytest.mark.asyncio
async def test_clone_settings_update_roundtrip(tmp_path: Path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()

    service = CloneSettingsService(db)
    updated = await service.update_settings(md5_mutation_enabled=True, download_group_concurrency=4)

    assert updated.md5_mutation_enabled is True
    assert updated.download_group_concurrency == 4
    assert await db.get_setting(CloneSettingsService.KEY_MD5_MUTATION_ENABLED) == "1"
    assert await db.get_setting(CloneSettingsService.KEY_DOWNLOAD_GROUP_CONCURRENCY) == "4"


@pytest.mark.asyncio
async def test_performance_defaults_and_update_roundtrip(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("FAST_TELETHON_CONNECTIONS", raising=False)
    db = Database(str(tmp_path / "test.db"))
    await db.init()
    service = CloneSettingsService(db)

    config = await service.get_performance_config()
    assert config["profile"] == "balanced"
    assert config["base_profile"] == "balanced"
    assert config["values"] == {
        "history_download": 2,
        "realtime_retransfer": 2,
        "md5_mutation": 1,
        "upload_connections": 4,
    }
    assert config["cleanup_hours"] == 24
    assert config["md5_mutation_enabled"] is False

    updated = await service.update_performance_config(
        values={
            "history_download": 4,
            "realtime_retransfer": 4,
            "md5_mutation": 2,
            "upload_connections": 6,
        },
        cleanup_hours=48,
        md5_mutation_enabled=True,
        base_profile="high",
    )
    assert updated["profile"] == "high"
    assert updated["cleanup_hours"] == 48
    assert updated["md5_mutation_enabled"] is True

    runtime = await service.get_settings()
    assert runtime.md5_mutation_enabled is True
    assert runtime.download_group_concurrency == 4
    assert runtime.realtime_retransfer_concurrency == 4
    assert runtime.md5_mutation_concurrency == 2
    assert runtime.upload_connections == 6
    assert runtime.temp_cleanup_hours == 48

    # 旧接口只调整 MD5 与下载组并发时，其余性能参数保持不变。
    await service.update_settings(md5_mutation_enabled=False, download_group_concurrency=3)
    config_after = await service.get_performance_config()
    assert config_after["profile"] == "custom"
    assert config_after["base_profile"] == "high"
    assert config_after["values"] == {
        "history_download": 3,
        "realtime_retransfer": 4,
        "md5_mutation": 2,
        "upload_connections": 6,
    }
    assert config_after["md5_mutation_enabled"] is False


@pytest.mark.asyncio
async def test_performance_validation_rejects_out_of_range_values(tmp_path: Path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()
    service = CloneSettingsService(db)

    base_values = {
        "history_download": 2,
        "realtime_retransfer": 2,
        "md5_mutation": 1,
        "upload_connections": 4,
    }
    invalid_cases = [
        ({**base_values, "history_download": 0}, 24),
        ({**base_values, "history_download": 6}, 24),
        ({**base_values, "realtime_retransfer": 0}, 24),
        ({**base_values, "realtime_retransfer": 7}, 24),
        ({**base_values, "md5_mutation": 0}, 24),
        ({**base_values, "md5_mutation": 4}, 24),
        ({**base_values, "upload_connections": 0}, 24),
        ({**base_values, "upload_connections": 9}, 24),
        ({**base_values, "history_download": True}, 24),
        (base_values, 0),
        (base_values, 73),
    ]
    for values, cleanup_hours in invalid_cases:
        with pytest.raises(ValueError):
            await service.update_performance_config(
                values=values,
                cleanup_hours=cleanup_hours,
                md5_mutation_enabled=False,
                base_profile="balanced",
            )
    with pytest.raises(ValueError):
        await service.update_performance_config(
            values=base_values,
            cleanup_hours=24,
            md5_mutation_enabled=False,
            base_profile="invalid",
        )
    with pytest.raises(ValueError):
        await service.update_performance_config(
            values=base_values,
            cleanup_hours=24,
            md5_mutation_enabled="yes",
            base_profile="balanced",
        )


@pytest.mark.asyncio
async def test_performance_upload_connections_env_fallback(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("FAST_TELETHON_CONNECTIONS", "6")
    db = Database(str(tmp_path / "test.db"))
    await db.init()
    service = CloneSettingsService(db)

    runtime = await service.get_settings()
    assert runtime.upload_connections == 6

    await db.set_setting(CloneSettingsService.KEY_UPLOAD_CONNECTIONS, "bad")
    runtime2 = await service.get_settings()
    assert runtime2.upload_connections == 6

    monkeypatch.setenv("FAST_TELETHON_CONNECTIONS", "99")
    assert CloneSettingsService._default_upload_connections() == 8


@pytest.mark.asyncio
async def test_partial_settings_update_preserves_other_fields_and_notifies_listener(tmp_path: Path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()
    service = CloneSettingsService(db)
    events = []

    async def listener(runtime):
        events.append(runtime)

    service.add_update_listener(listener)
    await service.update_settings(
        md5_mutation_enabled=True,
        download_group_concurrency=4,
        realtime_retransfer_concurrency=5,
        md5_mutation_concurrency=3,
        upload_connections=8,
        temp_cleanup_hours=12,
        performance_profile="high",
    )
    assert len(events) == 1

    # 旧接口只传入 MD5 时不得覆盖其他性能参数。
    updated_md5 = await service.update_settings(md5_mutation_enabled=False)
    assert updated_md5.md5_mutation_enabled is False
    assert updated_md5.download_group_concurrency == 4
    assert updated_md5.realtime_retransfer_concurrency == 5
    assert updated_md5.md5_mutation_concurrency == 3
    assert updated_md5.upload_connections == 8
    assert updated_md5.temp_cleanup_hours == 12

    # 只传入下载组并发时不得覆盖 MD5 开关或其他参数。
    updated_concurrency = await service.update_settings(download_group_concurrency=3)
    assert updated_concurrency.md5_mutation_enabled is False
    assert updated_concurrency.download_group_concurrency == 3
    assert updated_concurrency.realtime_retransfer_concurrency == 5
    assert updated_concurrency.md5_mutation_concurrency == 3
    assert updated_concurrency.upload_connections == 8
    assert updated_concurrency.temp_cleanup_hours == 12
    assert len(events) == 3

    config = await service.get_performance_config()
    assert config["base_profile"] == "high"
    assert config["profile"] == "custom"
    assert config["values"] == {
        "history_download": 3,
        "realtime_retransfer": 5,
        "md5_mutation": 3,
        "upload_connections": 8,
    }


@pytest.mark.asyncio
async def test_performance_partial_update_only_touches_supplied_fields(tmp_path: Path):
    db = Database(str(tmp_path / "test.db"))
    await db.init()
    service = CloneSettingsService(db)
    await service.update_performance_config(
        values={
            "history_download": 4,
            "realtime_retransfer": 4,
            "md5_mutation": 2,
            "upload_connections": 6,
        },
        cleanup_hours=48,
        md5_mutation_enabled=True,
        base_profile="high",
    )
    # 模拟 Bot 在面板打开期间更新了 MD5 与下载组并发。
    await service.update_settings(md5_mutation_enabled=False, download_group_concurrency=5)

    updated = await service.update_performance_config(cleanup_hours=12)
    assert updated["cleanup_hours"] == 12
    assert updated["md5_mutation_enabled"] is False
    assert updated["values"] == {
        "history_download": 5,
        "realtime_retransfer": 4,
        "md5_mutation": 2,
        "upload_connections": 6,
    }
    assert updated["base_profile"] == "high"

    values_only = await service.update_performance_config(
        values={"history_download": 3}
    )
    assert values_only["values"]["history_download"] == 3
    assert values_only["values"]["realtime_retransfer"] == 4
    assert values_only["values"]["upload_connections"] == 6
    assert values_only["cleanup_hours"] == 12
    assert values_only["md5_mutation_enabled"] is False

    md5_only = await service.update_performance_config(md5_mutation_enabled=True)
    assert md5_only["md5_mutation_enabled"] is True
    assert md5_only["cleanup_hours"] == 12
    assert md5_only["values"]["history_download"] == 3

    with pytest.raises(ValueError, match="未知性能参数"):
        await service.update_performance_config(values={"unknown": 1})
    with pytest.raises(ValueError):
        await service.update_performance_config(values={"history_download": 0})
    with pytest.raises(ValueError):
        await service.update_performance_config(cleanup_hours=0)
