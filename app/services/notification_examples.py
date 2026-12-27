"""面板预览和 Telegram 试发共用的固定示例。"""

from dataclasses import dataclass

from app.services.notification_messages import BotNotification, html_text, render_notification
from app.services.telegram_links import build_link_html


@dataclass(frozen=True)
class NotificationExample:
    event: str
    topic: str
    summary: str
    links: tuple[tuple[str, str], ...]
    rows: tuple[tuple[str, str], ...]

    def render(self) -> BotNotification:
        return render_notification(
            f"【测试通知】{self.event} · {self.topic}",
            summary=self.summary,
            links=[build_link_html(url, label) for label, url in self.links],
            details=[(label, html_text(value)) for label, value in self.rows],
        )


_TOPIC = "设计灵感日刊"
_SOURCE = ("源话题", "https://t.me/c/1234567892/42")
_OLD = ("旧频道", "https://t.me/c/1234567891/1")
_RECOVERY_LINKS = (("新频道", "https://t.me/demo_studio_new"), _OLD, _SOURCE)

NOTIFICATION_EXAMPLES = {
    "recovery_completed": NotificationExample(
        "恢复完成", _TOPIC, "已恢复 502 条，跳过 1 条。", _RECOVERY_LINKS,
        rows=(
            ("任务组", "设计资料库"),
            ("任务编号", "#824"),
            ("消息范围", "#14499 至 #15001"),
            ("续传断点", "#14498"),
            ("新用户名", "@demo_studio_new"),
        ),
    ),
    "channel_invalid": NotificationExample(
        "频道失效", _TOPIC, "无法发帖，已加入恢复队列。", (_OLD, _SOURCE),
        rows=(
            ("任务组", "设计资料库"),
            ("检测时间", "今天 14:26"),
            ("失效原因", "机器人已失去发帖权限"),
            ("任务编号", "#824"),
        ),
    ),
    "recovery_stopped": NotificationExample(
        "恢复停止", _TOPIC, "已恢复 218 条，可从断点继续。", _RECOVERY_LINKS,
        rows=(
            ("任务编号", "#824"),
            ("停止原因", "管理员手动停止"),
            ("最近断点", "#14716"),
            ("剩余消息", "285 条"),
        ),
    ),
    "recovery_failed": NotificationExample(
        "恢复失败", _TOPIC, "新频道无法发帖，请检查权限。", _RECOVERY_LINKS,
        rows=(
            ("任务编号", "#824"),
            ("失败原因", "当前账号缺少在目标频道发布消息的权限。"),
            ("重试次数", "3 次"),
            ("最近断点", "#14716"),
        ),
    ),
    "channel_username": NotificationExample(
        "用户名已更新", _TOPIC, "新地址已启用。",
        links=(("当前频道", "https://t.me/demo_studio"), _SOURCE),
        rows=(
            ("原用户名", "@demo_daily"),
            ("新用户名", "@demo_studio"),
            ("重试记录", "候选名被占用，第 2 次设置成功。"),
        ),
    ),
    "update_available": NotificationExample(
        "发现新版本", "TopicBackup", "可在系统设置中查看更新。",
        links=(("版本说明", "https://github.com/moeacgx/TopicBackup/releases"),),
        rows=(
            ("当前版本", "v1.1.7"),
            ("可用版本", "v1.1.8（示例）"),
            ("更新源", "moeacgx/TopicBackup"),
        ),
    ),
}
