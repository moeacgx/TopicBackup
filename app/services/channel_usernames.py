"""话题自动设置频道用户名的规则校验、候选生成与错误说明。"""

from __future__ import annotations

import re
import secrets
import time
from collections.abc import Callable, Mapping
from contextlib import asynccontextmanager
from typing import Any


DEFAULT_USERNAME_PATTERN = "{字母}{数字}"
_LEGACY_DEMO_PATTERN = "habit{字母:3}{数字:4}{时间戳}"
DEFAULT_AUTO_USERNAME_RETRIES = 3
MAX_AUTO_USERNAME_RETRIES = 10
MAX_USERNAME_PATTERN_LENGTH = 160

_PLACEHOLDER_RE = re.compile(r"\{(字母|数字)(?::([1-9][0-9]?))?\}|\{时间戳\}")
_FINAL_USERNAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]*$")
_LETTERS = "abcdefghijklmnopqrstuvwxyz"
_DIGITS = "0123456789"


class UsernameRuleError(ValueError):
    """自动用户名规则不合法。"""


def default_username_rule() -> dict[str, Any]:
    return {
        "enabled": False,
        "pattern": DEFAULT_USERNAME_PATTERN,
        "retries": DEFAULT_AUTO_USERNAME_RETRIES,
    }


def _parse_retries(value: Any, *, fallback: int = DEFAULT_AUTO_USERNAME_RETRIES) -> int:
    if value is None:
        return fallback
    if isinstance(value, bool):
        raise UsernameRuleError("重名重试次数需为 0 到 10 的整数")
    if isinstance(value, int):
        retries = value
    elif isinstance(value, str) and re.fullmatch(r"-?[0-9]+", value.strip()):
        retries = int(value.strip())
    else:
        raise UsernameRuleError("重名重试次数需为 0 到 10 的整数")
    if retries < 0 or retries > MAX_AUTO_USERNAME_RETRIES:
        raise UsernameRuleError(
            f"重名重试次数需为 0 到 {MAX_AUTO_USERNAME_RETRIES} 次"
        )
    return retries


def _validate_final_username(name: str) -> None:
    if not _FINAL_USERNAME_RE.fullmatch(name) or name.endswith("_") or "__" in name:
        raise UsernameRuleError("用英文字母开头，仅用字母、数字和单个下划线，末尾不能是下划线")
    if len(name) < 5 or len(name) > 32:
        raise UsernameRuleError(f"生成后为 {len(name)} 位，长度应为 5 到 32 位")


def _normalize_pattern(pattern: str) -> str:
    text = pattern.strip()
    return DEFAULT_USERNAME_PATTERN if text == _LEGACY_DEMO_PATTERN else text


def _expand_username_pattern(pattern: str) -> str:
    # 默认组合需要达到 Telegram 的最低长度，其他自定义模板沿用原有位数规则。
    if pattern == DEFAULT_USERNAME_PATTERN:
        return "{字母:3}{数字:4}"
    return pattern


def _render_sample(pattern: str, seconds: int) -> tuple[str, int]:
    placeholder_count = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal placeholder_count
        placeholder_count += 1
        token = match.group(0)
        if token == "{时间戳}":
            return str(int(seconds))
        count = int(match.group(2) or 1)
        char = "a" if match.group(1) == "字母" else "0"
        return char * count

    rendered = _PLACEHOLDER_RE.sub(replace, _expand_username_pattern(pattern))
    if "{" in rendered or "}" in rendered:
        raise UsernameRuleError("变量格式有误，可点击上方按钮插入变量")
    return rendered, placeholder_count


def validate_username_rule(
    rule: Mapping[str, Any] | None,
    *,
    now_seconds: int | None = None,
) -> None:
    """按 Telegram 用户名规则校验模板、重试次数和生成后的长度/格式。"""
    data = rule or {}
    pattern = str(data.get("pattern") if data.get("pattern") is not None else "").strip()
    retries = _parse_retries(data.get("retries"))
    if not pattern:
        raise UsernameRuleError("请填写用户名模板")
    if len(pattern) > MAX_USERNAME_PATTERN_LENGTH:
        raise UsernameRuleError(
            f"用户名模板不能超过 {MAX_USERNAME_PATTERN_LENGTH} 个字符"
        )

    seconds = int(now_seconds) if now_seconds is not None else int(time.time())
    sample, placeholder_count = _render_sample(pattern, seconds)
    if placeholder_count == 0 and retries != 0:
        raise UsernameRuleError("固定名称请将重名重试设为 0 次")
    _validate_final_username(sample)


def validate_username_preview(pattern: str, candidate: str) -> None:
    """首个候选使用面板确认的预览，按已校验的模板核对变量及固定文本。"""
    _validate_final_username(candidate)
    expanded = _expand_username_pattern(pattern)
    parts = []
    offset = 0
    for match in _PLACEHOLDER_RE.finditer(expanded):
        parts.append(re.escape(expanded[offset:match.start()]))
        if match.group(0) == "{时间戳}":
            parts.append("[0-9]{10}")
        else:
            alphabet = "[a-z]" if match.group(1) == "字母" else "[0-9]"
            parts.append(alphabet + "{" + (match.group(2) or "1") + "}")
        offset = match.end()
    parts.append(re.escape(expanded[offset:]))
    if not re.fullmatch("".join(parts), candidate):
        raise UsernameRuleError("用户名与模板不匹配，请重新生成预览")


def normalize_username_rule(
    *,
    enabled: bool | None = None,
    pattern: str | None = None,
    retries: Any = None,
    current: Mapping[str, Any] | None = None,
    now_seconds: int | None = None,
) -> dict[str, Any]:
    """合并已有规则并按需校验，返回可持久化的规则结构。"""
    base = topic_username_rule(current)
    is_enabled = base["enabled"] if enabled is None else bool(enabled)
    raw_pattern = base["pattern"] if pattern is None else pattern
    if raw_pattern is None:
        text = ""
    elif isinstance(raw_pattern, str):
        text = _normalize_pattern(raw_pattern)
    else:
        raise UsernameRuleError("用户名模板必须是文本")
    if len(text) > MAX_USERNAME_PATTERN_LENGTH:
        raise UsernameRuleError(
            f"用户名模板不能超过 {MAX_USERNAME_PATTERN_LENGTH} 个字符"
        )
    parsed_retries = _parse_retries(
        retries,
        fallback=base["retries"],
    )
    normalized = {
        "enabled": is_enabled,
        "pattern": text,
        "retries": parsed_retries,
    }
    if is_enabled:
        validate_username_rule(normalized, now_seconds=now_seconds)
    return normalized


def topic_username_rule(topic: Mapping[str, Any] | None) -> dict[str, Any]:
    data = topic or {}
    raw_enabled = data.get("auto_username_enabled", 0)
    if isinstance(raw_enabled, str):
        enabled = raw_enabled.strip().lower() in {"1", "true", "yes", "on"}
    else:
        enabled = bool(raw_enabled)

    raw_pattern = data.get("auto_username_pattern", None)
    if raw_pattern is None:
        pattern = DEFAULT_USERNAME_PATTERN
    else:
        pattern = _normalize_pattern(str(raw_pattern))

    try:
        retries = _parse_retries(data.get("auto_username_retries"))
    except UsernameRuleError:
        retries = DEFAULT_AUTO_USERNAME_RETRIES
    return {"enabled": enabled, "pattern": pattern, "retries": retries}


def _replace_runtime_tokens(
    pattern: str,
    seconds: int,
    chooser: Callable[[str], str],
) -> str:
    def replace(match: re.Match[str]) -> str:
        if match.group(0) == "{时间戳}":
            return str(int(seconds))
        count = int(match.group(2) or 1)
        chars = _LETTERS if match.group(1) == "字母" else _DIGITS
        return "".join(chooser(chars) for _ in range(count))

    rendered = _PLACEHOLDER_RE.sub(replace, _expand_username_pattern(pattern))
    if "{" in rendered or "}" in rendered:
        raise UsernameRuleError("变量格式有误，可点击上方按钮插入变量")
    return rendered


def render_username_candidate(
    rule: Mapping[str, Any],
    *,
    seconds: int,
    avoid: set[str] | None = None,
    chooser: Callable[[str], str] | None = None,
) -> str:
    """生成符合规则且不重复的候选用户名。"""
    pattern = str((rule or {}).get("pattern") or "").strip()
    if not pattern:
        raise UsernameRuleError("请填写用户名模板")
    used = avoid or set()
    pick = chooser or secrets.choice
    for _ in range(80):
        candidate = _replace_runtime_tokens(pattern, int(seconds), pick)
        _validate_final_username(candidate)
        if candidate not in used:
            return candidate
        if not _PLACEHOLDER_RE.search(pattern):
            break
    raise UsernameRuleError("没有可用的不同候选名，请调整模板或重试次数")


def is_username_occupied_error(exc: BaseException) -> bool:
    name = type(exc).__name__.lower()
    text = str(exc or "").lower()
    if "usernameoccupied" in name:
        return True
    if "usernamenotoccupied" in name:
        return False
    return (
        "username_occupied" in text
        or "username is already taken" in text
        or "username is occupied" in text
    )


def describe_username_error(exc: BaseException) -> tuple[str, str]:
    """返回 (原因代码, 可直接展示的中文原因)。仅占用错误允许重试。"""
    name = type(exc).__name__
    low_name = name.lower()
    raw_text = str(exc or "").strip()
    low = raw_text.lower()

    if is_username_occupied_error(exc):
        return "occupied", "用户名已被占用"
    if "usernamenotmodified" in low_name or "username_not_modified" in low:
        return "not_modified", "频道用户名已是目标值"
    if "floodwait" in low_name or "flood_wait" in low or "too many requests" in low:
        seconds = getattr(exc, "seconds", None)
        if seconds is None:
            matched = re.search(r"retry after\s+([0-9]+)", low)
            seconds = int(matched.group(1)) if matched else None
        if seconds:
            return "flood_wait", f"Telegram 限流，请 {int(seconds)} 秒后重试"
        return "flood_wait", "Telegram 限流，请稍后重试"
    if (
        "channelsadminpublictoomuch" in low_name
        or "channelsadminlocatedtoomuch" in low_name
        or "too many public channels" in low
        or "limit of public geogroups" in low
    ):
        return "public_limit", "公开频道用户名数量已达上限，请先将其他频道设为私有后再试"
    if "channelstoomuch" in low_name or "too many channels" in low:
        return "channel_limit", "账号加入的频道数量已达上限，无法修改频道用户名"
    if (
        "chatadminrequired" in low_name
        or "chatrestricted" in low_name
        or "chat_restricted" in low
        or "channelprivate" in low_name
        or "usernotparticipant" in low_name
        or "chatwriteforbidden" in low_name
        or "channelforbidden" in low_name
        or "chatforbidden" in low_name
        or "user_not_participant" in low
        or "chat_write_forbidden" in low
        or "chatinvalid" in low_name
        or "channelinvalid" in low_name
    ):
        return "permission", "权限不足，需要用户账号在该频道具备修改频道信息的管理员权限"
    if (
        "usernameinvalid" in low_name
        or "username_invalid" in low
        or "username is unacceptable" in low
    ):
        return "invalid", "用户名不符合 Telegram 规则或不可用"
    if "usernamepurchaseavailable" in low_name or "username_purchase_available" in low:
        return "purchase_required", "该用户名为 Telegram 保留或付费名称，无法直接设置"
    if (
        "not enough rights" in low
        or "have no rights" in low
        or "forbidden" in low
        or "permission" in low
    ):
        return "permission", "权限不足，无法修改频道用户名"
    if "username_not_occupied" in low or "usernamenotoccupied" in low_name:
        return "not_occupied", "该用户名当前未被占用，无法设置"
    message = raw_text.splitlines()[0].strip() if raw_text else "未知错误"
    return "other", f"修改频道用户名失败：{message[:300]}"


@asynccontextmanager
async def topic_lock_guard(db: Any, source_group_id: int, topic_id: int):
    """真实数据库按话题加锁；单元测试的轻量假库没有锁时直接放行。"""
    getter = getattr(db, "topic_lock", None)
    if callable(getter):
        async with getter(source_group_id, topic_id):
            yield
        return
    yield
