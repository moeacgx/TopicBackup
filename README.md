# TopicBackup（多任务组）

## 功能
- 多超级群任务组管理（可添加多组源超级群）
- 论坛话题同步与勾选入工作列表
- 一话题一频道绑定
- 无引用克隆（文本/媒体）
- 面板运行时设置：MD5 修改开关、下载组并发
- Bot 管理员频道自动纳入备用频道库
- 频道封禁检测、故障队列、自动替换与历史回补
- 固定群组通知（富文本消息、频道/话题可点击、详情可折叠）
- 后台页面与 API 统一会话门禁
- 面板内自更新：GitHub Release 更新包 + 持久目录切换 + 容器重启

## 启动
```bash
cp .env.example .env
# 必填：PANEL_PASSWORD
# 可选：APP_IMAGE 仅用于首次部署容器镜像

docker compose pull app
docker compose up -d
```

打开：`http://localhost:8141`

## Bot 管理与登录

Bot 除了发送通知，还支持管理员在 Telegram 私聊中直接管理 TopicBackup。管理功能仅对 `.env` 中 `ADMIN_IDS` 配置的 Telegram 用户 ID 开放，其他用户发送消息或点击按钮都会被拒绝。

```text
# 管理员 Telegram 用户 ID，多个用英文逗号分隔；默认留空（未配置时所有管理功能都会被拒绝）
ADMIN_IDS=
# 示例：ADMIN_IDS=123456789,987654321
# 登录流程超时时间（秒），默认 600
BOT_LOGIN_TIMEOUT_SECONDS=600
```

### 命令

```text
/start 或 /menu   打开带 inline keyboard 的管理主菜单
/status           查看运行状态
/account          查看 Telegram 用户与 Bot 账号状态
/login            登录 Telegram 用户账号
/logout           退出当前 Telegram 用户账号（会二次确认）
/update           打开更新中心
/cancel           取消当前登录流程
/help             查看命令说明
```

### 主菜单与管理功能

主菜单使用 inline keyboard 提供以下操作（所有按钮回调都会重新校验管理员权限）：

- **运行状态**：查看当前版本、任务组启用数、备用频道、封禁记录、恢复队列分布、用户/Bot 授权状态和更新仓库。
- **账号状态**：查看 Telegram 用户账号与 Bot 账号的登录信息，可进入账号登录或退出登录。
- **任务组管理**：查看任务组详情，启动/停止任务组、同步话题、删除任务组。
- **恢复队列**：查看任务详情，执行任务、从断点继续、从头重跑、停止或删除任务。
- **系统设置**：切换“下载后修改媒体 MD5”开关、循环切换下载组并发（1–5）。
- **更新中心**：检查更新、一键更新并重启、回退到上一版本。
- **退出登录**：调用 Telethon 正式 `log_out()` 退出当前用户账号，重建客户端并重新注册事件监听。

### Telegram 账号登录

Bot 登录与后台面板共用同一套 Telegram 用户客户端和会话存储，登录结果会立即反映到后台面板。
同一个用户客户端同一时间只允许一个有效登录流程，面板和 Bot 共用该限制；如提示“已有其他登录流程正在进行”，请先完成或取消原流程。

1. 发送 `/login`，选择「手机号登录」或「扫码登录」。
2. **手机号登录**：
   - 发送包含国家区号的手机号，例如 `+8613800000000`。
   - 发送验证码时可使用带空格的格式（例如 `1 2 3 4 5`），避免 Telegram 判定验证码泄露；系统会自动去掉空格和分隔符。
   - 若账号开启两步验证，再发送两步验证密码。
3. **扫码登录**：
   - Bot 会发送登录二维码图片；二维码过期后会自动刷新。
   - 扫码成功后如需两步验证，直接发送密码即可。
4. 验证码和两步验证密码消息会在收到后立即删除；发送 `/cancel` 可随时取消，超过 `BOT_LOGIN_TIMEOUT_SECONDS` 未完成会自动取消。

> 注意：Bot 管理交互与频道同步共用同一个 `BOT_TOKEN` 的 `getUpdates` 轮询，请确保同一个 Bot Token 没有被其他程序同时轮询，否则会出现 409 冲突。

## Bot 通知格式

通知类消息统一由 `app/services/notification_messages.py` 生成，并使用 Telegram Bot API 的 `sendRichMessage`（富文本消息）发送；如果当前接口不支持该方法，会自动降级为 `sendMessage` + `parse_mode=HTML`。

- **可点击链接**：通知中的话题、旧频道、新频道均为超链接。有公开 username 时使用 `https://t.me/<username>`（论坛话题为 `https://t.me/<username>/<topic_id>`）；私有频道/群使用 `https://t.me/c/<去掉 -100 后的 ID>`（论坛话题追加 `/<topic_id>`）。链接生成逻辑集中在 `app/services/telegram_links.py`。
- **主次分明**：标题、任务组、话题、旧/新频道和状态直接显示；任务编号、各类 ID、克隆统计、断点、错误详情、更新日志等放在默认收起的 `expandable` 引用块中。
- **统计中文化**：使用“已克隆 502 / 共 503 / 跳过 1 / 断点续传自 #14498”这类中文表达，不再出现 `cloned=`、`topic_id=` 等英文键值。
- **统一模板**：频道失效检测、恢复完成/停止/失败、发现新版本等通知共用同一套富文本模板与 HTML 转义规则。

## 后台密码验证

### 必填配置
```text
PANEL_PASSWORD=change-this-password
PANEL_SESSION_TTL_SECONDS=86400
```

说明：
- `PANEL_PASSWORD` 未配置时，应用会拒绝启动。
- 登录成功后写入 `HttpOnly Cookie`，默认 24 小时有效。
- 面板左侧提供“退出后台”按钮，可立即清除会话。

### 安全边界说明（当前实现）
- 未登录访问 `/` 会跳转到 `/login`；登录后可访问管理台页面。
- 除 `/api/panel-auth/login`、`/api/panel-auth/status` 外，所有管理相关 `/api/*` 接口（包括更新检查、更新确认、回退、任务组、绑定、频道、队列、设置、登录操作等）统一校验面板会话 Cookie，未登录或会话过期返回 401。

如果你需要更严格防护，建议在反向代理层（Nginx/Caddy）额外加 BasicAuth 或 IP 白名单。

## 从旧版本升级

- **数据库沿用**：默认优先使用 `data/topic_backup.db`；如果未显式配置 `DATABASE_PATH`，且新库不存在、同目录存在旧库 `data/telegram_auto_clone.db`，程序会自动继续使用旧库，避免数据表现为“丢失”。显式配置的 `DATABASE_PATH` 始终优先；`.env.example` 默认注释掉该项以便自动识别旧库，若你手动填写了新的数据库路径，请自行把旧库迁移或改回旧路径。
- **旧环境变量兼容**：未显式设置 `UPDATE_REPO` 时，旧 `UPDATE_REPOSITORY` 若为自定义仓库会继续沿用，若为旧默认 `moeacgx/TelegramAutoClone` 则自动迁移到 `moeacgx/TopicBackup`；旧的 `SELF_UPDATE_EXECUTABLE_NAME` / `SELF_UPDATE_ASSET_PREFIX`（`telegram-auto-clone`）会在应用和容器入口脚本中自动迁移为 `topicbackup`。
- **更新安全**：更新包切换前会校验可执行文件为普通文件、非空、脚本或目标架构 ELF，并检查 `app/static`、`app/templates` 运行目录；不通过不会替换 `current`。入口脚本启动前会执行 `--version` 自检，失败时尝试运行上一版本或回退镜像内置版本。首次更新前运行镜像内置版本时，回退按钮同样可用（回退后切回镜像内置版本）。

## 运行时克隆设置

管理台新增“系统设置”卡片，支持运行时调整：
- `下载后修改媒体 MD5`：开启后，媒体消息强制走“下载 → 尝试改写文件 MD5 → 上传”分支。
- `下载组并发`：按组控制预下载并发；单个媒体算一组，相册算一组，上传仍按原顺序串行提交。
- `下载临时目录`：用于存放媒体下载与改写的临时文件（可在 `.env` 配置 `CLONE_DOWNLOAD_TEMP_DIR`）。

任务组列表支持单独覆盖 MD5 开关（跟随全局 / 强制开启 / 强制关闭）。

说明：
- 文本消息不会进入下载分支，仍保留原有 `formatting_entities`。
- 普通文档/压缩包默认不改文件字节，避免破坏文件内容。
- 若运行环境安装了 `cryptg` / `fasttelethonhelper` / `ffmpeg`，会自动启用对应的下载、上传和音视频改写优化。

## 本地测试（local profile）

当你修改了本地代码，想先验证再推送时：

```bash
docker compose --profile local up --build app-local
```

默认访问地址：`http://localhost:8001`
可在 `.env` 里通过 `LOCAL_APP_PORT` 调整端口。

## 在线更新

### 面板内一键更新（推荐）

管理台“更新中心”现在采用和 `Telegram-Panel` 类似的更新机制：

1. 点击“检查更新”，读取 GitHub 最新 Release。
2. 面板会显示当前版本与最新版本的对比、发布时间和更新日志。
3. 点击“下载更新并重启”，下载匹配架构的更新包，并显示下载百分比、已下载大小和当前阶段（下载、解压校验、部署、重启）。
4. 部署前会把原版本目录保留为 `/app/data/self_update/previous`，新版本切换到 `/app/data/self_update/current`。
5. 应用请求退出后，容器按 `restart: unless-stopped` 自动拉起；入口脚本会优先从持久目录启动更新后的程序。

说明：
- 当前默认只支持 **Docker 容器内** 自更新。
- 当前 Release 更新包默认提供 `linux-x64`。
- 若仓库是私有仓库，可配置 `UPDATE_GITHUB_TOKEN`。
- 面板内自更新不依赖 `watchtower`，也不要求手工 `docker compose pull`。
- 下载、校验或解压失败时不会替换当前版本，面板会显示失败原因。
- 更新成功后，面板“更新中心”会出现“回退到上一版本”按钮，可一键切回 `previous` 中保留的旧版本并重启。

### 首次部署 / 手动回滚

首次部署或你想手动切回镜像内版本时：

```bash
docker compose pull app
docker compose up -d app
```

如果面板已无法打开，也可以在宿主机停止容器后手动交换持久目录中的版本目录：

```bash
cd ./data/self_update
mv current current.failed
mv previous current
docker compose up -d app
```

如果你要清空已下载的自更新程序，可删除持久目录：`./data/self_update`。

## 自更新配置

`.env` 里可用的核心配置：

```text
UPDATE_REPO=moeacgx/TopicBackup
UPDATE_GITHUB_TOKEN=
CLONE_DOWNLOAD_TEMP_DIR=/app/data/clone_tmp
SELF_UPDATE_ENABLED=true
SELF_UPDATE_DOCKER_ONLY=true
SELF_UPDATE_WORK_DIR=/app/data/self_update
SELF_UPDATE_EXECUTABLE_NAME=topicbackup
SELF_UPDATE_ASSET_PREFIX=topicbackup
SELF_UPDATE_RESTART_DELAY_SECONDS=2
UPDATE_CHECK_INTERVAL_SECONDS=600
UPDATE_HTTP_TIMEOUT_SECONDS=15
UPDATE_NOTIFY_ENABLED=true
```

`UPDATE_REPO` 指定更新来源的 GitHub 仓库，格式为 `owner/repo`，默认值是 `moeacgx/TopicBackup`。如果你部署的是自己的 Fork，把 `.env` 中的该项改成你的仓库即可，例如：

```text
UPDATE_REPO=your-name/TopicBackup
```

旧配置项 `UPDATE_REPOSITORY` 仍会作为兼容回退读取，但新部署建议只使用 `UPDATE_REPO`。

版本号不再放在 `.env`；开发态默认读取仓库根目录的 `VERSION`，正式镜像和自更新包会在构建/发布时写入各自的 `VERSION` 文件。

## 发布产物

仓库现在包含两条 GitHub Actions：
- `.github/workflows/docker-image.yml`：继续构建并推送容器镜像。
- `.github/workflows/release-package.yml`：在推送 `v*` 标签时构建 `PyInstaller` Linux 更新包，并自动上传到 GitHub Release。

默认更新包资产名：
```text
topicbackup-linux-x64.zip
```

## 镜像自动构建（GitHub Actions）

默认镜像地址：
```text
ghcr.io/moeacgx/topicbackup
```

使用前请确认：
1. 仓库启用 GitHub Actions。
2. 目标部署机可拉取 GHCR 镜像（若包是私有，需要先 `docker login ghcr.io`）。
3. `.env` 的 `APP_IMAGE` 指向你的镜像地址（仅首次部署需要），例如：
```text
APP_IMAGE=ghcr.io/moeacgx/topicbackup:latest
```
