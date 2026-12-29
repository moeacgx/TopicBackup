"""Telegram 频道、群组与论坛话题链接生成工具。"""

from html import escape

from telethon import utils as telethon_utils


def normalize_username(value: object) -> str:
    raw = str(value or "").strip()
    if raw.startswith("https://t.me/"):
        raw = raw[len("https://t.me/") :]
    elif raw.startswith("http://t.me/"):
        raw = raw[len("http://t.me/") :]
    raw = raw.split("/", 1)[0].split("?", 1)[0].strip()
    return raw.lstrip("@")


def extract_public_username(entity: object) -> str:
    """从 Telethon/Telegram 实体中提取公开 username，没有则返回空字符串。"""
    if entity is None:
        return ""
    direct = getattr(entity, "username", None)
    if direct:
        return normalize_username(direct)
    usernames = getattr(entity, "usernames", None)
    if isinstance(usernames, (list, tuple)):
        for item in usernames:
            if hasattr(item, "active") and not item.active:
                continue
            username = getattr(item, "username", None) or (item if isinstance(item, str) else "")
            normalized = normalize_username(username)
            if normalized:
                return normalized
    return ""


def normalize_chat_internal_id(chat_id: object) -> str:
    raw = str(chat_id or "").strip()
    if not raw:
        return ""
    try:
        resolved_id, _peer_type = telethon_utils.resolve_id(int(raw))
        return str(resolved_id)
    except Exception:
        pass
    if raw.startswith("-100") and len(raw) > 4:
        return raw[4:]
    if raw.startswith("-"):
        return raw.lstrip("-")
    return raw


def build_channel_url(chat_id: object = None, username: object = None) -> str:
    public_username = normalize_username(username)
    if public_username:
        return f"https://t.me/{public_username}"
    return f"https://t.me/c/{normalize_chat_internal_id(chat_id)}"


def build_topic_url(
    chat_id: object,
    topic_id: object,
    username: object = None,
) -> str:
    topic_part = str(int(topic_id)) if str(topic_id).strip().isdigit() else str(topic_id).strip()
    return f"{build_channel_url(chat_id, username)}/{topic_part}"


def build_link_html(url: str, text: object) -> str:
    label = str(text if text not in (None, "") else url)
    return f'<a href="{escape(str(url), quote=True)}">{escape(label, quote=False)}</a>'


def build_channel_link(
    chat_id: object,
    title: object,
    username: object = None,
) -> str:
    url = build_channel_url(chat_id, username)
    label = title if title not in (None, "") else str(chat_id)
    return build_link_html(url, label)


def build_topic_link(
    chat_id: object,
    topic_id: object,
    title: object,
    username: object = None,
) -> str:
    url = build_topic_url(chat_id, topic_id, username)
    label = title if title not in (None, "") else f"话题 #{topic_id}"
    return build_link_html(url, label)
