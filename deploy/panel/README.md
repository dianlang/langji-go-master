# VajraGo 手机更新台

独立于 QQ、NapCat 和骰娘。支持图片、数据与 Wiki 变更预览。游戏任务需要单独配置会话；Wiki 发布默认禁用。状态索引、下载文件及最近一次任务状态保存在服务器的工作目录内。默认仅试运行。

## 初始化

进入这个分支的部署目录，创建可持久化的数据目录和独立随机密码：

```bash
cd deploy/panel
umask 077
mkdir work
cp config.ini.example work/config.ini
cp ../../skip.txt work/skip.txt
openssl rand -hex 32 > panel-password
sudo chown -R 10001:10001 work panel-password
docker compose up -d --build
```

首次初始化才生成密码、复制默认配置；已经部署的实例不要重复覆盖。登录账号固定为 `operator`，密码是生成的文件内容，通过私聊或密码管理器单独共享，**不要贴进群公告**。点击正式技能更新前，先在 `work/config.ini` 设定 `sk_start` 和 `sk_end`。状态下载沿用本分支内置历史数据和增量扫描。

## 手机访问

Compose 只把应用绑定到服务器的 `127.0.0.1:8092`。可以先从本机使用 SSH 本地端口转发测试：

```bash
ssh -N -L 8092:127.0.0.1:8092 <服务器SSH地址>
```

然后在浏览器打开 `http://127.0.0.1:8092`。若要让手机和同伴访问，使用现有的 **HTTPS 反向代理**，将一个独立域名转发到 `127.0.0.1:8092`。例如在宿主机已有的 Caddy 配置中，将下面的域名换成自己的、已解析至服务器的域名：

```caddyfile
update.example.com {
    reverse_proxy 127.0.0.1:8092
}
```

如果代理在另一个容器中，改用共享网络或可达的宿主机地址；不能将代理容器内的 `127.0.0.1` 当成宿主机。不要把 8092 直接发布到公网；浏览器的登录凭据需要 HTTPS 保护。只分享网页登录链接给需要操作的人。若 QQ 内置浏览器没有弹出登录框，请在系统浏览器打开。

## 验收

1. 登录后点「更新状态 / Buff 图标」，应显示「试运行通过」。刷新页面仍可看到最近一条结果。
2. 正式下载前，确认已有工作目录备份、外网能访问 GBF CDN、HTTPS 与权限已验证。设置 `PANEL_DRY_RUN=0` 后重新执行 `docker compose up -d`。
3. 正式任务一次只运行一个，页面自动刷新。任务结束不代表每张图都下载成功，具体结果看 `docker compose logs --tail 100 vajra-panel`。首次下载可能较久。只运行一个面板实例，不要用另一个进程同时写同一个工作目录。

还未接入 DeepSeek。Wiki 发布需要另外启用，且每项须单独审核确认。

## 扩展任务与发布权限

- **图片**：状态 / Buff、技能、角色、皮肤、召唤、武器、武器技能、道具、主角职业，以及依次下载全部图片。武器技能需游戏会话。想把新图放入待上传区，在工作配置设 `[IMAGE] new = yes`，并检查 `work/IMAGE/new`。每次预览最多取按名称排序的 100 张普通图片。
- **数据**：新增资源、补查历史 ID、重新下载武器、游戏公告和 TABX 备份。需要游戏会话的按钮有标记：服务器工作目录放项目原有格式的私有 `cookies.json` 和 `[SIM] user_agent`。不要把游戏会话发给别人，或放进仓库和公网试用环境。
- **Wiki 预览**：可准备 TABX（Excel 文件放在 `work/excel`）、各类条目和 AutoDB、动画、必得或卡池 UP 内容、待上传图片。先查看一条条候选内容，再用发布按钮；每次只发布当前一项。对方修订或图片内容已变化时拒绝发布。动画生成也可能更新工作目录内的本地 Excel，建议先备份。
- **发布默认禁用**：仅在受信任的正式实例上配好凭据后，以 `PANEL_DRY_RUN=0`、`PANEL_ALLOW_WIKI_WRITE=1`、`PANEL_WIKI_SECRET=/容器内/只读凭据文件` 启用。凭据是包含 `username`、`password` 的 JSON，单独挂载为只读，不放在网页或源码中。启用凭据不会自动发布；需要操作者在单项预览中再次确认。
- **公网演示**应另起实例，使用 `PANEL_DEMO=1`，绑定本机环回、经 HTTPS 代理，独立目录、无正式凭据。演示用模拟内容，不执行下载或发布。在服务器本身运行演示时不需要装 Python 第三方依赖。

使用 Compose 时可通过 `PANEL_WIKI_SECRET_HOST=/安全路径/wiki.json PANEL_DRY_RUN=0 docker compose -f compose.yaml -f compose.wiki.yaml up -d` 启用审核后发布；凭据文件须可被容器用户 10001 读取。

### DragonPit 4：先验证只读 API

在灰机舰桥「个人设置 → API 管理」铸造 API 授权 Key。它和 Wiki 登录密码、编辑器桥接配对码是三样东西；不要把 Key 放进仓库、网页输入框、URL 或发布凭据的 JSON。

把一行 Key 放入工作目录外的私有文件（只允许服务账号读取）。桌面命令行和更新台都识别 `HUIJI_AUTH_KEY_FILE`；也可用 `HUIJI_AUTH_KEY` 环境变量，文件优先。程序只向 GBF Wiki 的 HTTPS `api.php` 添加 `X-Authkey`，不自动跟随 API 重定向。没配 Key 时仍可运行不联网的演示、试运行以及不访问灰机 API 的任务。

在更新台所在机器先验证只读连接，不需要面板密码或 Wiki 登录信息：

```sh
HUIJI_AUTH_KEY_FILE=/安全路径/huiji-api-key python vajra_panel.py --check-wiki
```

用 Compose 时，在本目录设置 `HUIJI_AUTH_KEY_HOST`（Key 文件绝对路径，须允许容器用户 10001 只读访问），用独立挂载启用 Key：

```sh
export HUIJI_AUTH_KEY_HOST=/安全路径/huiji-api-key
docker compose -f compose.yaml -f compose.auth.yaml run --rm vajra-panel python /app/vajra_panel.py --check-wiki
PANEL_DRY_RUN=0 docker compose -f compose.yaml -f compose.auth.yaml up -d --build
```

通过后，先在不挂载 `compose.wiki.yaml` 的情况下试一个真实文字预览。这可以读取线上修订，但不能发布。经预览验证后，如需发布，再叠加 `-f compose.wiki.yaml`、配置机器人登录凭据，保留原有逐条确认流程。若看到「Wiki API 授权或访问失败」，先检查 Key 文件路径、容器权限和灰机访问权限；不要把错误当成没有变更。
