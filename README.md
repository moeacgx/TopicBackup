# TopicBackup

TopicBackup 是一个自托管的 Telegram 话题备份工具：把源超级群里选定论坛话题的新消息，以“无引用”方式实时克隆到各自绑定的目标频道；当绑定频道失效时，自动从备用频道池换绑，并把该话题的历史消息回补到新频道。仓库提供 Web 管理台和 Telegram Bot 管理入口。

## 工作关系

```mermaid
flowchart TD
    T["源超级群话题<br/>需要启用"] -->|绑定并启用| C["当前绑定频道"]
    M["源话题新消息"] -->|实时无引用克隆| C
    C -->|发送失败或定时巡检不可用| B["封禁记录"]
    B --> R["恢复队列"]
    S["备用频道池"] -->|按顺序取用| R
    R -->|切换绑定、同步标题/头像、回补历史| N["新绑定频道"]
    N -.->|替换旧频道后继续接收新消息| C
```

只有同时满足以下条件，消息才会被克隆：源任务组已启用、话题已启用、话题绑定处于生效状态，并且 Telegram 用户账号已登录。Bot 账号用于频道探测、频道资料同步、备用频道发现和 Bot 管理交互。

## 快速开始（从当前源码构建）

> 不需要等待 GHCR 镜像或 GitHub Release 更新包发布；下面的步骤直接使用当前仓库源码构建。运行环境需要 Docker 和 Docker Compose v2。

### 1. 准备必要参数

| 参数 | 是否必需 | 用途与获取方式 |
| --- | --- | --- |
| `API_ID`、`API_HASH` | 是（登录用户账号前必须配置） | 登录用于读源群、发目标频道的 Telegram 用户账号。在 <https://my.telegram.org> 的「API development tools」创建应用后获取，不是 BotFather 的 Token。 |
| `BOT_TOKEN` | 是（Bot 功能和频道操作需要） | 在 Telegram 找 `@BotFather`，用 `/newbot` 创建 Bot 后获取。 |
| `PANEL_PASSWORD` | 是 | Web 后台登录密码。必须自行设置强密码；留空时程序拒绝启动，不要保留 `.env.example` 的示例值。 |
| `ADMIN_IDS` | 否 | 初始 Bot 管理员 Telegram 数字 ID，多个可用逗号、空格或分号分隔。可留空，部署后在 Web 面板添加。 |
| `NOTIFY_CHAT_ID` | 推荐 | 接收失效、恢复、更新通知的群或频道数字 ID（频道/超级群通常以 `-100` 开头）。不填则跳过通知；Bot 需在目标会话内并具备发言/发帖权限。 |

Telegram 管理员 ID 是纯数字用户 ID，不是 `@username`、手机号或群 ID；可从 Telegram 客户端或 ID 查询 Bot 获取。用于克隆的 Telegram 用户账号需要能访问源超级群，并具备向目标频道发帖的权限（通常也设为频道管理员）。

### 2. 写入 `.env`

```bash
cp .env.example .env
```

编辑 `.env`，至少替换 `API_ID`、`API_HASH`、`BOT_TOKEN`、`PANEL_PASSWORD`，按需填写 `NOTIFY_CHAT_ID`。首次从源码部署时把镜像名指向本地构建标签：

```dotenv
APP_IMAGE=topicbackup:local
ADMIN_IDS=
```

`.env`、`sessions/` 和 `data/` 含凭据或运行数据，已被忽略，不要提交或公开。

### 3. 构建并启动

```bash
docker build -t topicbackup:local .
docker compose up -d app
```

Web 面板地址：`http://localhost:8141`（Compose 将宿主机 `8141` 映射到容器 `8000`）。首次访问会跳转到 `/login`，使用 `PANEL_PASSWORD` 中设置的密码登录。`8141` 默认对宿主机网卡开放，公网使用请放在 HTTPS 反向代理或防火墙之后。

也可以用 local profile 一条命令构建并运行：

```bash
docker compose --profile local up -d --build app-local
```

此时地址是 `http://localhost:8001`，可通过 `.env` 的 `LOCAL_APP_PORT` 改端口。`app` 与 `app-local` 共用 `./data`、`./sessions`，且都绑定同一个 Bot Token；不要同时启动两个实例，以免数据库、会话和 Bot 轮询冲突。

如果你确认当前仓库对应的 GHCR 镜像已经实际发布且可拉取，也可以改用发布镜像：设置 `APP_IMAGE` 后执行 `docker compose pull app && docker compose up -d app`。不要把“工作流已配置”当作镜像或 Release 已存在的依据。

### 4. 在 Web 面板完成首次配置

1. **添加首个 Bot 管理员**：进入「系统设置 → Bot 管理员」，输入 Telegram 数字用户 ID，点击「添加管理员」并确认。列表会显示人数和来源（「环境变量」或「面板添加」），保存后立即生效，无需重启。也可以继续使用 `ADMIN_IDS` 配置的环境变量管理员。
2. **登录 Telegram 用户账号**：进入「Telegram 登录状态」，在「手机号登录」填写带国家区号的手机号、发送验证码并提交；或在「扫码登录」生成二维码后用手机 Telegram 确认。这里登录的是用于克隆的**用户账号**；Bot 账号由 `BOT_TOKEN` 自动登录，无需在此登录。手机号和二维码流程共用同一套 Telegram 会话，同一时间只允许一个用户登录流程；需要两步验证时按页面提示提交密码。
3. **添加源超级群任务组**：在「超级群任务组」输入源超级群的 `-100...` ID、`@username` 或 `t.me` 链接，点击「添加任务组」。源群必须是开启论坛话题的超级群，用户账号需有权访问。
4. **同步并启用话题**：选择任务组（或点击该项的「同步话题」），在「话题工作列表与绑定」点击「同步当前任务组话题」。同步后新话题默认停用，需要在表格中勾选启用需要参与克隆的话题。
5. **绑定目标频道**：准备一个目标频道，把 Bot 设为频道管理员（至少能发帖、删消息、修改频道标题和头像），并确保登录的 Telegram 用户账号也能向该频道发帖（通常也设为管理员）。在话题行输入频道 ID、`@username` 或链接，点击「绑定」；绑定默认生效。可先在「频道头像」上传话题头像，绑定或恢复频道时会自动应用话题标题和头像。
6. **准备备用频道池**：在「备用频道池」粘贴一个或多个频道（每行一个，支持 `-100...`、`@username`、`t.me` 链接、频道消息 URL），点击「批量添加备用频道」。备用频道同样要求 Bot 是管理员、用户账号可发帖。运行期间把 Bot 设为频道管理员时，Bot 更新事件会自动把该频道登记为备用；首次启动不会回放历史事件，之前已设置好的频道请手动批量添加。「刷新备用频道池」只校验现有池并清理失效频道，不会回扫历史 Bot 管理员频道。已被话题绑定的频道不能从备用池删除，需要先解除绑定。
7. **验证实时克隆**：在已启用话题里发送一条新消息，应实时出现在对应目标频道。绑定只会监听之后的新消息，不会自动复制历史消息；需要历史回补时见下一节。

> Bot 管理交互与 Bot 管理员频道同步共用同一个 `BOT_TOKEN` 的 `getUpdates` 轮询。同一个 Bot Token 不能再被其他程序轮询，否则会出现 409 冲突。

### 5. 首次使用与历史恢复

- **频道失效发现**：实时克隆发送失败，或定时巡检（`MONITOR_INTERVAL_SECONDS`，默认 60 秒）探测到生效绑定频道不可用，会写入「封禁记录」并创建恢复队列任务；同一话题已有进行中的恢复任务时不会重复入队。通知发送到 `NOTIFY_CHAT_ID`。
- **自动恢复**：后台恢复循环在 Bot 和用户账号都已登录时执行任务。它从备用池按登记顺序取一个频道，停用旧频道上的绑定、把话题改绑到新频道，应用话题标题/头像，并从话题起点或上次检查点回补历史消息；成功后会移除封禁记录并结束该队列任务。中途停止或失败后，面板/Bot 可选择从检查点继续或从头重跑。
- **没有备用频道时**：任务进入「等待备用频道」状态；补充并校验新备用频道后会自动继续处理。
- **手动补历史**：在话题工作列表输入目标频道后点击「开始恢复」，会创建后台恢复任务并回补该话题历史。历史回补没有内容去重，目标频道已有消息时可能重复，建议使用空频道；日常绑定的目标频道只接收绑定后的新消息。
- **手动干预**：面板「封禁与恢复」可以「手动巡检一次」「手动执行一个恢复任务」、继续/停止/删除单个任务，或重置异常运行中的任务。恢复失败默认最多尝试 `RECOVERY_MAX_RETRY` 次（默认 3，含首次尝试），可用通知或更新中心查看状态。

## Bot 管理员与 Bot 命令

### 管理员规则

- Bot 管理员来自两类集合的合并结果：环境变量 `ADMIN_IDS` 中的 ID，以及 Web 面板「系统设置 → Bot 管理员」中添加的 ID；其中面板可以撤销环境 ID。
- 面板添加、删除都使用站内确认弹窗核对数字 ID，支持纯数字字符串校验：必须是正整数、不含符号/小数点/科学计数法，最大值为 `4503599627370495`（`2^52 - 1`），拒绝 `0`、负数、小数、指数写法、布尔值和非字符串。
- 删除管理员后立即生效：Bot 消息和按钮回调会重新校验权限；如果该用户正在进行登录或扫码，会取消其扫码/超时任务、释放登录流程占用并通知该用户。其他管理员和已登录的共享 Telegram 用户账号不受影响。
- 删除由环境变量提供的管理员时，不会修改 `.env`，而是在数据库 `settings` 表中保存该 ID 的撤销记录；重启后仍然保持撤销。之后在面板再次添加同一 ID 可解除撤销、恢复权限。
- 面板添加的管理员保存在数据库；重复添加会被拒绝，重复删除保持幂等。修改 `.env` 并重启后，环境变量中新增的 ID 会继续生效；最终管理员集合始终为 `(环境变量 ID - 已撤销环境 ID) ∪ 面板添加 ID`。
- 管理员列表会标注来源是「环境变量」还是「面板添加」。最后一个管理员也可以删除；删除后仍可通过 Web 面板重新添加恢复。
- Bot 管理员权限仅控制 Telegram Bot 管理功能，不等同于 Web 后台密码登录权限。

### 命令

以下命令仅在 Telegram 私聊 Bot 时有效，不支持在群聊中触发：

| 命令 | 作用 |
| --- | --- |
| `/start` 或 `/menu` | 打开带 inline keyboard 的管理主菜单 |
| `/status` | 查看运行状态 |
| `/account` | 查看 Telegram 用户与 Bot 账号状态 |
| `/login` | 登录或切换 Telegram 用户账号（手机号或扫码） |
| `/logout` | 退出当前 Telegram 用户账号（二次确认） |
| `/update` | 打开更新中心 |
| `/cancel` | 取消当前登录流程 |
| `/help` | 查看命令说明 |

主菜单按钮提供：运行状态、账号状态、任务组管理（查看详情、启停、同步话题、删除）、恢复队列（执行、断点继续、从头重跑、停止、删除）、系统设置（切换下载后修改媒体 MD5、循环切换下载并发 1–5）、更新中心（检查、更新、回退）和账号登录/退出。Bot 的「系统设置」不含 Bot 管理员增删，管理员请在 Web 面板维护。所有消息和按钮回调每次都会重新检查当前管理员权限。

### Telegram 账号登录

Bot 登录与 Web 面板共用同一个 Telegram 用户客户端和 `sessions/` 会话，任一入口登录成功后另一边立即可用。一个用户客户端同时只允许一个有效登录流程；提示“已有其他登录流程正在进行”时先完成或取消原流程。

- **手机号登录**：发送带国家区号的手机号（例如 `+8613800000000`），按提示发送验证码。验证码可带空格（例如 `1 2 3 4 5`），系统会去掉空格和分隔符，并在收到后立即删除验证码消息；开启两步验证的账号再发送密码。
- **扫码登录**：选择「扫码登录」后 Bot 会发送二维码图片，过期自动刷新；扫码成功后如需两步验证，直接发送密码即可。
- 发送 `/cancel` 可随时取消；超过 `BOT_LOGIN_TIMEOUT_SECONDS`（默认 600 秒）未完成会自动取消。二维码或登录流程被取消时，其他管理员不受影响。

## 通知

- 通知统一由 `NOTIFY_CHAT_ID` 指定的会话发送；未配置或发送失败时会跳过/记录日志，不影响克隆与恢复主流程。
- 频道失效检测、恢复完成/停止/失败、发现新版本等通知使用富文本格式：优先调用 Telegram Bot API 的 `sendRichMessage`，不支持时自动降级为 `sendMessage` + `parse_mode=HTML`。
- 话题、旧频道、新频道在通知中可点击：有公开用户名时使用 `https://t.me/<username>`，私有频道使用 `https://t.me/c/<去掉 -100 后的 ID>`；论坛话题追加话题 ID。
- 通知标题和关键字段直接显示，任务编号、ID、克隆统计、断点、错误详情、更新日志等放进默认收起的详情块。发现新版本通知由 `UPDATE_NOTIFY_ENABLED` 控制，同一版本不会重复提醒。

## 后台访问与安全边界

- 启动时会强制校验 `PANEL_PASSWORD` 非空；登录成功后写入 `HttpOnly` 会话 Cookie，默认有效期由 `PANEL_SESSION_TTL_SECONDS` 控制（默认 24 小时）。面板左侧的「退出后台」按钮可立即清除会话。
- 未登录访问 `/` 会跳转到 `/login`；除 `/api/panel-auth/login` 和 `/api/panel-auth/status` 外，所有管理相关的 `/api/*` 接口统一校验面板会话 Cookie，未登录或过期返回 401。
- 请在反向代理层补充 HTTPS，必要时再加 BasicAuth 或 IP 白名单；不要把 `sessions/`、`.env` 或数据库直接暴露给他人。Bot 管理员和 Telegram 用户会话都具有高权限。

## 系统设置与运行时克隆

Web「系统设置」以及 Bot「系统设置」可运行时调整，保存后立即生效，无需重启：

- **下载后修改媒体 MD5**：开启后媒体强制走“下载 → 尝试改写文件 MD5 → 上传”路径；关闭时优先无引用转发。任务组列表可单独覆盖为“跟随全局 / 强制开启 / 强制关闭”。
- **下载组并发**：按组控制下载并发（1–5），单个媒体算一组，相册算一组；上传仍按原顺序串行提交。
- **下载临时目录**：由 `CLONE_DOWNLOAD_TEMP_DIR` 配置，用于媒体下载与改写临时文件。
- 文本消息不会进入下载分支，仍保留原格式化实体；普通文档/压缩包默认不改文件字节，避免破坏内容。
- 安装 `cryptg`、`fasttelethonhelper` 和 `ffmpeg` 时自动启用对应下载、上传和音视频改写优化。

<details>
<summary>完整环境变量参考（.env）</summary>

```dotenv
# Telegram 凭据
API_ID=123456
API_HASH=your_api_hash
BOT_TOKEN=123456:bot_token

# 数据与临时目录（容器内路径；Compose 已挂载 ./data、./sessions）
# DATABASE_PATH=/app/data/topic_backup.db
TOPIC_AVATAR_DIR=/app/data/topic_avatars
SESSIONS_DIR=/app/sessions
CLONE_DOWNLOAD_TEMP_DIR=/app/data/clone_tmp
FAST_TELETHON_CONNECTIONS=16
FAST_TELETHON_PART_SIZE=524288

# 通知与 Bot 管理
NOTIFY_CHAT_ID=-1001234567890
ADMIN_IDS=
BOT_LOGIN_TIMEOUT_SECONDS=600
MONITOR_INTERVAL_SECONDS=60
STANDBY_REFRESH_SECONDS=120
RECOVERY_MAX_RETRY=3

# Web 后台
PANEL_PASSWORD=请换成你的强密码
PANEL_SESSION_TTL_SECONDS=86400

# 首次部署镜像与本地 profile
# 已确认发布镜像可拉取时使用 GHCR；从当前源码构建时改为 APP_IMAGE=topicbackup:local
APP_IMAGE=ghcr.io/moeacgx/topicbackup:latest
LOCAL_APP_PORT=8001

# 更新中心
UPDATE_REPO=moeacgx/TopicBackup
UPDATE_GITHUB_TOKEN=
UPDATE_CHECK_INTERVAL_SECONDS=600
UPDATE_HTTP_TIMEOUT_SECONDS=15
UPDATE_NOTIFY_ENABLED=true
SELF_UPDATE_ENABLED=true
SELF_UPDATE_DOCKER_ONLY=true
SELF_UPDATE_WORK_DIR=/app/data/self_update
SELF_UPDATE_EXECUTABLE_NAME=topicbackup
SELF_UPDATE_ASSET_PREFIX=topicbackup
SELF_UPDATE_RESTART_DELAY_SECONDS=2
```

- 部署时请替换所有示例值；`PANEL_PASSWORD` 必须改为强密码。`DATABASE_PATH` 默认使用 `data/topic_backup.db`，在 Docker 中即 `/app/data/topic_backup.db`。
- `UPDATE_REPOSITORY` 是旧版兼容别名；未显式设置 `UPDATE_REPO` 时才会作为回退读取。如需兼容旧配置，可保留 `UPDATE_REPOSITORY`。
- 直接运行 `python run_server.py` 时可用 `APP_HOST`（默认 `0.0.0.0`）和 `APP_PORT`（默认 `8000`）控制监听；本地直接运行时建议设为 `APP_HOST=127.0.0.1`。

</details>

<details>
<summary>旧版本升级与数据沿用</summary>

- **数据库沿用**：默认优先使用 `data/topic_backup.db`；如果未显式配置 `DATABASE_PATH`，新库不存在且同目录存在旧库 `data/telegram_auto_clone.db`，程序会自动继续使用旧库。显式配置的 `DATABASE_PATH` 始终优先；`.env.example` 默认把这行注释掉以便自动识别旧库，若你手动填写了新的路径，请自行迁移旧库或改回旧路径。
- **旧环境变量兼容**：未显式设置 `UPDATE_REPO` 时，旧 `UPDATE_REPOSITORY` 若为自定义仓库会继续沿用，若为旧默认 `moeacgx/TelegramAutoClone` 则自动迁移到 `moeacgx/TopicBackup`；旧的 `SELF_UPDATE_EXECUTABLE_NAME` / `SELF_UPDATE_ASSET_PREFIX`（如 `telegram-auto-clone`）会在应用和容器入口脚本中自动规范为 `topicbackup`。
- **旧自更新目录**：入口脚本检测到 `current/` 只含旧可执行文件名 `telegram-auto-clone` 时不会再启动它，而是把该目录隔离到 `failed-*` 并回退到镜像内置版本，避免旧程序污染新版本目录。
- 升级前建议先备份 `data/`（含 SQLite 数据库和话题头像）和 `sessions/`（Telegram 登录会话）；`sessions/` 丢失后需要重新登录用户账号，`data/` 丢失会丢失任务组、绑定、备用池和队列记录。

</details>

<details>
<summary>本地运行（Docker local profile / 直接 Python）</summary>

**Docker local profile（推荐用于验证源码）**

```bash
docker compose --profile local up -d --build app-local
```

访问 `http://localhost:8001`，可在 `.env` 用 `LOCAL_APP_PORT` 改端口。它和 `app` 服务共用容器内数据目录（宿主机 `./data`、`./sessions`），不要同时启动两个实例。

**直接 Python 运行（Python 3.11）**

```bash
python -m venv .venv
# 激活虚拟环境后执行
pip install -r requirements.txt
# 先复制并调整 .env：数据目录改为本地相对路径，例如 DATABASE_PATH=data/topic_backup.db
APP_HOST=127.0.0.1 APP_PORT=8000 python run_server.py
```

直接运行时请把 `.env` 中容器绝对路径（如 `/app/data/...`、`/app/sessions`）改为本机路径，并建议设置 `APP_HOST=127.0.0.1`。自更新默认只支持 Docker 容器内执行（`SELF_UPDATE_DOCKER_ONLY=true`）；非容器环境需要关闭/忽略自更新入口，或自行使用发布包管理。

</details>

## 在线更新、回退与发布产物

### 面板内一键更新（推荐）

1. 在「更新中心」点击「检查更新」，读取 `UPDATE_REPO` 对应的 GitHub 最新 Release（私有仓库需配置 `UPDATE_GITHUB_TOKEN`）。
2. 面板显示当前版本、最新版本、发布时间和更新日志；有新版本且当前架构有匹配资产时可执行更新。
3. 点击「下载更新并重启」，下载并显示下载进度、校验、解压和部署阶段。
4. 部署前会把旧版本目录保留为 `/app/data/self_update/previous`，新版本切换到 `/app/data/self_update/current`；成功后请求退出，由 Compose 的 `restart: unless-stopped` 拉起入口脚本，入口脚本优先运行 `current` 中的新版本。
5. 更新成功后可在更新中心点击「回退到上一版本」切回 `previous` 并重启；首次更新前运行的是镜像内置版本时，也会创建镜像回退标记，回退按钮同样可用。

说明：

- 更新中心默认只允许在 Docker 容器内执行自更新；`SELF_UPDATE_ENABLED=false` 可关闭更新功能。`SELF_UPDATE_DOCKER_ONLY=true` 时非容器环境不可执行更新。
- 下载、大小校验、解压、可执行文件检查和运行目录校验失败时不会替换 `current`；异常会保留在状态中并显示原因。
- 更新包切换前会检查普通文件、非空、脚本或目标架构 ELF，并校验 `app/static`、`app/templates` 等运行目录；入口脚本启动前会执行 `--version` 自检，失败时隔离异常目录并尝试上一版本或镜像内置版本。
- 当前 Release 工作流只构建 `linux-x64` 更新包；更新服务支持按 `SELF_UPDATE_ASSET_PREFIX` 匹配 `topicbackup-linux-x64.zip` / `topicbackup-linux-arm64.zip`，若你自行提供 arm64 资产，名称需符合该前缀和架构规则。
- 面板内自更新不依赖 `watchtower`，也不要求手工执行 `docker compose pull`。

### 面板无法打开时手动回退

优先使用面板的回退按钮。若面板已无法打开，先在宿主机停止容器，再处理持久目录中的版本目录（先确认目录存在）：

```bash
docker compose stop app
cd ./data/self_update
mv current "current.failed-$(date +%s)"
mv previous current
cd ../..
docker compose up -d app
```

如果希望回到镜像内置版本，而不是上一份更新包，可在停止容器后移走/备份整个 `./data/self_update` 再启动；`previous` 中如果只有 `.image_version` 标记，入口脚本会按镜像内置版本启动。清空自更新目录不会删除数据库、任务配置或 Telegram 会话。若使用 `APP_IMAGE=topicbackup:local`，重建镜像后请确认旧的自更新 `current/` 不会继续覆盖你刚构建的镜像版本。

### 发布产物与镜像 CI

- **Docker 镜像工作流**（`.github/workflows/docker-image.yml`）：在推送到 `main`、推送 `v*` 标签、PR 和手动触发时运行；构建 `linux/amd64` 与 `linux/arm64`，非 PR 事件推送到 `ghcr.io/<owner>/<repo>`。标签包含默认分支的 `latest`、`v*` 标签名和短 SHA。默认上游镜像示例为 `ghcr.io/moeacgx/topicbackup`，Fork 部署请改成自己的镜像地址，并确认目标包已实际发布且部署机有拉取权限（私有包需 `docker login ghcr.io`）。
- **Release 更新包工作流**（`.github/workflows/release-package.yml`）：推送 `v*` 标签时在 Linux x64 上用 PyInstaller 构建独立程序，写入 `VERSION`，打包并上传资产 `topicbackup-linux-x64.zip` 到对应 GitHub Release。仓库配置了工作流不代表当前提交已经对应某个已发布 Release；源码部署请始终使用前面的本地构建步骤。
- 版本号不在 `.env` 中；开发态读取根目录 `VERSION`，正式镜像和更新包在构建/发布时写入各自的 `VERSION` 文件。
