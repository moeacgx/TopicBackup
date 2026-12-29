"""Bot 通知与频道探测文案统一管理。

通知类消息统一构造为 BotNotification：
- rich_html 用于 Telegram Bot API 的 sendRichMessage（Telegram 原生富文本文章），
  直接展示标题、短摘要与频道/话题链接，详细信息放在默认折叠的 <details><summary> 中；
- fallback_html 用于接口不支持 sendRichMessage 时降级 sendMessage(parse_mode=HTML)，
  详细信息使用 <blockquote expandable> 可展开引用。

所有动态字段统一转义，频道、话题与版本链接统一生成并校验，缺失时退回纯文本。
"""

import re
from dataclasses import dataclass
from html import escape

from app.services.telegram_links import (
    build_channel_url,
    build_link_html,
    build_topic_url,
    normalize_username,
)


APP_NAME = "TopicBackup"
MAX_ERROR_LENGTH = 500
MAX_TITLE_LENGTH = 120
MAX_SUMMARY_LENGTH = 240
MAX_LINK_LABEL_LENGTH = 80
MAX_MESSAGE_HTML_LENGTH = 4096
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,32}$")
_REPOSITORY_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


@dataclass(frozen=True)
class BotNotification:
    rich_html: str
    fallback_html: str

    def __str__(self) -> str:
        return self.fallback_html

    def __contains__(self, item: object) -> bool:
        text = str(item)
        return text in self.rich_html or text in self.fallback_html


def _normalize(value: object, default: str = "-") -> str:
    text = str(value if value not in (None, "") else default)
    return " ".join(text.split())


def _text(value: object, default: str = "-") -> str:
    return escape(_normalize(value, default), quote=False)


def _code(value: object, default: str = "-") -> str:
    return f"<code>{_text(value, default)}</code>"


def _truncate(value: object, limit: int = MAX_ERROR_LENGTH) -> str:
    text = _normalize(value, "未知错误")
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


def html_text(value: object, default: str = "-") -> str:
    """将任意文本安全转义为 Telegram HTML 文本。"""
    return _text(value, default)


def html_code(value: object, default: str = "-") -> str:
    """将任意文本安全转义后包裹为 Telegram HTML 行内代码。"""
    return _code(value, default)


def _message_block(title: str, fields: list[tuple[str, str]], footer: str = "") -> str:
    lines = [f"<b>{_text(title)}</b>", ""]
    for label, value in fields:
        lines.append(f"• <b>{_text(label)}：</b>{value}")
    if footer:
        lines.extend(["", _text(footer)])
    return "\n".join(lines)


def format_message(title: str, fields: list[tuple[str, str]], footer: str = "") -> str:
    """生成与通知一致的「标题 + 字段 + 结语」HTML 消息（用于 Bot 管理交互）。"""
    return _message_block(title, fields, footer)


def _valid_channel_id(value: object) -> int | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number != 0 else None


def _valid_topic_id(value: object) -> int | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _valid_username(value: object) -> str:
    username = normalize_username(value)
    return username if _USERNAME_RE.fullmatch(username) else ""


def _has_channel_id(value: object) -> bool:
    return _valid_channel_id(value) is not None


def _channel_link(
    label: str,
    chat_id: object,
    title: object,
    username: object = None,
) -> str:
    channel_id = _valid_channel_id(chat_id)
    public_username = _valid_username(username)
    if public_username or channel_id is not None:
        return build_link_html(build_channel_url(channel_id, public_username), label)
    return _text(f"{label}：{_truncate(title, MAX_LINK_LABEL_LENGTH)}") if title else ""


def _topic_link(
    *,
    source_chat_id: object,
    source_username: object,
    topic_id: object,
    topic_title: object,
) -> str:
    chat_id = _valid_channel_id(source_chat_id)
    public_username = _valid_username(source_username)
    topic = _valid_topic_id(topic_id)
    if topic is not None and (public_username or chat_id is not None):
        url = build_topic_url(chat_id, topic, public_username or None)
        return build_link_html(url, "源话题")
    if topic_title:
        return _text(f"源话题：{_truncate(topic_title, MAX_LINK_LABEL_LENGTH)}")
    return f"源话题 #{topic}" if topic else ""


def _safe_http_url(value: object) -> str:
    url = str(value or "").strip()
    if not url or any(ch.isspace() for ch in url):
        return ""
    low = url.lower()
    if not (low.startswith("https://") or low.startswith("http://")):
        return ""
    return url


def _version_link(release_url: object, repository: object) -> str:
    url = _safe_http_url(release_url)
    if not url:
        repo = str(repository or "").strip()
        if _REPOSITORY_RE.fullmatch(repo):
            url = f"https://github.com/{repo}/releases"
    if url:
        return build_link_html(url, "版本说明")
    return _text("版本说明")


def _with_subject(base: str, subject: object) -> str:
    text = _normalize(subject, "").strip()
    if not text:
        return base
    return f"{base} · {text}"


def _render_details_rich(details: list[tuple[str, str]]) -> str:
    lines = [
        f"<p><b>{_text(label)}：</b>{value}</p>" for label, value in details
    ]
    return (
        "<details>\n"
        "<summary><b>展开详情</b></summary>\n"
        + "\n".join(lines)
        + "\n</details>"
    )


def _render_details_fallback(details: list[tuple[str, str]]) -> str:
    lines = ["<blockquote expandable>", "<b>详细信息</b>"]
    for label, value in details:
        lines.append(f"<b>{_text(label)}：</b>{value}")
    lines.append("</blockquote>")
    return "\n".join(lines)


def render_notification(
    title: str,
    *,
    summary: str,
    links: list[str],
    details: list[tuple[str, str]] | None = None,
) -> BotNotification:
    """生成富文本通知文章及 sendMessage HTML 降级内容。"""
    title_html = _text(_truncate(title, MAX_TITLE_LENGTH))
    summary_text = str(summary or "").strip()
    summary_html = (
        _text(_truncate(summary, MAX_SUMMARY_LENGTH)) if summary_text else ""
    )
    link_html = " · ".join(part for part in links if part)
    detail_rows = list(details or [])

    def build(rows: list[tuple[str, str]]) -> tuple[str, str]:
        rich_parts = [f"<h3>{title_html}</h3>"]
        if summary_html:
            rich_parts.append(f"<p>{summary_html}</p>")
        if link_html:
            rich_parts.append(f"<p>{link_html}</p>")
        if rows:
            rich_parts.append(_render_details_rich(rows))

        fallback_lines = [f"<b>{title_html}</b>"]
        if summary_html:
            fallback_lines.extend(["", summary_html])
        if link_html:
            fallback_lines.extend(["", link_html])
        if rows:
            fallback_lines.extend(["", _render_details_fallback(rows)])
        return "\n".join(rich_parts), "\n".join(fallback_lines)

    rich_html, fallback_html = build(detail_rows)
    while detail_rows and max(len(rich_html), len(fallback_html)) > MAX_MESSAGE_HTML_LENGTH:
        detail_rows.pop()
        rich_html, fallback_html = build(detail_rows)
    if max(len(rich_html), len(fallback_html)) > MAX_MESSAGE_HTML_LENGTH:
        detail_rows = []
        link_html = ""
        summary_html = _text(_truncate(summary, 120)) if summary_text else ""
        rich_html, fallback_html = build(detail_rows)

    return BotNotification(rich_html=rich_html, fallback_html=fallback_html)


def _username_result_fields(username_result: dict | None) -> list[tuple[str, str]]:
    result = username_result if isinstance(username_result, dict) else {}
    if not result.get("attempted"):
        return []
    if result.get("ok"):
        username = str(result.get("username") or "").strip().lstrip("@")
        if not username:
            return []
        local_failed = result.get("local_saved") is False
        if result.get("changed"):
            fields = [
                (
                    "频道用户名",
                    f"已更新为 {_code('@' + username)}（共尝试 {_code(result.get('attempts') or 1)} 次）",
                )
            ]
        else:
            fields = [("频道用户名", f"保持 {_code('@' + username)}（无需修改）")]
        if local_failed:
            storage_error = _truncate(
                result.get("storage_error") or result.get("message") or "未知错误"
            )
            fields.append(
                (
                    "本地记录",
                    f"同步失败：{_text(storage_error)}（Telegram 已确认，后续只需补写数据库，不会再次请求改名）",
                )
            )
        return fields
    reason = _truncate(result.get("message") or "未知原因")
    return [
        (
            "频道用户名",
            f"未修改：{_text(reason)}（已保留原链接，备份与恢复不受影响）",
        )
    ]


def channel_username_notice(
    *,
    source_title: object,
    source_group_id: object,
    source_chat_id: object = None,
    source_username: object = None,
    topic_title: object,
    topic_id: object,
    channel_title: object,
    channel_chat_id: object,
    channel_username: object = None,
    username_result: dict | None = None,
) -> BotNotification:
    result = username_result if isinstance(username_result, dict) else {}
    ok = bool(result.get("ok"))
    changed = bool(result.get("changed"))
    local_failed = ok and result.get("local_saved") is False
    raw_attempts = result.get("attempts")
    try:
        attempts = int(raw_attempts or 0)
    except (TypeError, ValueError):
        attempts = 0
    new_username = str(result.get("username") or channel_username or "").strip().lstrip("@")
    previous_username = str(result.get("previous_username") or "").strip().lstrip("@")
    candidate = str(result.get("candidate") or "").strip().lstrip("@")

    base_title = "频道用户名已更新" if ok and changed else "频道用户名未变更"
    if ok and changed and new_username:
        summary = (
            f"Telegram 已确认新地址 @{new_username}，本地频道记录同步失败。"
            if local_failed
            else f"新地址已启用：@{new_username}。"
        )
    elif local_failed:
        summary = "频道用户名已确认，本地记录同步失败。"
    elif ok:
        summary = "当前频道用户名无需修改。"
    else:
        summary = "自动设置用户名未成功，已保留原频道链接。"

    links = [
        _channel_link(
            "当前频道",
            channel_chat_id,
            channel_title,
            new_username or channel_username,
        ),
        _topic_link(
            source_chat_id=source_chat_id,
            source_username=source_username,
            topic_id=topic_id,
            topic_title=topic_title,
        ),
    ]
    details: list[tuple[str, str]] = [("任务组", _text(source_title))]
    if previous_username:
        details.append(("原用户名", _code("@" + previous_username)))
    if ok and new_username:
        details.append(("新用户名", _code("@" + new_username)))
    elif not ok and candidate:
        details.append(("候选用户名", _code("@" + candidate)))
    if not ok and result.get("message"):
        details.append(("失败原因", _text(_truncate(result.get("message")))))
    if local_failed:
        storage_error = _truncate(
            result.get("storage_error") or result.get("message") or "未知错误"
        )
        details.append(("本地保存", f"失败：{_text(storage_error)}"))
        details.append(
            (
                "后续处理",
                "后续只补写本地数据库，无需再次改名。",
            )
        )
    details.extend(
        [
            ("尝试次数", _code(attempts)),
            ("任务组编号", _code(source_group_id)),
            ("话题编号", _code(topic_id)),
            ("频道编号", _code(channel_chat_id)),
        ]
    )
    return render_notification(
        _with_subject(base_title, topic_title),
        summary=summary,
        links=links,
        details=details,
    )


def channel_invalid_notice(
    *,
    trigger: str,
    source_title: object,
    source_group_id: object,
    source_chat_id: object = None,
    source_username: object = None,
    topic_title: object,
    topic_id: object,
    channel_title: object,
    channel_chat_id: object,
    channel_username: object = None,
    queue_id: object,
    reason: object = "",
) -> BotNotification:
    links = [
        _channel_link("旧频道", channel_chat_id, channel_title, channel_username),
        _topic_link(
            source_chat_id=source_chat_id,
            source_username=source_username,
            topic_id=topic_id,
            topic_title=topic_title,
        ),
    ]
    details: list[tuple[str, str]] = [("任务组", _text(source_title))]
    if str(reason or "").strip():
        details.append(("失效原因", _text(_truncate(reason))))
    details.extend(
        [
            ("发现方式", _text(trigger)),
            ("任务编号", f"#{_code(queue_id)}"),
            ("任务组编号", _code(source_group_id)),
            ("话题编号", _code(topic_id)),
            ("旧频道编号", _code(channel_chat_id)),
        ]
    )
    return render_notification(
        _with_subject("⚠️ 频道失效，已加入恢复队列", topic_title),
        summary="等待分配备用频道。",
        links=links,
        details=details,
    )


def recovery_completed_notice(
    *,
    queue_id: object,
    source_title: object,
    source_group_id: object,
    source_chat_id: object = None,
    source_username: object = None,
    topic_title: object,
    topic_id: object,
    old_channel_title: object,
    old_channel_id: object,
    old_channel_username: object = None,
    new_channel_title: object,
    new_channel_id: object,
    new_channel_username: object = None,
    clone_stats: dict,
    resumed_from: object,
    last_message_id: object,
    folder_status: str = "",
    range_text: object = "",
    checkpoint_continued: bool = True,
    username_result: dict | None = None,
) -> BotNotification:
    total = int(clone_stats.get("total") or 0)
    cloned = int(clone_stats.get("cloned") or 0)
    skipped = int(clone_stats.get("skipped") or 0)
    clone_summary = f"已克隆 {cloned} / 共 {total} / 跳过 {skipped}"
    if checkpoint_continued:
        clone_summary += f" / 断点续传自 #{resumed_from}"
    details: list[tuple[str, str]] = [
        ("任务组", _text(source_title)),
        ("任务编号", f"#{_code(queue_id)}"),
        ("克隆统计", _text(clone_summary)),
        ("最新断点", f"消息 #{_code(last_message_id)}"),
    ]
    if str(range_text or "").strip():
        details.append(("消息范围", _text(range_text)))
    details.extend(_username_result_fields(username_result))
    details.extend(
        [
            ("任务组编号", _code(source_group_id)),
            ("话题编号", _code(topic_id)),
            ("旧频道编号", _code(old_channel_id)),
            ("新频道编号", _code(new_channel_id)),
        ]
    )
    links = [
        _channel_link("新频道", new_channel_id, new_channel_title, new_channel_username),
        _channel_link("旧频道", old_channel_id, old_channel_title, old_channel_username),
        _topic_link(
            source_chat_id=source_chat_id,
            source_username=source_username,
            topic_id=topic_id,
            topic_title=topic_title,
        ),
    ]
    return render_notification(
        _with_subject("✅ 频道恢复完成", topic_title),
        summary=f"已恢复 {cloned} 条，跳过 {skipped} 条。{folder_status or ''}",
        links=links,
        details=details,
    )


def recovery_stopped_notice(
    *,
    queue_id: object,
    source_title: object,
    source_group_id: object,
    source_chat_id: object = None,
    source_username: object = None,
    topic_title: object,
    topic_id: object,
    checkpoint: object,
    reason: object = "",
    old_channel_title: object = None,
    old_channel_id: object = None,
    old_channel_username: object = None,
    new_channel_title: object = None,
    new_channel_id: object = None,
    new_channel_username: object = None,
    range_text: object = "",
    username_result: dict | None = None,
) -> BotNotification:
    details: list[tuple[str, str]] = [
        ("任务组", _text(source_title)),
        ("任务编号", f"#{_code(queue_id)}"),
    ]
    if reason:
        details.append(("停止原因", _text(_truncate(reason))))
    details.append(("最近断点", f"消息 #{_code(checkpoint)}"))
    if str(range_text or "").strip():
        details.append(("消息范围", _text(range_text)))
    details.extend(_username_result_fields(username_result))
    details.extend(
        [
            ("任务组编号", _code(source_group_id)),
            ("话题编号", _code(topic_id)),
        ]
    )
    if _has_channel_id(old_channel_id):
        details.append(("旧频道编号", _code(old_channel_id)))
    if _has_channel_id(new_channel_id):
        details.append(("新频道编号", _code(new_channel_id)))

    links = [
        _channel_link("新频道", new_channel_id, new_channel_title, new_channel_username),
        _channel_link("旧频道", old_channel_id, old_channel_title, old_channel_username),
        _topic_link(
            source_chat_id=source_chat_id,
            source_username=source_username,
            topic_id=topic_id,
            topic_title=topic_title,
        ),
    ]
    return render_notification(
        _with_subject("⏹️ 恢复任务已停止", topic_title),
        summary="任务已停止，可从断点继续。",
        links=links,
        details=details,
    )


def recovery_failed_notice(
    *,
    queue_id: object,
    source_title: object,
    source_group_id: object,
    source_chat_id: object = None,
    source_username: object = None,
    topic_title: object,
    topic_id: object,
    error_text: object,
    retry_count: object = None,
    max_retry: object = None,
    old_channel_title: object = None,
    old_channel_id: object = None,
    old_channel_username: object = None,
    new_channel_title: object = None,
    new_channel_id: object = None,
    new_channel_username: object = None,
    range_text: object = "",
    username_result: dict | None = None,
    last_message_id: object = None,
) -> BotNotification:
    details: list[tuple[str, str]] = [
        ("任务组", _text(source_title)),
        ("任务编号", f"#{_code(queue_id)}"),
        ("失败原因", _text(_truncate(error_text))),
    ]
    if retry_count is not None and max_retry is not None:
        details.append(("重试次数", _text(f"已尝试 {retry_count} / {max_retry} 次")))
    if last_message_id not in (None, ""):
        details.append(("最近断点", f"消息 #{_code(last_message_id)}"))
    if str(range_text or "").strip():
        details.append(("消息范围", _text(range_text)))
    details.extend(_username_result_fields(username_result))
    details.extend(
        [
            ("任务组编号", _code(source_group_id)),
            ("话题编号", _code(topic_id)),
        ]
    )
    if _has_channel_id(old_channel_id):
        details.append(("旧频道编号", _code(old_channel_id)))
    if _has_channel_id(new_channel_id):
        details.append(("新频道编号", _code(new_channel_id)))

    links = [
        _channel_link("新频道", new_channel_id, new_channel_title, new_channel_username),
        _channel_link("旧频道", old_channel_id, old_channel_title, old_channel_username),
        _topic_link(
            source_chat_id=source_chat_id,
            source_username=source_username,
            topic_id=topic_id,
            topic_title=topic_title,
        ),
    ]
    return render_notification(
        _with_subject("❌ 恢复任务失败", topic_title),
        summary="已停止自动重试，可在管理台继续执行或从头重跑。",
        links=links,
        details=details,
    )


def update_available_notice(
    *,
    current_version: object,
    latest_tag: object,
    repository: object,
    release_url: object = None,
    notes: object = "",
) -> BotNotification:
    details: list[tuple[str, str]] = [
        ("当前版本", _code(current_version)),
        ("可用版本", _code(latest_tag)),
        ("更新源", _text(repository)),
    ]
    if notes:
        details.append(("更新日志", _text(_truncate(notes, 500))))
    return render_notification(
        _with_subject("🆕 发现新版本", APP_NAME),
        summary=f"{current_version} → {latest_tag}，可在系统设置中更新。",
        links=[_version_link(release_url, repository)],
        details=details,
    )


def channel_probe_message(timestamp: str) -> str:
    return f"{APP_NAME} 频道可用性探测 · {timestamp}"
