# TopicBackup

把 Telegram 群里的「资源更新」话题绑定到一个频道，之后发到这个话题的消息就会自动备份到该频道。频道失效时，TopicBackup 会从备用池选取新频道，切换绑定并补回历史消息。

在 Web 面板绑定话题和频道、管理备用池。用 Telegram Bot 可以查看状态、启停任务组和处理恢复任务。

## 快速开始

需要 Docker 和 Docker Compose v2。

以下命令都在项目根目录执行。

### 1. 准备 `.env`

```bash
cp .env.example .env
```

必填三项。

- `API_ID`、`API_HASH` 用于登录 Telegram 用户账号，在 <https://my.telegram.org> 的「API development tools」获取。
- `BOT_TOKEN` 是 Bot Token，在 Telegram 找 `@BotFather` 用 `/newbot` 创建 Bot 获取。
- `PANEL_PASSWORD` 是 Web 面板登录密码，请改成强密码。

以下为可选配置。

- `ADMIN_IDS` 可留空。部署后可在 Web 面板添加 Bot 管理员，也可以在这里填写初始管理员 Telegram 数字 ID。
- `NOTIFY_CHAT_ID` 是可选的通知群或频道整数 ID，可在 Web 面板「系统设置 → Telegram 通知」中设置并支持话题模式；不需要通知时保持该行注释，不要留空。

其他可选配置见 [.env.example](.env.example)。`.env`、`sessions/` 和 `data/` 含凭据或运行数据，不要提交或公开。

### 2. 启动（二选一）

**源码部署（推荐）**

```bash
docker compose --profile local up -d --build app-local
```

打开 `http://localhost:8001`。端口可在 `.env` 用 `LOCAL_APP_PORT` 修改。

**已发布镜像**

确认当前仓库对应的镜像已实际发布且可以拉取，并让 `.env` 的 `APP_IMAGE` 指向它。

```bash
docker compose pull app
docker compose up -d app
```

打开 `http://localhost:8141`。

两种方式只选一种，不要同时启动。`app` 和 `app-local` 共用 `./data`、`./sessions` 和同一个 Bot Token，同时运行会争用数据库、会话和 Bot 轮询。

修改 `.env` 后要重建对应容器。源码服务执行 `docker compose --profile local up -d --force-recreate app-local`。镜像服务执行 `docker compose up -d --force-recreate app`。源码改动需要重新构建时再加 `--build`。

### 3. 在面板完成首次配置

1. 用 `PANEL_PASSWORD` 登录面板，进入「系统设置 → Bot 管理员」，填入 Telegram 数字用户 ID 并添加。管理员 ID 可从 Telegram 客户端或 ID 查询 Bot 获取。
2. 进入「Telegram 登录状态」，用手机号或扫码登录用于克隆的 Telegram 用户账号。Bot 账号由 `BOT_TOKEN` 自动登录，不需要在这里登录。
3. 在「超级群任务组」添加源超级群。支持 `-100...` ID、`@username` 和 `t.me` 链接。源群要开启论坛话题，登录的用户账号要能访问。
4. 选择任务组并「同步当前任务组话题」。新话题默认停用，勾选需要克隆的话题。
5. 选择目标频道。先把 Bot 设为频道管理员，至少允许发帖、删消息和修改频道信息，并确保登录的用户账号也能发帖。在话题行输入频道 ID、`@username` 或链接后点击「绑定」。绑定或恢复会修改频道标题，配置了头像时也会改频道头像。
6. 在「备用频道池」每行粘贴一个频道后批量添加。运行期间把 Bot 设为频道管理员会自动发现候选频道，之前已设置的频道请手动添加。主账号必须加入频道并有发布消息权限，Bot 需要发布消息和修改频道信息权限。权限不全时频道列在「等待权限核对」，补齐后由定时检查或「检查可用性」将其加入备用池。取用前会再次核对权限并由 Bot 发送和删除探测消息。
7. 在已启用的话题里发一条新消息，目标频道应收到备份。绑定只处理之后的新消息。需要历史消息时，在任务组话题详情中点击「回补历史消息」选择范围。

## 工作方式

```mermaid
flowchart TD
    T["已启用的源话题"] -->|绑定| C["当前频道"]
    T -->|新消息实时克隆| C
    C -->|失效| Q["封禁记录与恢复队列"]
    S["备用频道池"] -->|按顺序取用| Q
    Q -->|换绑并回补历史| N["新的当前频道"]
```

只有源任务组已启用、话题已启用、绑定生效且用户账号已登录时，后续新消息才会克隆。Bot 用于频道探测、同步频道资料、发现备用频道和管理交互。

私有频道可以直接用频道 ID 绑定。在「管理话题 → 频道用户名」填写 `News{数字:3}` 这样的模板后，可点击「立即修改用户名」，核对频道和候选名后确认。设置用户名会让私有频道公开。单次修改可在自动设置关闭时使用，只有名称被占用时才按模板重试。要让后续换绑也使用该规则，请勾选自动设置并保存。

在「系统设置 → 文件夹同步服务」选择任务组，点击「选择文件夹和分享链接」即可配置该组的同步目标。内置模式首次配置会读取当前登录账号的文件夹。

## 频道失效与恢复

- 实时发送或定时巡检确认频道失效后，会记录到「封禁记录」并创建恢复任务。同一话题不会重复排队。仅收到 `CHAT_RESTRICTED` 或发帖权限不足提示时保留原绑定，请核对 Bot 和用户账号的频道权限。
- 恢复任务会按顺序取备用频道，切换绑定，同步话题标题和头像，并从话题起点或上次检查点回补历史。没有可用备用频道时任务会等待，补充后自动继续。
- 恢复任务在面板「封禁与恢复」查看。这里可以手动巡检、执行任务、从检查点继续、从头重跑、停止或删除任务。
- 恢复失败时最多尝试 `RECOVERY_MAX_RETRY` 次，默认 3 次，包含首次尝试。
- 手动历史回补在任务组的话题详情中点击「回补历史消息」，可选择全部历史、指定起止区间或从指定 ID 到创建任务时的最新消息。范围在创建时固定，断点继续与按原范围重跑都保留原范围。历史回补没有内容去重，目标频道已有消息时可能重复，建议使用空频道。
- 已被话题绑定的频道不能直接从备用池删除，需要先解除绑定。

## Bot 管理员与登录

### 管理员

- 面板「系统设置 → Bot 管理员」可以添加和删除管理员，保存后立即生效。列表标注来源是「环境变量」还是「面板添加」。
- 管理员 ID 必须是纯数字 Telegram 用户 ID，最大值为 `4503599627370495`。
- 删除环境变量提供的管理员不会修改 `.env`。数据库会记录移除结果，重启后仍然保持移除。之后在面板重新添加同一 ID 可恢复权限。
- 删除管理员会取消该用户正在进行的登录和扫码，并释放登录流程。不会主动发送 Telegram 消息。其他管理员和已登录的共享 Telegram 用户账号不受影响。
- 最后一个管理员也可以删除，之后仍可在 Web 面板重新添加。
- 手工修改 `.env` 里的 `ADMIN_IDS` 后，需要按启动步骤重建对应容器。面板添加和删除不需要重启。

### 命令

以下命令只在 Telegram 私聊 Bot 时有效。

| 命令 | 作用 |
| --- | --- |
| `/start`、`/menu` | 打开管理主菜单 |
| `/status` | 查看运行状态 |
| `/account` | 查看账号状态、退出登录 |
| `/login` | 登录 Telegram 用户账号 |
| `/logout` | 退出当前 Telegram 用户账号 |
| `/update` | 打开更新中心 |
| `/cancel` | 取消当前登录流程 |
| `/help` | 查看命令说明 |

主菜单可以管理任务组、恢复队列、系统设置和更新。Bot 的系统设置不含 Bot 管理员增删，管理员在 Web 面板维护。

手机号和扫码登录与 Web 面板共用同一个 Telegram 用户账号会话。同一时间只允许一个登录流程。手机号登录需要验证码，开启两步验证的账号还要提交密码。验证码可带空格输入，系统会清理并删除消息。二维码过期后自动刷新。发送 `/cancel` 可随时取消。在 Bot 用 `/login` 换号前，先发送 `/logout` 并确认。

## 通知

在 Web 面板「系统设置 → Telegram 通知」设置接收通知的群或频道 ID（支持负数，例如 `-1001234567890`），并可开启话题模式填写正整数话题 ID。保存后立即生效并持久化，重启后保留。清空群或频道 ID 并保存会明确关闭通知；面板保存的配置优先于环境变量。

也可以继续使用环境变量 `NOTIFY_CHAT_ID`（可选整数，未在面板保存过时作为普通会话通知目标）。不需要通知时保持这一行注释，不要留空。Bot 需要在目标群或频道内并具备发言或发帖权限；开启话题模式后所有通知都会带 `message_thread_id` 发送，话题无效或权限不足时记录失败，不会改发到群或频道的默认会话。

恢复完成、频道失效、恢复停止、恢复失败、频道用户名更新和版本提醒采用 Telegram 原生富文本文章。标题、短摘要和频道或话题链接直接展示，统计、ID、断点、失败原因等放在默认折叠的详情中。接口不支持富文本时，Bot 会向同一目标发送带可展开引用的 HTML 消息。`UPDATE_NOTIFY_ENABLED` 控制新版本提醒，同一版本成功通知后会跳过重复提醒。

在「文章预览」中选择模板，点击「发送测试消息」，Bot 会将示例发送到当前填写的群、频道或指定话题。消息标题以【测试通知】开头。可以先试发再保存，只有点击「保存设置」才会更改正式通知的接收位置。

## 常用配置

完整配置和注释见 [.env.example](.env.example)。

- `DATABASE_PATH` 默认使用 `data/topic_backup.db`。
- `SESSIONS_DIR` 存放 Telegram 登录会话。
- `TOPIC_AVATAR_DIR` 存放话题头像。
- `CLONE_DOWNLOAD_TEMP_DIR` 存放下载和改写的临时文件。配置该专用目录后，启动时及之后每小时只清理带本程序归属标记、超过配置清理阈值（默认 24 小时，可在系统设置性能设置中调整为 1–72 小时）且未被活动任务占用的 `tg_clone_*` 目录，依赖 POSIX 文件锁。未标记目录、符号链接、系统临时目录和根目录不会扫描删除。
- `FAST_TELETHON_CONNECTIONS` 是上传并行连接数的初始/回退默认值，默认 4，范围 1–8；完整运行参数由系统设置「性能设置」保存并立即生效。小文件会自动减少连接，只剩 1 个连接时直接使用原生上传。
- `FAST_TELETHON_PART_SIZE` 是上传分片字节数，仅支持 32768、65536、131072、262144、524288，其他值回退 524288。
- `BOT_LOGIN_TIMEOUT_SECONDS` 默认 600 秒。
- `MONITOR_INTERVAL_SECONDS` 默认 60 秒。
- `RECOVERY_MAX_RETRY` 默认 3 次。
- `PANEL_SESSION_TTL_SECONDS` 默认 86400 秒。
- `UPDATE_REPO` 指定 GitHub 更新仓库，私有仓库可配置 `UPDATE_GITHUB_TOKEN`。
- `LOCAL_APP_PORT` 是源码服务 `app-local` 的端口，默认 8001。

Web 面板「性能设置」提供节省、均衡（默认）、高性能、满速四档，并可分别微调历史下载组并发、实时下载重传并发、MD5 改写并发文件数、单文件上传连接上限以及异常残留清理时间，保存后立即生效；任务组还能单独覆盖 MD5 策略。现有 Bot 系统设置仍可切换「下载后修改媒体 MD5」和下载组并发，并与面板的同一配置保持同步。GIF 会流式写入注释来修改 MD5 并保持动画。非 GIF 图片超过 16 MiB 或解码像素超过 1600 万，以及非 GIF 动画，会保留原文件以控制内存。文本消息不会进入下载分支。普通文档和压缩包默认不改文件字节。安装 `cryptg`、`fasttelethonhelper` 和 `ffmpeg` 时会自动启用对应优化。

## 后台安全

- `PANEL_PASSWORD` 留空时程序拒绝启动。登录成功后使用 `HttpOnly` 会话 Cookie，默认 24 小时有效。左侧「退出后台」可以立即退出。
- 未登录只能访问登录页。其他管理接口都需要有效会话。
- 请把面板放在 HTTPS 反向代理或防火墙后，必要时再加 BasicAuth 或 IP 白名单。不要公开 `.env`、`sessions/` 或数据库。

<details>
<summary>旧版本升级与数据沿用</summary>

- 默认使用 `data/topic_backup.db`。没有显式配置 `DATABASE_PATH` 且新库不存在时，同目录的旧库 `data/telegram_auto_clone.db` 会被自动沿用。显式配置的 `DATABASE_PATH` 始终优先。
- 未显式设置 `UPDATE_REPO` 时，旧的 `UPDATE_REPOSITORY` 会作为回退。旧默认仓库会迁移到 `moeacgx/TopicBackup`。
- 旧的可执行文件名和更新包前缀会在应用和入口脚本中自动规范为 `topicbackup`。只含旧程序名的自更新目录会被隔离并回退到镜像内置版本。
- 升级前建议备份 `data/` 和 `sessions/`。`sessions/` 丢失后需要重新登录用户账号。`data/` 丢失会丢失任务组、绑定、备用池和队列记录。

</details>

<details>
<summary>直接运行 Python</summary>

需要 Python 3.11。

```bash
python -m venv .venv
# 激活虚拟环境后
pip install -r requirements.txt
# 调整 .env 中的容器路径为本地路径，例如 DATABASE_PATH=data/topic_backup.db
APP_HOST=127.0.0.1 APP_PORT=8000 python run_server.py
```

直接运行时请把 `TOPIC_AVATAR_DIR`、`SESSIONS_DIR`、`CLONE_DOWNLOAD_TEMP_DIR` 等路径改为本机路径。自更新默认只支持 Docker 容器内执行，非容器环境请自行管理版本。

</details>

## 更新、回退与发布

### 面板更新

1. 打开「更新中心」并点击「检查更新」。
2. 有新版本且当前架构有匹配更新包时，点击「下载更新并重启」。
3. 更新会先下载、校验、解压并部署，再重启应用。旧版本保留在 `data/self_update/previous`。
4. 更新成功后可在面板点击「回退到上一版本」。首次更新前运行的是镜像内置版本时，回退按钮也会切回镜像版本。

自更新默认只在 Docker 容器内执行。下载失败、校验失败或部署失败不会替换当前运行版本。当前 Release 工作流只提供 `linux-x64` 更新包。`SELF_UPDATE_WORK_DIR` 默认在 `data/self_update`。

### 面板打不开时手动回退

优先用面板的回退按钮。需要回到镜像内置版本时，先停止你正在使用的服务，再把整个 `./data/self_update` 改名成未占用的备份目录，最后重新启动服务。只有目录存在时才执行 `mv`。

**源码服务**

```bash
docker compose --profile local stop app-local
mv ./data/self_update "./data/self_update.bak-$(date +%Y%m%d%H%M%S)"
docker compose --profile local up -d app-local
```

**镜像服务**

```bash
docker compose stop app
mv ./data/self_update "./data/self_update.bak-$(date +%Y%m%d%H%M%S)"
docker compose up -d app
```

如果备份目录名已存在，换一个名字。重启后入口脚本找不到自更新目录，会运行镜像内置版本。备份目录可在确认无误后删除。手动回退不会删除数据库、绑定或 Telegram 会话。

### 发布产物

- 推送 `main`、`v*` 标签或手动触发时，Docker 工作流会构建 `linux/amd64` 和 `linux/arm64` 镜像。非 PR 事件推送到 `ghcr.io/<owner>/<repo>`，标签包括 `latest`、版本标签和短 SHA。默认上游镜像示例是 `ghcr.io/moeacgx/topicbackup`。Fork 部署请改成自己的镜像地址，并确认镜像已发布和可拉取。
- 推送 `v*` 标签时，Release 工作流会构建 Linux x64 独立程序并上传 `topicbackup-linux-x64.zip` 到 GitHub Release。
- 版本号不在 `.env` 中。开发态读取根目录 `VERSION`，正式镜像和更新包写入各自的 `VERSION`。
- 从源码部署不依赖已发布的镜像或 Release 更新包。
