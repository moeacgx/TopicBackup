import pytest

from app.services.recovery_ranges import (
    clone_bounds_for_job,
    recovery_range_text,
    validate_backfill_range,
)


def test_validate_backfill_range_all_and_from_to_latest():
    assert validate_backfill_range("all", 0, None, 14820) == ("all", 0, 14820)
    assert validate_backfill_range("from_to_latest", 1200, None, 14820) == (
        "from_to_latest",
        1200,
        14820,
    )
    assert validate_backfill_range("from_to_latest", "0", None, 14820) == (
        "from_to_latest",
        0,
        14820,
    )


def test_validate_backfill_range_specific_range_inclusive_boundaries():
    assert validate_backfill_range("range", 1200, 1500, 14820) == ("range", 1200, 1500)
    # 起止相同允许只回补一条。
    assert validate_backfill_range("range", 1500, 1500, 14820) == ("range", 1500, 1500)
    # 起始 0 表示从头。
    assert validate_backfill_range("range", 0, 1500, 14820) == ("range", 0, 1500)
    # 结束等于创建时最新消息 ID 允许。
    assert validate_backfill_range("range", 1200, 14820, 14820) == (
        "range",
        1200,
        14820,
    )


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("invalid", 0, None, 100), "回补方式无效"),
        (("all", 0, None, 0), "暂无可用消息"),
        (("range", -1, 100, 150), "起始 ID 请输入 0 或正整数"),
        (("range", "abc", 100, 150), "起始 ID 请输入 0 或正整数"),
        (("range", 100, 0, 150), "结束 ID 请输入正整数"),
        (("range", 100, None, 150), "结束 ID 请输入正整数"),
        (("range", 200, 100, 150), "起始 ID 不能大于结束 ID"),
        (("range", 100, 160, 150), "所选范围超过当前最新消息 #150"),
        (("from_to_latest", 200, None, 150), "起始 ID 不能大于结束 ID"),
        (("range", True, 100, 150), "起始 ID 请输入 0 或正整数"),
    ],
)
def test_validate_backfill_range_errors_are_chinese(args, message):
    with pytest.raises(ValueError) as exc_info:
        validate_backfill_range(*args)
    assert message in str(exc_info.value)


def test_clone_bounds_for_job_modes():
    assert clone_bounds_for_job({}) == (0, None)
    assert clone_bounds_for_job({"range_mode": "auto", "last_cloned_message_id": 50}) == (
        50,
        None,
    )
    assert clone_bounds_for_job(
        {"range_mode": "all", "range_start": 0, "range_end": 14820}
    ) == (0, 14820)
    assert clone_bounds_for_job(
        {"range_mode": "range", "range_start": 1200, "range_end": 1500}
    ) == (1199, 1500)
    assert clone_bounds_for_job(
        {
            "range_mode": "range",
            "range_start": 1200,
            "range_end": 1500,
            "last_cloned_message_id": 1300,
        }
    ) == (1300, 1500)
    assert clone_bounds_for_job(
        {"range_mode": "from_to_latest", "range_start": 500, "range_end": 900}
    ) == (499, 900)


def test_recovery_range_text_labels():
    assert "自动恢复" in recovery_range_text({})
    assert recovery_range_text({"range_mode": "all", "range_start": 0, "range_end": 999}) == (
        "最早消息 至 #999（全部历史）"
    )
    assert recovery_range_text({"range_mode": "range", "range_start": 1200, "range_end": 1500}) == (
        "#1200 至 #1500"
    )
    assert recovery_range_text(
        {"range_mode": "range", "range_start": 0, "range_end": 1500}
    ) == "最早消息 至 #1500"
    assert recovery_range_text(
        {"range_mode": "from_to_latest", "range_start": 500, "range_end": 900}
    ) == "#500 至 #900（创建时最新）"
