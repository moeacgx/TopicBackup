"""Telegram Bot 管理交互文案与键盘。

所有交互消息沿用通知模块的「标题 + 字段 + 结语」HTML 风格，动态内容统一转义。
"""

from app.services.notification_messages import format_message, html_code, html_text


def inline_keyboard(rows: list[list[tuple[str, str]]]) -> dict:
    return {
        "inline_keyboard": [
            [{"text": label, "callback_data": data} for label, data in row]
            for row in rows
            if row
        ]
    }


def _truncate(value: object, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _account_detail(account: dict | None) -> str:
    if not account:
        return "暂无"
    parts = []
    if account.get("first_name"):
        parts.append(str(account["first_name"]))
    if account.get("username"):
        parts.append(f"@{account['username']}")
    if account.get("id"):
        parts.append(f"ID {account['id']}")
    return " · ".join(parts) if parts else "暂无"


def _back_main_row() -> list[tuple[str, str]]:
    return [("⬅️ 返回主菜单", "menu:main")]


def no_permission_text() -> str:
    return format_message(
        "⛔ 无权使用",
        [("说明", html_text("仅 Bot 管理员可以使用此 Bot 管理功能。"))],
    )


def admin_revoked_text() -> str:
    return format_message(
        "⚠️ 管理员权限已移除",
        [
            (
                "说明",
                html_text("你的 Bot 管理员权限已被移除，正在进行的登录或扫码流程已取消。"),
            ),
        ],
        "如需重新使用，请让管理员在 Web 面板“系统设置 → Bot 管理员”中重新添加。",
    )


def main_menu_text(name: str = "") -> str:
    fields = []
    if name:
        fields.append(("管理员", html_text(name)))
    fields.append(("说明", html_text("请选择要执行的操作。")))
    return format_message(
        "🤖 TopicBackup 管理台",
        fields,
        "使用 /menu 可随时打开主菜单，/cancel 取消当前登录。",
    )


def main_menu_keyboard() -> dict:
    return inline_keyboard(
        [
            [("📊 运行状态", "menu:status"), ("👤 账号状态", "menu:account")],
            [("📁 任务组管理", "menu:groups"), ("🔁 恢复队列", "menu:queue")],
            [("⚙️ 系统设置", "menu:settings"), ("🔄 更新中心", "menu:update")],
            [("🔐 账号登录", "login:menu")],
        ]
    )


def help_text() -> str:
    return format_message(
        "📖 命令说明",
        [
            ("/start、/menu", html_text("打开管理主菜单")),
            ("/status", html_text("查看运行状态")),
            ("/account", html_text("查看账号状态")),
            ("/login", html_text("登录 Telegram 用户账号")),
            ("/update", html_text("打开更新中心")),
            ("/cancel", html_text("取消当前登录流程")),
        ],
        "仅 Bot 管理员可以使用本 Bot；可在环境变量 ADMIN_IDS 或后台面板“系统设置 → Bot 管理员”中配置。",
    )


def help_keyboard() -> dict:
    return inline_keyboard([_back_main_row()])


def login_menu_text() -> str:
    return format_message(
        "🔐 Telegram 账号登录",
        [
            ("说明", html_text("请选择登录方式。登录与后台面板共用同一套 Telegram 用户会话。")),
            ("提示", html_text("登录过程超时后会自动取消，可随时发送 /cancel 取消。")),
        ],
        "手机号登录需输入验证码，开启两步验证的账号还需输入密码。",
    )


def login_menu_keyboard() -> dict:
    return inline_keyboard(
        [
            [("📱 手机号登录", "login:phone"), ("📷 扫码登录", "login:qr")],
            _back_main_row(),
        ]
    )


def login_phone_prompt_text() -> str:
    return format_message(
        "📱 手机号登录",
        [
            ("步骤", html_text("1 / 3 输入手机号")),
            ("说明", html_text("请发送包含国家区号的手机号，例如 +8613800000000。")),
        ],
        "发送 /cancel 取消当前登录。",
    )


def login_cancel_keyboard() -> dict:
    return inline_keyboard([[("❌ 取消登录", "login:cancel")]])


def login_code_prompt_text() -> str:
    return format_message(
        "📱 手机号登录",
        [
            ("步骤", html_text("2 / 3 输入验证码")),
            (
                "验证码格式",
                html_text("请使用带空格的格式发送验证码，例如：1 2 3 4 5。这样可以避免 Telegram 判定验证码泄露导致失效。"),
            ),
            ("处理方式", html_text("系统会自动去掉空格和分隔符，并在收到消息后立即删除。")),
        ],
        "发送 /cancel 取消当前登录。",
    )


def login_two_factor_prompt_text(*, from_qr: bool = False) -> str:
    title = "📱 手机号登录" if not from_qr else "📷 扫码登录"
    return format_message(
        title,
        [
            ("步骤", html_text("需要两步验证")),
            ("说明", html_text("该账号已开启两步验证，请发送两步验证密码。")),
            ("处理方式", html_text("密码消息收到后会立即删除。")),
        ],
        "发送 /cancel 取消当前登录。",
    )


def login_in_progress_text() -> str:
    return format_message(
        "⏳ 正在登录",
        [("说明", html_text("当前正在进行登录流程，请继续按提示操作，或发送 /cancel 取消。"))],
    )


def qr_generating_text() -> str:
    return format_message(
        "📷 扫码登录",
        [("状态", html_text("正在生成登录二维码，请稍候..."))],
        "二维码生成后会直接发送到当前对话。",
    )


def qr_caption(refreshed: bool = False) -> str:
    fields = [
        ("操作", html_text("请使用已登录 Telegram 的手机扫码确认登录。")),
        ("提示", html_text("二维码过期后会自动刷新；扫码成功后如需两步验证，请直接发送密码。")),
    ]
    if refreshed:
        fields.append(("状态", html_text("二维码已自动刷新。")))
    return format_message("📷 扫码登录 Telegram", fields, "可点击下方按钮手动刷新、检查状态或取消登录。")


def qr_keyboard() -> dict:
    return inline_keyboard(
        [
            [("🔄 刷新二维码", "login:qr_refresh"), ("✅ 检查状态", "login:qr_check")],
            [("❌ 取消登录", "login:cancel")],
        ]
    )


def login_success_text(account: dict | None = None) -> str:
    fields = [("结果", html_text("Telegram 账号登录成功，会话已与后台面板同步。"))]
    if account:
        fields.append(("账号", html_text(_account_detail(account))))
    return format_message("✅ 登录成功", fields, "现在可以返回主菜单使用管理功能。")


def login_failed_text(error: object) -> str:
    return format_message(
        "❌ 登录失败",
        [("原因", html_text(_truncate(error, 500), "未知错误"))],
        "请重试，或发送 /cancel 取消当前登录。",
    )


def login_cancelled_text() -> str:
    return format_message(
        "🚪 已取消登录",
        [("结果", html_text("当前登录流程已取消。"))],
        "可重新使用 /login 登录 Telegram 账号。",
    )


def login_timeout_text() -> str:
    return format_message(
        "⌛ 登录已超时",
        [("结果", html_text("登录流程超时，已自动取消。"))],
        "请重新使用 /login 登录 Telegram 账号。",
    )


def account_status_text(status: dict) -> str:
    user_authorized = bool(status.get("user_authorized"))
    bot_authorized = bool(status.get("bot_authorized"))
    user_error = str(status.get("user_error") or "").strip()
    bot_error = str(status.get("bot_error") or "").strip()
    user = status.get("user") if isinstance(status.get("user"), dict) else None
    bot = status.get("bot") if isinstance(status.get("bot"), dict) else None

    fields = [
        ("用户账号", html_text("已登录" if user_authorized else ("异常" if user_error else "未登录"))),
        ("用户信息", html_text(_account_detail(user))),
    ]
    if user_error:
        fields.append(("用户异常", html_text(user_error)))
    fields.extend(
        [
            ("Bot 账号", html_text("正常" if bot_authorized else ("异常" if bot_error else "未登录"))),
            ("Bot 信息", html_text(_account_detail(bot))),
        ]
    )
    if bot_error:
        fields.append(("Bot 异常", html_text(bot_error)))
    return format_message("👤 账号状态", fields, "可在此登录或退出 Telegram 用户账号。")


def account_status_keyboard() -> dict:
    return inline_keyboard(
        [
            [("🔄 刷新状态", "menu:account"), ("🔐 账号登录", "login:menu")],
            [("🚪 退出登录", "account:logout_confirm")],
            _back_main_row(),
        ]
    )


def logout_confirm_text() -> str:
    return format_message(
        "🚪 退出 Telegram 登录",
        [
            ("确认操作", html_text("确认退出当前 Telegram 用户账号登录吗？")),
            ("影响", html_text("退出后实时监听与历史克隆会停止，需要重新登录才能恢复。")),
        ],
        "此操作会清理本地用户会话文件。",
    )


def logout_confirm_keyboard() -> dict:
    return inline_keyboard(
        [
            [("✅ 确认退出", "account:logout"), ("❌ 取消", "menu:account")],
            _back_main_row(),
        ]
    )


def logout_done_text() -> str:
    return format_message(
        "✅ 已退出登录",
        [("结果", html_text("Telegram 用户账号会话已清理。"))],
        "重新登录后即可恢复实时监听与克隆。",
    )


def logout_failed_text(error: object) -> str:
    return format_message(
        "❌ 退出登录失败",
        [("原因", html_text(_truncate(error, 500), "未知错误"))],
        "请稍后重试。",
    )


def running_status_text(summary: dict) -> str:
    fields = [
        ("当前版本", html_code(summary.get("version"))),
        (
            "任务组",
            html_text(f"{summary.get('enabled_groups', 0)} / {summary.get('total_groups', 0)} 已启用"),
        ),
        ("备用频道", html_text(summary.get("standby_channels", 0))),
        ("封禁记录", html_text(summary.get("banned_channels", 0))),
        (
            "恢复队列",
            html_text(
                f"共 {summary.get('queue_total', 0)} 个："
                f"待执行 {summary.get('queue_pending', 0)}，"
                f"执行中 {summary.get('queue_running', 0)}，"
                f"等待备用 {summary.get('queue_waiting', 0)}，"
                f"失败 {summary.get('queue_failed', 0)}"
            ),
        ),
        ("Telegram 用户", html_text("已登录" if summary.get("user_authorized") else "未登录")),
        ("Telegram Bot", html_text("正常" if summary.get("bot_authorized") else "未登录")),
        ("更新仓库", html_text(summary.get("update_repo"))),
    ]
    return format_message("📊 运行状态", fields, "使用下方按钮刷新或进入对应管理。")


def running_status_keyboard() -> dict:
    return inline_keyboard(
        [
            [("🔄 刷新状态", "menu:status"), ("📁 任务组管理", "menu:groups")],
            [("🔁 恢复队列", "menu:queue"), ("🔄 更新中心", "menu:update")],
            _back_main_row(),
        ]
    )


def groups_list_text(groups: list[dict], shown: int) -> str:
    enabled_count = sum(1 for item in groups if int(item.get("enabled", 0)) == 1)
    if not groups:
        return format_message(
            "📁 任务组管理",
            [("状态", html_text("暂无任务组。"))],
            "请先在后台面板添加超级群任务组。",
        )
    footer = "点击任务组查看详情并管理。"
    if len(groups) > shown:
        footer = f"仅显示前 {shown} 个任务组，完整列表请在后台面板查看。"
    return format_message(
        "📁 任务组管理",
        [("任务组", html_text(f"共 {len(groups)} 个，已启用 {enabled_count} 个"))],
        footer,
    )


def groups_list_keyboard(groups: list[dict], shown: int = 8) -> dict:
    rows: list[list[tuple[str, str]]] = []
    for item in groups[:shown]:
        group_id = int(item["id"])
        enabled = int(item.get("enabled", 0)) == 1
        icon = "✅" if enabled else "⏸"
        title = _truncate(item.get("title") or f"任务组 #{group_id}", 22)
        rows.append([(f"{icon} {title}", f"group:view:{group_id}")])
    rows.append(_back_main_row())
    return inline_keyboard(rows)


def group_detail_text(
    group: dict,
    *,
    topic_count: int,
    binding_count: int,
    global_md5_enabled: bool,
) -> str:
    override = group.get("md5_mutation_override")
    if override is None:
        md5_text = f"跟随全局（{'开' if global_md5_enabled else '关'}）"
    elif int(override) == 1:
        md5_text = "强制开启"
    else:
        md5_text = "强制关闭"
    group_id = int(group["id"])
    fields = [
        ("名称", html_text(group.get("title") or f"任务组 #{group_id}")),
        ("记录编号", html_code(group_id)),
        ("群组 ID", html_code(group.get("chat_id"))),
        ("状态", html_text("已启用" if int(group.get("enabled", 0)) == 1 else "已停用")),
        ("话题数", html_text(topic_count)),
        ("绑定数", html_text(binding_count)),
        ("MD5 策略", html_text(md5_text)),
    ]
    return format_message("📁 任务组详情", fields, "可启动/停止、同步话题或删除该任务组。")


def group_detail_keyboard(group: dict) -> dict:
    group_id = int(group["id"])
    enabled = int(group.get("enabled", 0)) == 1
    toggle_label = "⏸ 停用任务组" if enabled else "▶️ 启动任务组"
    return inline_keyboard(
        [
            [(toggle_label, f"group:toggle:{group_id}"), ("🔄 同步话题", f"group:sync:{group_id}")],
            [("🗑 删除任务组", f"group:delete_confirm:{group_id}")],
            [("⬅️ 返回任务组列表", "menu:groups"), ("🏠 主菜单", "menu:main")],
        ]
    )


def group_delete_confirm_text(group: dict) -> str:
    group_id = int(group["id"])
    return format_message(
        "🗑 删除任务组",
        [
            ("任务组", html_text(group.get("title") or f"任务组 #{group_id}")),
            ("记录编号", html_code(group_id)),
            ("警告", html_text("删除后无法撤销，将同时清理该任务组的话题、绑定、封禁记录与恢复队列。")),
        ],
        "存在运行中的恢复任务时无法删除，请先停止任务。",
    )


def group_delete_confirm_keyboard(group: dict) -> dict:
    group_id = int(group["id"])
    return inline_keyboard(
        [
            [("✅ 确认删除", f"group:delete:{group_id}"), ("❌ 取消", f"group:view:{group_id}")],
            [("⬅️ 返回任务组列表", "menu:groups"), ("🏠 主菜单", "menu:main")],
        ]
    )


def queue_status_label(status: str) -> str:
    return {
        "pending": "待执行",
        "running": "执行中",
        "stopping": "停止中",
        "waiting_standby": "等待备用频道",
        "failed": "失败",
        "stopped": "已停止",
        "done": "已完成",
    }.get(str(status or ""), str(status or "未知状态"))


def queue_list_text(items: list[dict], shown: int) -> str:
    if not items:
        return format_message(
            "🔁 恢复队列",
            [("状态", html_text("恢复队列为空。"))],
            "频道失效或手动触发恢复后会在这里出现任务。",
        )
    counts: dict[str, int] = {}
    for item in items:
        key = str(item.get("status") or "")
        counts[key] = counts.get(key, 0) + 1
    summary = "，".join(
        f"{queue_status_label(key)} {counts[key]} 个"
        for key in ("pending", "running", "stopping", "waiting_standby", "failed", "stopped")
        if counts.get(key)
    )
    footer = "点击任务查看详情并执行、停止或删除。"
    if len(items) > shown:
        footer = f"仅显示前 {shown} 个任务，完整列表请在后台面板查看。"
    return format_message(
        "🔁 恢复队列",
        [
            ("任务总数", html_text(len(items))),
            ("状态分布", html_text(summary or "无")),
        ],
        footer,
    )


def queue_list_keyboard(items: list[dict], shown: int = 8) -> dict:
    rows: list[list[tuple[str, str]]] = []
    for item in items[:shown]:
        item_id = int(item["id"])
        status = queue_status_label(str(item.get("status") or ""))
        topic_title = _truncate(item.get("topic_title") or f"话题 #{item.get('topic_id')}", 16)
        rows.append([(f"#{item_id} {status} · {topic_title}", f"queue:view:{item_id}")])
    rows.append([("🔄 刷新队列", "menu:queue"), ("🏠 主菜单", "menu:main")])
    return inline_keyboard(rows)


def queue_detail_text(item: dict) -> str:
    item_id = int(item["id"])
    fields = [
        ("任务编号", html_code(f"#{item_id}")),
        ("状态", html_text(queue_status_label(str(item.get("status") or "")))),
        ("任务组", html_text(item.get("source_title") or f"任务组 #{item.get('source_group_id')}")),
        ("话题", html_text(item.get("topic_title") or f"话题 #{item.get('topic_id')}")),
        (
            "旧频道",
            html_text(f"{item.get('old_channel_title') or '未知频道'}（{item.get('old_channel_chat_id')}）"),
        ),
        (
            "新频道",
            html_text(
                f"{item.get('new_channel_title') or '未知频道'}（{item.get('new_channel_chat_id')}）"
                if item.get("new_channel_chat_id")
                else "未分配"
            ),
        ),
        ("重试次数", html_text(item.get("retry_count") or 0)),
        ("克隆断点", html_text(item.get("last_cloned_message_id") or 0)),
    ]
    if item.get("last_error"):
        fields.append(("最近信息", html_text(_truncate(item["last_error"], 500))))
    return format_message("🔁 恢复任务详情", fields, "执行中的任务完成后会发送通知。")


def queue_detail_keyboard(item: dict) -> dict:
    item_id = int(item["id"])
    status = str(item.get("status") or "")
    rows: list[list[tuple[str, str]]] = []
    if status in {"pending", "waiting_standby"}:
        rows.append([("▶️ 执行任务", f"queue:run:{item_id}")])
    if status in {"failed", "pending", "stopped", "waiting_standby"}:
        rows.append([("⏯ 继续（断点）", f"queue:continue:{item_id}")])
    if status not in {"done", "running", "stopping"}:
        rows.append([("🔄 重跑（从头）", f"queue:restart_confirm:{item_id}")])
    if status in {"running", "pending", "stopping", "waiting_standby"}:
        rows.append([("⏹ 停止任务", f"queue:stop:{item_id}")])
    if status not in {"running", "stopping"}:
        rows.append([("🗑 删除任务", f"queue:delete_confirm:{item_id}")])
    rows.append([("🔄 刷新", f"queue:view:{item_id}"), ("⬅️ 返回队列", "menu:queue")])
    rows.append([("🏠 主菜单", "menu:main")])
    return inline_keyboard(rows)


def queue_confirm_text(action: str, item: dict) -> str:
    item_id = int(item["id"])
    if action == "restart":
        title = "🔄 从头重跑任务"
        message = "确认忽略已有断点，从头重新执行该恢复任务吗？"
        warning = "可能会产生重复克隆。"
    elif action == "delete":
        title = "🗑 删除恢复任务"
        message = "确认删除该恢复任务吗？"
        warning = "删除后无法恢复该任务的执行进度。"
    else:
        title = "🔁 操作确认"
        message = "确认执行该操作吗？"
        warning = ""
    fields = [
        ("任务编号", html_code(f"#{item_id}")),
        ("任务组", html_text(item.get("source_title") or f"任务组 #{item.get('source_group_id')}")),
        ("话题", html_text(item.get("topic_title") or f"话题 #{item.get('topic_id')}")),
        ("操作说明", html_text(message)),
    ]
    if warning:
        fields.append(("注意", html_text(warning)))
    return format_message(title, fields)


def queue_confirm_keyboard(action: str, item: dict) -> dict:
    item_id = int(item["id"])
    if action == "restart":
        confirm_label = "确认重跑"
        confirm_data = f"queue:restart:{item_id}"
    elif action == "delete":
        confirm_label = "确认删除"
        confirm_data = f"queue:delete:{item_id}"
    else:
        confirm_label = "确认"
        confirm_data = f"queue:view:{item_id}"
    return inline_keyboard(
        [
            [(confirm_label, confirm_data), ("❌ 取消", f"queue:view:{item_id}")],
            [("⬅️ 返回队列", "menu:queue"), ("🏠 主菜单", "menu:main")],
        ]
    )


def queue_result_text(title: str, message: object) -> str:
    return format_message(
        title,
        [("结果", html_text(_truncate(message, 500)))],
        "可使用下方按钮返回队列列表。",
    )


def queue_result_keyboard() -> dict:
    return inline_keyboard(
        [
            [("⬅️ 返回队列", "menu:queue"), ("🏠 主菜单", "menu:main")],
        ]
    )


def settings_text(settings: dict, temp_dir: str) -> str:
    fields = [
        ("下载后修改媒体 MD5", html_text("开启" if settings.get("md5_mutation_enabled") else "关闭")),
        ("下载组并发", html_text(settings.get("download_group_concurrency", 2))),
        ("下载临时目录", html_text(temp_dir or "系统默认临时目录")),
    ]
    return format_message("⚙️ 系统设置", fields, "点击按钮切换设置，保存后立即生效。")


def settings_keyboard(settings: dict) -> dict:
    md5_enabled = bool(settings.get("md5_mutation_enabled"))
    concurrency = int(settings.get("download_group_concurrency") or 2)
    md5_label = "关闭 MD5 修改" if md5_enabled else "开启 MD5 修改"
    return inline_keyboard(
        [
            [(md5_label, "settings:md5")],
            [(f"下载并发：{concurrency}（点击切换）", "settings:concurrency")],
            [("🔄 刷新", "menu:settings"), ("🏠 主菜单", "menu:main")],
        ]
    )


def update_status_text(status: dict) -> str:
    current_version = status.get("current_version") or "-"
    latest_tag = status.get("latest_tag") or "暂无"
    if not status.get("ok"):
        state_text = f"检查失败：{status.get('error') or status.get('last_error') or '未知错误'}"
    elif not status.get("enabled"):
        state_text = "自动更新功能已关闭"
    elif status.get("restart_requested"):
        state_text = "更新或回退已触发，正在等待重启"
    elif status.get("has_update") and status.get("can_apply"):
        state_text = "发现新版本，可执行一键更新"
    elif status.get("has_update"):
        state_text = f"有新版本但暂不可更新：{status.get('blocked_reason') or '环境不允许'}"
    else:
        state_text = status.get("message") or "当前已是最新版本"

    fields = [
        ("当前版本", html_code(current_version)),
        ("最新版本", html_code(latest_tag)),
        ("更新状态", html_text(state_text)),
        ("更新仓库", html_text(status.get("repository") or "-")),
        ("更新包", html_text(status.get("asset_name") or "-")),
        ("发布时间", html_text(status.get("published_at") or "-")),
        ("最近检查", html_text(status.get("last_check_at") or "-")),
    ]
    if status.get("can_rollback"):
        fields.append(("可回退版本", html_text(status.get("rollback_version") or "上一版本")))
    if status.get("last_apply_error"):
        fields.append(("上次失败", html_text(_truncate(status["last_apply_error"], 400))))
    notes = _truncate(status.get("notes") or "", 500)
    if notes:
        fields.append(("更新日志", html_text(notes)))
    return format_message("🔄 更新中心", fields, "检查更新不会修改当前版本；更新或回退会重启应用。")


def update_status_keyboard(status: dict) -> dict:
    rows: list[list[tuple[str, str]]] = [[("🔍 检查更新", "update:check")]]
    action_row: list[tuple[str, str]] = []
    if status.get("can_apply"):
        action_row.append(("⬆️ 立即更新", "update:apply_confirm"))
    if status.get("can_rollback"):
        action_row.append(("⏪ 回退上一版本", "update:rollback_confirm"))
    if action_row:
        rows.append(action_row)
    rows.append(_back_main_row())
    return inline_keyboard(rows)


def update_checking_text() -> str:
    return format_message(
        "🔄 更新中心",
        [("状态", html_text("正在检查最新版本，请稍候..."))],
    )


def update_apply_confirm_text(status: dict) -> str:
    return format_message(
        "⬆️ 确认一键更新",
        [
            ("当前版本", html_code(status.get("current_version") or "-")),
            ("目标版本", html_code(status.get("latest_tag") or "-")),
            ("更新仓库", html_text(status.get("repository") or "-")),
            ("说明", html_text("将下载并部署更新包，旧版本会保留以便回退，随后应用重启。")),
        ],
        "更新期间请勿重复操作，更新完成后当前 Bot 会短暂离线。",
    )


def update_apply_confirm_keyboard() -> dict:
    return inline_keyboard(
        [
            [("✅ 确认更新", "update:apply"), ("❌ 取消", "menu:update")],
            _back_main_row(),
        ]
    )


def update_applying_text() -> str:
    return format_message(
        "⬆️ 正在更新",
        [("状态", html_text("正在下载并部署更新包，请稍候... 应用随后会自动重启。"))],
        "如果长时间没有收到完成提示，请稍后在后台面板更新中心确认状态。",
    )


def update_apply_done_text(result: dict) -> str:
    return format_message(
        "✅ 更新已部署",
        [
            ("原版本", html_text(result.get("current_version") or "-")),
            ("新版本", html_code(result.get("latest_tag") or "-")),
            ("更新包", html_text(result.get("asset_name") or "-")),
            ("状态", html_text("应用即将重启，重启后生效。")),
        ],
        "重启期间 Bot 可能短暂离线，完成后可发送 /menu 查看状态。",
    )


def update_apply_failed_text(error: object) -> str:
    return format_message(
        "❌ 更新失败",
        [("原因", html_text(_truncate(error, 500), "未知错误"))],
        "当前版本已保留，可在更新中心查看失败原因或尝试回退。",
    )


def update_rollback_confirm_text(status: dict) -> str:
    return format_message(
        "⏪ 确认回退上一版本",
        [
            ("当前版本", html_code(status.get("current_version") or "-")),
            ("回退版本", html_code(status.get("rollback_version") or "上一版本")),
            ("说明", html_text("会用上一次更新前保留的备份版本替换当前版本，随后应用重启。")),
        ],
        "回退期间请勿重复操作。",
    )


def update_rollback_confirm_keyboard() -> dict:
    return inline_keyboard(
        [
            [("✅ 确认回退", "update:rollback"), ("❌ 取消", "menu:update")],
            _back_main_row(),
        ]
    )


def update_rolling_back_text() -> str:
    return format_message(
        "⏪ 正在回退",
        [("状态", html_text("正在切换到上一版本并重启应用，请稍候..."))],
    )


def update_rollback_done_text(version: object) -> str:
    return format_message(
        "✅ 回退已部署",
        [
            ("回退版本", html_code(version or "上一版本")),
            ("状态", html_text("应用即将重启，重启后生效。")),
        ],
        "重启期间 Bot 可能短暂离线，完成后可发送 /menu 查看状态。",
    )


def update_rollback_failed_text(error: object) -> str:
    return format_message(
        "❌ 回退失败",
        [("原因", html_text(_truncate(error, 500), "未知错误"))],
        "当前版本未变更，请稍后重试或检查后台日志。",
    )


def action_result_text(title: str, fields: list[tuple[str, object]], footer: str = "") -> str:
    return format_message(
        title,
        [(label, html_text(value)) for label, value in fields],
        footer,
    )
