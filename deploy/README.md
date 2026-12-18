# 明日方舟 · 独立定时部署

将 `compose.yaml` 与 Python 脚本 `preflight` 放入 `/opt/arknights-toolbox/`。使用 root 管理该目录，权限 0700。将 `.env.example` 复制为仅 root 可读写的 `.env`，填入已校验的本机镜像完整摘要和所需变量。镜像必须已导入 Docker。定时任务离线启动镜像，业务请求按项目自身配置联网。

凭据文件为 `config/account`、`config/smtp`。所有者 UID 为 21203，权限 0400。数据目录需允许该用户读写。在 `data/` 下准备 `daily_tasks/raw_data`、`daily_tasks/archive`、`gacha_tasks/raw_data` 和 `gacha_tasks/analyze/reports`，保留已有档案。 不要将凭据、真实环境变量或数据提交到仓库。

## 验证与启用

在服务器项目目录执行以下命令。第一项检查镜像与挂载，第二项使用临时容器做只读业务检查。两者均不会执行正式任务。

```
python3 -IB preflight
python3 -IB preflight --smoke
```

将同名的 `.service` 和 `.timer` 文件安装到 `/etc/systemd/system/`。计划为 `*-*-* 08:00:00 Asia/Shanghai`。迁移前先确认没有同一任务正在执行，停用原定时器，避免重复触发。

```
systemctl daemon-reload
systemctl enable --now arknights-toolbox.timer
systemctl list-timers arknights-toolbox.timer
journalctl -u arknights-toolbox.service -n 40
```

服务在启动前校验本机镜像、配置和挂载，然后由 systemd 直接执行 Compose。容器退出后自动移除，持久化数据保留。版本历史可放在本目录的 `.releases/`，调度无需访问版本管理工具。
