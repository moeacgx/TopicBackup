"""Bot 通知与频道探测文案统一管理。

通知类消息统一构造为 BotNotification：
- rich_html 用于 Telegram Bot API 的 sendRichMessage（富文本消息）；
- fallback_html 用于接口不支持 sendRichMessage 时降级 sendMessage(parse_mode=HTML)。

主要信息直接显示，ID、克隆统计、错误详情等次要信息放入可折叠引用块。
所有动态字段统一转义，所有频道/话题链接由 telegram_links 公共工具生成。
"""

from dataclasses import dataclass
from html import escape

from app.services.telegram_links import (
    build_channel_link,
    build_link_html,
    build_topic_link,
)


APP_NAME = "TopicBackup"
MAX_ERROR_LENGTH = 500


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


def render_notification(
    title: str,
    main_fields: list[tuple[str, str]],
    detail_fields: list[tuple[str, str]] | None = None,
    footer: str = "",
) -> BotNotification:
    """生成富文本通知及 sendMessage HTML 降级内容。"""
    details = detail_fields or []

    rich_parts = [f"<h3>{_text(title)}</h3>"]
    for label, value in main_fields:
        rich_parts.append(f"<p><b>{_text(label)}：</b>{value}</p>")
    if details:
        detail_lines = ["<b>详细信息</b>"]
        for label, value in details:
            detail_lines.append(f"<br><b>{_text(label)}：</b>{value}")
        rich_parts.append(f"<blockquote expandable>{''.join(detail_lines)}</blockquote>")
    if footer:
        rich_parts.append(f"<p>{_text(footer)}</p>")
    rich_html = "\n".join(rich_parts)

    fallback_lines = [f"<b>{_text(title)}</b>", ""]
    for label, value in main_fields:
        fallback_lines.append(f"<b>{_text(label)}：</b>{value}")
    if details:
        fallback_lines.extend(["", "<blockquote expandable>"])
        fallback_lines.append("<b>详细信息</b>")
        for label, value in details:
            fallback_lines.append(f"<b>{_text(label)}：</b>{value}")
        fallback_lines.append("</blockquote>")
    if footer:
        fallback_lines.extend(["", _text(footer)])
    fallback_html = "\n".join(fallback_lines)

    return BotNotification(rich_html=rich_html, fallback_html=fallback_html)


def _topic_link(
    *,
    source_chat_id: object,
    source_username: object,
    topic_id: object,
    topic_title: object,
) -> str:
    if source_chat_id in (None, "") and not str(source_username or "").strip():
        return _text(topic_title)
    return build_topic_link(source_chat_id, topic_id, topic_title, source_username)


def _has_channel_id(value: object) -> bool:
    if value in (None, ""):
        return False
    try:
        return int(value) != 0
    except (TypeError, ValueError):
        return bool(str(value).strip())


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
) -> BotNotification:
    return render_notification(
        "⚠️ 频道失效，已加入恢复队列",
        [
            ("任务组", _text(source_title)),
            (
                "话题",
                _topic_link(
                    source_chat_id=source_chat_id,
                    source_username=source_username,
                    topic_id=topic_id,
                    topic_title=topic_title,
                ),
            ),
            (
                "旧频道",
                build_channel_link(channel_chat_id, channel_title, channel_username),
            ),
            ("状态", f"已加入恢复队列 #{_code(queue_id)}"),
        ],
        [
            ("发现方式", _text(trigger)),
            ("任务组编号", _code(source_group_id)),
            ("话题编号", _code(topic_id)),
            ("旧频道编号", _code(channel_chat_id)),
            ("恢复任务编号", f"#{_code(queue_id)}"),
        ],
        "系统会自动分配备用频道并恢复历史消息，可在管理台查看进度。",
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
    range_text: object = "",
    checkpoint_continued: bool = True,
) -> BotNotification:
    total = int(clone_stats.get("total") or 0)
    cloned = int(clone_stats.get("cloned") or 0)
    skipped = int(clone_stats.get("skipped") or 0)
    clone_summary = f"已克隆 {cloned} / 共 {total} / 跳过 {skipped}"
    if checkpoint_continued:
        clone_summary += f" / 断点续传自 #{resumed_from}"
    details: list[tuple[str, str]] = [
        ("任务编号", f"#{_code(queue_id)}"),
        (
            "克隆统计",
            _text(clone_summary),
        ),
        ("最新断点", f"消息 #{_code(last_message_id)}"),
    ]
    if str(range_text or "").strip():
        details.append(("消息范围", _text(range_text)))
    details.extend(
        [
            ("任务组编号", _code(source_group_id)),
            ("话题编号", _code(topic_id)),
            ("旧频道编号", _code(old_channel_id)),
            ("新频道编号", _code(new_channel_id)),
        ]
    )
    return render_notification(
        "✅ 频道恢复完成",
        [
            ("任务组", _text(source_title)),
            (
                "话题",
                _topic_link(
                    source_chat_id=source_chat_id,
                    source_username=source_username,
                    topic_id=topic_id,
                    topic_title=topic_title,
                ),
            ),
            (
                "旧频道",
                build_channel_link(old_channel_id, old_channel_title, old_channel_username),
            ),
            (
                "新频道",
                build_channel_link(new_channel_id, new_channel_title, new_channel_username),
            ),
            ("状态", "恢复完成"),
        ],
        details,
        "旧频道封禁记录与已完成的恢复任务已自动清理。",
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
) -> BotNotification:
    details = [
        ("任务编号", f"#{_code(queue_id)}"),
        ("断点位置", f"消息 #{_code(checkpoint)}"),
    ]
    if str(range_text or "").strip():
        details.append(("消息范围", _text(range_text)))
    if reason:
        details.append(("停止原因", _text(_truncate(reason))))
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
    main_fields: list[tuple[str, str]] = [
        ("任务组", _text(source_title)),
        (
            "话题",
            _topic_link(
                source_chat_id=source_chat_id,
                source_username=source_username,
                topic_id=topic_id,
                topic_title=topic_title,
            ),
        ),
    ]
    if _has_channel_id(old_channel_id):
        main_fields.append(
            (
                "旧频道",
                build_channel_link(old_channel_id, old_channel_title, old_channel_username),
            )
        )
    if _has_channel_id(new_channel_id):
        main_fields.append(
            (
                "新频道",
                build_channel_link(new_channel_id, new_channel_title, new_channel_username),
            )
        )
    main_fields.append(("状态", "已停止"))
    return render_notification(
        "⏹️ 恢复任务已停止",
        main_fields,
        details,
        "已保留断点，可在管理台继续执行或从头重跑。",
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
) -> BotNotification:
    details = [("任务编号", f"#{_code(queue_id)}")]
    if str(range_text or "").strip():
        details.append(("消息范围", _text(range_text)))
    if retry_count is not None and max_retry is not None:
        details.append(("重试情况", _text(f"已尝试 {retry_count} / {max_retry} 次")))
    details.extend(
        [
            ("失败原因", _text(_truncate(error_text))),
            ("任务组编号", _code(source_group_id)),
            ("话题编号", _code(topic_id)),
        ]
    )
    if _has_channel_id(old_channel_id):
        details.append(("旧频道编号", _code(old_channel_id)))
    if _has_channel_id(new_channel_id):
        details.append(("新频道编号", _code(new_channel_id)))
    main_fields: list[tuple[str, str]] = [
        ("任务组", _text(source_title)),
        (
            "话题",
            _topic_link(
                source_chat_id=source_chat_id,
                source_username=source_username,
                topic_id=topic_id,
                topic_title=topic_title,
            ),
        ),
    ]
    if _has_channel_id(old_channel_id):
        main_fields.append(
            (
                "旧频道",
                build_channel_link(old_channel_id, old_channel_title, old_channel_username),
            )
        )
    if _has_channel_id(new_channel_id):
        main_fields.append(
            (
                "新频道",
                build_channel_link(new_channel_id, new_channel_title, new_channel_username),
            )
        )
    main_fields.append(("状态", "恢复失败"))
    return render_notification(
        "❌ 恢复任务失败",
        main_fields,
        details,
        "可在管理台查看失败原因，修正后继续执行或从头重跑。",
    )


def update_available_notice(
    *,
    current_version: object,
    latest_tag: object,
    repository: object,
    release_url: object = None,
    notes: object = "",
) -> BotNotification:
    details = [("更新仓库", _text(repository))]
    if release_url:
        details.append(
            ("发布页面", build_link_html(str(release_url), "查看发布页面"))
        )
    if notes:
        details.append(("更新日志", _text(_truncate(notes, 500))))
    return render_notification(
        "🆕 发现新版本",
        [
            ("当前版本", _code(current_version)),
            ("最新版本", _code(latest_tag)),
            ("状态", "发现新版本，请前往更新中心升级"),
        ],
        details,
        "请前往管理台「更新中心」下载并重启升级。",
    )


def channel_probe_message(timestamp: str) -> str:
    return f"{APP_NAME} 频道可用性探测 · {timestamp}"
