# 通过 QQ 更新 VajraGo 资源（试运行）

这套 Compose 只启动桥接服务。它复用已登录的 NapCat，可与骰娘共存；不启动第二个 QQ 客户端，也不改骰娘的现有连接。当前只支持下载到服务器，**不会登录灰机 Wiki 或发布页面**。

## 在服务器上准备

从包含本目录的分支运行：

```bash
cd deploy/qq
umask 077
cp bridge.env.example bridge.env
mkdir -p work
cp config.ini.example work/config.ini
cp ../../skip.txt work/skip.txt
sudo chown -R 10001:10001 work
```

编辑 `bridge.env`：填机器人 QQ、允许的群号、允许发指令的 QQ。群号和操作人有多个时，用逗号分隔，不留空格。`QQ_REPORT_TOKEN` 和 `QQ_API_TOKEN` 用两个不同的随机值（各可用 `openssl rand -hex 32` 生成），只保存在本机，不发进群。技能图标的 ID 范围写在 `work/config.ini`，不作为群指令参数。可在不需要正式下载的情况下先验证群指令。

创建专用 Docker 网络，把现有 NapCat 容器加入；将下例中的容器名替换为现有容器名：

```bash
docker network create vajra-qq-net
docker network connect --alias napcat vajra-qq-net <NapCat容器名>
docker compose up -d --build
```

网络已存在就不重复创建。若 NapCat 由 Compose 重建，建议在其 Compose 文件中也声明这个外部网络和 `napcat` 别名，这样下次重建不会丢连接。

## 在 NapCat WebUI 添加两条独立连接

1. **HTTP 服务器**：用于桥接回群消息。监听容器内的 `0.0.0.0`，用一个未占用且未对外映射的端口，示例为 3000；若使用别的端口，改 `QQ_API_URL`。将访问 Token 设为 `QQ_API_TOKEN`。只在容器网络内使用，不添加 Docker 公网端口映射。
2. **HTTP 客户端**：事件上报地址填 `http://vajra-qq:8091/onebot/event`，选择数组消息格式，关闭上报自身消息。将用于生成 `X-Signature` 的上报 Token/密钥设为 `QQ_REPORT_TOKEN`。保持现有骰娘连接不动。桥接拒绝缺失或错误签名，不能靠关认证解决配置问题。

可对照 [NapCat 网络配置](https://github.com/NapNeko/NapCatDocs/blob/main/src/config/basic.md) 和 [OneBot 11 HTTP 规范](https://github.com/botuniverse/onebot-11/blob/master/communication/http.md)。WebUI 字段名称取决于已装版本。

## 验收

由白名单 QQ 到白名单群，使用 QQ 的真实 @ 功能，发送 `@机器人 更新状态图标`。默认是 `QQ_DRY_RUN=1`，应收到“已识别，没有执行下载”。其他群、其他人、未 @、重复事件和任意自定义命令不会触发任务。

验证后可在服务器上将 `QQ_DRY_RUN` 改为 `0`，运行 `docker compose up -d` 重建桥接，再触发同一条命令。状态图标用分支内置历史快照；新增索引和资源分别保存在 `work/data` 和 `work/IMAGE`。这是持续保存的工作目录，不要每次清空。更新同一时间只跑一个，忙时不会入队。

另有 `@机器人 更新技能图标`、`@机器人 更新进度`、`@机器人 更新帮助`。退出码为零只代表任务结束，下载细节看 `docker compose logs --tail 100 vajra-qq`，群里不会转发日志。停用桥接可执行 `docker compose stop vajra-qq`，不影响骰娘。
