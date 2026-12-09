# VajraGo 手机更新台

独立于 QQ、NapCat 和骰娘。当前支持下载状态/Buff 图标和技能图标，不使用游戏 Cookie 或灰机 Wiki 凭据，不会发布内容。状态索引、下载文件及最近一次任务状态保存在服务器的工作目录内。默认仅试运行。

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

还未接入 DeepSeek 和 Wiki 发布。后续若加自然语言，仍只映射固定任务；Wiki 发布应单独显示变更预览并确认。
