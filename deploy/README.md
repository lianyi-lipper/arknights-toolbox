# 明日方舟 · Linux 定时部署

## 从镜像初始化

在 Linux amd64 主机安装 Docker、Compose 插件、Python 3 和 systemd。先按下文导入镜像，或直接使用已验证的本地镜像。在下面两处用同一个完整引用（`ghcr.io/lianyi-lipper/arknights-toolbox@sha256:` 加 64 位摘要）替换 `IMAGE_REF`。

```sh
docker run --rm --pull never --network none --read-only --user 0:0 --cap-drop ALL --cap-add CHOWN --security-opt no-new-privileges -v /opt/arknights-toolbox:/output IMAGE_REF init IMAGE_REF
```

只挂载本项目目录。初始化会释放下表的六个部署文件，创建 `config/` 和项目内的数据目录，并写入带镜像引用的 `.env`。省略 `init` 后面的摘要时需手动填写 `.env`。已有 `.env` 时再次初始化不会改动文件。正常任务仍以 UID 21203 运行。

补齐凭据和业务数据后再检查并启用定时器。初始化不会联网执行业务任务，也不会在宿主机启用服务。迁移前先停用旧定时器并等任务结束。

## 首次部署清单

下表也适用于手动部署。使用 `init` 后跳过已完成的步骤。

下表的相对路径均从 `/opt/arknights-toolbox/` 算起。挂载源必须是真实目录或文件，不能是软链接。

| 操作 | 路径 | 内容与权限 |
| --- | --- | --- |
| 建目录 | `/opt/arknights-toolbox/`、`config/` | `root:root`，`0700` |
| 从仓库复制 | `compose.yaml`、`preflight`、`.env.example`、`arknights-toolbox.service`、`arknights-toolbox.timer`、`README.md` | 从 `deploy/` 复制这些文件到项目目录，保留隐藏文件，不要多套一层 `deploy/`。归 root 管理 |
| 首次创建 | `.env` | 从 `.env.example` 复制，`root:root`，`0600`。已有配置请保留，镜像填法见下文 |
| 新建或恢复 | `config/account` | `21203:21203`，`0400`。按仓库的 `daily_tasks/config.example.json` 填写 `phone` 和 `password`，文件名无扩展名 |
| 新建或恢复 | `config/smtp` | `21203:21203`，`0400`。每行一项 `KEY=VALUE`，填写 `SMTP_SERVER`、`SMTP_PORT`、`SMTP_USERNAME`、`SMTP_PASSWORD`、`EMAIL_FROM`、`EMAIL_TO` |
| 建目录 | `data/daily_tasks/raw_data/`、`data/daily_tasks/archive/` | 每日原始数据和归档 |
| 建目录 | `data/gacha_tasks/raw_data/`、`data/gacha_tasks/analyze/reports/` | 寻访记录和分析报告 |
| 初始化或恢复 | `data/gacha_tasks/raw_data/gacha_records.json` | 必须包含有效的非空寻访记录，不能用空文件或 `[]` 占位 |

`data/` 及其子目录归 `21203:21203`，目录权限建议 `0700`。`JOB_HTTPS_PROXY` 可留空，仅供主机下载更新时使用。

### 准备寻访记录

- **迁移**时保留整个 `data/`，包括 `gacha_records.json` 和同目录的 `backups/`。若只剩备份，先校验并恢复原记录。
- **从零开始**时，在独立的源码目录按仓库快速开始配置 Playwright 和 `daily_tasks/config.json`，在有图形界面的环境运行 `python gacha_tasks/fetch/get_gacha_records.py`。成功后将 `gacha_tasks/raw_data/` 的全部内容复制到上表的寻访目录，确认容器用户可读写。

定时入口 `job.py` 在采集前会校验已有记录。下方的 `--smoke` 只检查依赖和挂载权限，不检查记录内容。

## 导入镜像

定时任务只使用本地镜像（`pull_policy: never`）。若本机还没有镜像，从本仓库成功的 `Publish scheduled image` 构建下载并解压归档。核对 `release.json` 中的来源和提交号，确认 `sha256sum image.tar` 的结果与 `archive_sha256` 一致后，执行 `docker load -i image.tar`。

用 `release.json` 的 `image` 标签替换下方的 `IMAGE_TAG`，将输出中以 `ghcr.io/lianyi-lipper/arknights-toolbox@sha256:` 开头的完整引用填入 `.env` 的 `ARKNIGHTS_IMAGE`，不要填镜像 ID 或 Git 提交号。

```sh
docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' IMAGE_TAG
```

## 检查与启用

在 `/opt/arknights-toolbox/` 依次检查本地镜像、配置和挂载。第二条命令会运行临时容器，两项都不会执行正式任务。

```sh
python3 -IB preflight
python3 -IB preflight --smoke
```

两项都通过后，在同一目录安装并启用定时器。任务在北京时间每天 08:00 执行，错过后不补跑。

```sh
install -o root -g root -m 0644 arknights-toolbox.service arknights-toolbox.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now arknights-toolbox.timer
systemctl list-timers arknights-toolbox.timer
journalctl -u arknights-toolbox.service -n 40
```

## 更新和回退

部署文件随镜像版本发布。通用发布工具会一起切换 `compose.yaml`、`preflight`、`README.md`、`.env.example`、服务和定时器，并同步已安装的 systemd 单元。请将个人设置放在 `.env`、`config/` 或 systemd 的独立覆盖配置中。发布工具只改 `.env` 的镜像引用，保留其他配置和数据。回退不会还原数据库或历史文件。

临时容器退出后自动移除。迁移时保留 `.releases/` 和回退镜像。不要将真实配置或数据提交到仓库或打包进镜像。
