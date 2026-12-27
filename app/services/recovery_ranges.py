from typing import Any, Mapping

RANGE_MODE_AUTO = "auto"
RANGE_MODE_ALL = "all"
RANGE_MODE_RANGE = "range"
RANGE_MODE_FROM_TO_LATEST = "from_to_latest"
VALID_RANGE_MODES = {
    RANGE_MODE_AUTO,
    RANGE_MODE_ALL,
    RANGE_MODE_RANGE,
    RANGE_MODE_FROM_TO_LATEST,
}
FIXED_BACKFILL_MODES = {
    RANGE_MODE_ALL,
    RANGE_MODE_RANGE,
    RANGE_MODE_FROM_TO_LATEST,
}


def _parse_non_negative_id(raw: Any, error_message: str) -> int:
    if isinstance(raw, bool):
        raise ValueError(error_message)
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, str) and raw.strip().isdigit():
        value = int(raw.strip())
    else:
        raise ValueError(error_message)
    if value < 0:
        raise ValueError(error_message)
    return value


def _parse_positive_id(raw: Any, error_message: str) -> int:
    value = _parse_non_negative_id(raw, error_message)
    if value < 1:
        raise ValueError(error_message)
    return value


def validate_backfill_range(
    mode: Any,
    start_message_id: Any,
    end_message_id: Any,
    latest_message_id: Any,
) -> tuple[str, int, int]:
    normalized_mode = str(mode or "").strip().lower()
    if normalized_mode not in FIXED_BACKFILL_MODES:
        raise ValueError("回补方式无效，仅支持全部历史、指定区间或从指定 ID 到最新")

    try:
        latest = int(latest_message_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("无法获取话题最新消息 ID") from exc
    if latest <= 0:
        raise ValueError("该话题暂无可用消息，无法回补")

    if normalized_mode == RANGE_MODE_ALL:
        return normalized_mode, 0, latest

    if normalized_mode == RANGE_MODE_FROM_TO_LATEST:
        start = _parse_non_negative_id(start_message_id, "起始 ID 请输入 0 或正整数。")
        if start > latest:
            raise ValueError("起始 ID 不能大于结束 ID。")
        return normalized_mode, start, latest

    start = _parse_non_negative_id(start_message_id, "起始 ID 请输入 0 或正整数。")
    end = _parse_positive_id(end_message_id, "结束 ID 请输入正整数。")
    if start > end:
        raise ValueError("起始 ID 不能大于结束 ID。")
    if end > latest:
        raise ValueError(f"所选范围超过当前最新消息 #{latest}。")
    return normalized_mode, start, end


def normalize_recovery_range(item: Mapping[str, Any]) -> tuple[str, int, int | None]:
    mode = str(item.get("range_mode") or RANGE_MODE_AUTO).strip().lower()
    if mode not in VALID_RANGE_MODES:
        mode = RANGE_MODE_AUTO
    try:
        start = max(0, int(item.get("range_start") or 0))
    except (TypeError, ValueError):
        start = 0
    raw_end = item.get("range_end")
    end: int | None
    if raw_end in (None, "", 0, "0"):
        end = None
    else:
        try:
            parsed_end = int(raw_end)
        except (TypeError, ValueError):
            parsed_end = 0
        end = parsed_end if parsed_end > 0 else None
    if mode != RANGE_MODE_AUTO and end is None:
        mode = RANGE_MODE_AUTO
        start = 0
    return mode, start, end


def recovery_range_text(item: Mapping[str, Any]) -> str:
    mode, start, end = normalize_recovery_range(item)
    if mode == RANGE_MODE_AUTO or end is None:
        return "自动恢复（从断点至最新消息）"
    start_label = "最早消息" if start == 0 else f"#{start}"
    if mode == RANGE_MODE_ALL:
        return f"{start_label} 至 #{end}（全部历史）"
    if mode == RANGE_MODE_RANGE:
        return f"{start_label} 至 #{end}"
    return f"{start_label} 至 #{end}（创建时最新）"


def clone_bounds_for_job(item: Mapping[str, Any]) -> tuple[int, int | None]:
    """返回传给 clone_topic_history 的 (start_message_id, end_message_id)。

    start_message_id 沿用历史语义：作为 exclusive 下界（断点）。
    """
    mode, start, end = normalize_recovery_range(item)
    try:
        checkpoint = max(0, int(item.get("last_cloned_message_id") or 0))
    except (TypeError, ValueError):
        checkpoint = 0
    if mode == RANGE_MODE_AUTO or end is None:
        return checkpoint, None
    if checkpoint > 0:
        return checkpoint, end
    return max(start - 1, 0), end


def is_fixed_backfill_job(item: Mapping[str, Any]) -> bool:
    mode, _, end = normalize_recovery_range(item)
    return mode in FIXED_BACKFILL_MODES and end is not None
