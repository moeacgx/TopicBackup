"""Bot 通知与频道探测文案统一管理。

所有发送到 Telegram 的通知都使用 Telegram HTML 解析模式，并通过本模块统一转义，
避免频道标题、话题标题或错误信息中的特殊字符破坏消息结构。
"""

from html import escape


APP_NAME = "TopicBackup"
MAX_ERROR_LENGTH = 500


def _normalize(value: object, default: str = "-") -> str:
    text = str(value if value not in (None, "") else default)
    return " ".join(text.split())


def _text(value: object, default: str = "-") -> str:
    return escape(_normalize(value, default), quote=False)


def _code(value: object, default: str = "-") -> str:
    return f"<code>{_text(value, default)}</code>"


def _link(url: object, label: str) -> str:
    raw = str(url or "").strip()
    if not raw.startswith(("https://", "http://")):
        return _text(label)
    return f'<a href="{escape(raw, quote=True)}">{_text(label)}</a>'


def _truncate(value: object, limit: int = MAX_ERROR_LENGTH) -> str:
    text = _normalize(value, "未知错误")
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


def _message_block(title: str, fields: list[tuple[str, str]], footer: str = "") -> str:
    lines = [f"<b>{_text(title)}</b>", ""]
    for label, value in fields:
        lines.append(f"• <b>{_text(label)}：</b>{value}")
    if footer:
        lines.extend(["", _text(footer)])
    return "\n".join(lines)


def html_text(value: object, default: str = "-") -> str:
    """将任意文本安全转义为 Telegram HTML 文本。"""
    return _text(value, default)


def html_code(value: object, default: str = "-") -> str:
    """将任意文本安全转义后包裹为 Telegram HTML 行内代码。"""
    return _code(value, default)


def format_message(title: str, fields: list[tuple[str, str]], footer: str = "") -> str:
    """生成与通知一致的「标题 + 字段 + 结语」HTML 消息。"""
    return _message_block(title, fields, footer)


def channel_invalid_notice(
    *,
    trigger: str,
    source_title: object,
    source_group_id: object,
    topic_title: object,
    topic_id: object,
    channel_title: object,
    channel_chat_id: object,
    queue_id: object,
) -> str:
    return _message_block(
        "⚠️ 频道失效，已加入恢复队列",
        [
            ("发现方式", _text(trigger)),
            (
                "任务组",
                f"{_text(source_title)}（ID：{_code(source_group_id)}）",
            ),
            (
                "话题",
                f"{_text(topic_title)}（话题 ID：{_code(topic_id)}）",
            ),
            (
                "旧频道",
                f"{_text(channel_title)}（{_code(channel_chat_id)}）",
            ),
            ("恢复任务", f"#{_code(queue_id)}"),
        ],
        "系统会自动分配备用频道并恢复历史消息，可在管理台查看进度。",
    )


def recovery_completed_notice(
    *,
    queue_id: object,
    source_title: object,
    source_group_id: object,
    topic_title: object,
    topic_id: object,
    old_channel_title: object,
    old_channel_id: object,
    new_channel_title: object,
    new_channel_id: object,
    clone_stats: dict,
    resumed_from: object,
    last_message_id: object,
) -> str:
    total = int(clone_stats.get("total") or 0)
    cloned = int(clone_stats.get("cloned") or 0)
    skipped = int(clone_stats.get("skipped") or 0)
    return _message_block(
        "✅ 频道恢复完成",
        [
            ("任务编号", f"#{_code(queue_id)}"),
            (
                "任务组",
                f"{_text(source_title)}（ID：{_code(source_group_id)}）",
            ),
            (
                "话题",
                f"{_text(topic_title)}（话题 ID：{_code(topic_id)}）",
            ),
            (
                "旧频道",
                f"{_text(old_channel_title)}（{_code(old_channel_id)}）",
            ),
            (
                "新频道",
                f"{_text(new_channel_title)}（{_code(new_channel_id)}）",
            ),
            ("克隆进度", f"共 {total} 条 · 成功 {cloned} 条 · 跳过 {skipped} 条"),
            ("恢复起点", f"消息 #{_code(resumed_from)}"),
            ("最新断点", f"消息 #{_code(last_message_id)}"),
        ],
        "旧频道封禁记录与已完成的恢复任务已自动清理。",
    )


def recovery_stopped_notice(
    *,
    queue_id: object,
    source_title: object,
    source_group_id: object,
    topic_title: object,
    topic_id: object,
    checkpoint: object,
) -> str:
    return _message_block(
        "⏹️ 恢复任务已停止",
        [
            ("任务编号", f"#{_code(queue_id)}"),
            (
                "任务组",
                f"{_text(source_title)}（ID：{_code(source_group_id)}）",
            ),
            (
                "话题",
                f"{_text(topic_title)}（话题 ID：{_code(topic_id)}）",
            ),
            ("断点位置", f"消息 #{_code(checkpoint)}"),
        ],
        "已保留断点，可在管理台继续执行或从头重跑。",
    )


def recovery_failed_notice(
    *,
    queue_id: object,
    source_title: object,
    source_group_id: object,
    topic_title: object,
    topic_id: object,
    error_text: object,
    retry_count: object = None,
    max_retry: object = None,
) -> str:
    fields = [
        ("任务编号", f"#{_code(queue_id)}"),
        (
            "任务组",
            f"{_text(source_title)}（ID：{_code(source_group_id)}）",
        ),
        (
            "话题",
            f"{_text(topic_title)}（话题 ID：{_code(topic_id)}）",
        ),
        ("失败原因", _text(_truncate(error_text))),
    ]
    if retry_count is not None and max_retry is not None:
        fields.append(("重试情况", f"已尝试 {_text(retry_count)} / {_text(max_retry)} 次"))
    return _message_block(
        "❌ 恢复任务失败",
        fields,
        "可在管理台查看失败原因，修正后继续执行或从头重跑。",
    )


def update_available_notice(
    *,
    current_version: object,
    latest_tag: object,
    repository: object,
    release_url: object = None,
) -> str:
    fields = [
        ("当前版本", _code(current_version)),
        ("最新版本", _code(latest_tag)),
        ("更新仓库", _text(repository)),
    ]
    if release_url:
        fields.append(("发布页面", _link(release_url, "查看发布页面")))
    return _message_block(
        "🆕 发现新版本",
        fields,
        "请前往管理台「更新中心」下载并重启升级。",
    )


def channel_probe_message(timestamp: str) -> str:
    return f"{APP_NAME} 频道可用性探测 · {timestamp}"
