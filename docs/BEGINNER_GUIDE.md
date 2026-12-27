# 🐣 新手指南：5 分钟用上 SSH-LICCO

这篇指南专为第一次使用 MCP 或不太熟悉命令行的朋友准备，按步骤操作即可让 AI 安全地帮你管理服务器。

---

## 一、开始前准备

1. **Python 3.10+**
   - 在终端输入 `python --version`（macOS/Linux 可能是 `python3 --version`）确认版本号 ≥ 3.10。
2. **一台能通过 SSH 登录的服务器**
   - 准备好服务器 IP/域名、端口（默认 `22`）、用户名，以及密码或 SSH 私钥路径。
3. **支持 MCP 的 AI 客户端**
   - 例如 Cursor、Trae、Claude Desktop、Windsurf 或 VS Code MCP 插件。

---

## 二、安装 SSH-LICCO

在终端运行：

```bash
pip install ssh-licco
```

安装完成后，你会同时获得两种启动方式：
- `python -m ssh_mcp`（推荐，跨平台最稳定）
- `ssh-licco`（如果 Python 的 `Scripts` / `bin` 目录已加入 `PATH`）

---

## 三、在 AI 客户端里配置 MCP

打开你的 AI 客户端的 MCP 配置文件，加入下面这段配置（注意 `command` 和 `args` 需要分开写）：

```json
{
  "mcpServers": {
    "ssh": {
      "command": "python",
      "args": ["-m", "ssh_mcp"],
      "env": {
        "SSH_HOST": "你的服务器IP",
        "SSH_USER": "你的用户名",
        "SSH_PASSWORD": "你的密码",
        "SSH_PORT": "22",
        "SSH_SECURITY_LEVEL": "balanced",
        "SSH_BASE_DIR": "/home",
        "SSH_LOCAL_BASE_DIR": "/你的本地项目目录"
      }
    }
  }
}
```

> **提示**：
> - 如果用私钥登录，把 `"SSH_PASSWORD"` 换成 `"SSH_KEY_PATH": "/你的/.ssh/id_ed25519"`。
> - Windows 路径在 JSON 里需要写双反斜杠，例如 `"C:\\Users\\你的用户名\\Projects"`。
> - 如果只连特定目录（如 `/var/www` 或 `/opt/app`），把 `SSH_BASE_DIR` 改成对应目录即可；`SSH_LOCAL_BASE_DIR` 用于限定本地上传/下载的根目录（默认是启动进程时的当前目录）。
> - 配置保存后，**重启或重载 MCP 服务**生效。

---

## 四、第一次连接与主机密钥校验

为了防止中间人攻击，SSH-LICCO 默认开启严格主机密钥校验（`SSH_STRICT_HOST_KEY_CHECKING=true`，`accept_new_host_key=false`）。首次连接新服务器时，如果 `~/.ssh/known_hosts` 里还没有它的指纹，连接会被拒绝并给出提示。

两种推荐处理方式：

1. **提前写入 `known_hosts`（最推荐）**：
   ```bash
   ssh-keyscan -p 22 你的服务器IP >> ~/.ssh/known_hosts
   ```
   或者先用系统自带的 `ssh user@你的服务器IP` 登录一次并输入 `yes`。
2. **在对话里显式信任首次连接**：
   直接告诉 AI：「连接我的服务器，首次连接请开启 `accept_new_host_key=true` 保存主机密钥」。

---

## 五、常用对话示例

配置好之后，可以直接用自然语言让 AI 干活：

- **查状态**：「帮我连上服务器，看看内存、磁盘和 Docker 容器状态。」
- **查日志**：「查看 `/home/app/logs/app.log` 最后 100 行报错。」
- **传文件**：「把本地的 `dist/app.tar.gz` 上传到服务器的 `/home/deploy/`。」
- **安全删文件**：「用 SFTP 删掉服务器上的 `/home/deploy/old-cache` 目录。」（见下方安全说明）

---

## 六、内置安全护栏（不用担心 AI 乱删库）

默认配置（`balanced` + `SSH_FORBID_RM_COMMANDS=true`）自带以下保护：

1. **灾难性命令无条件硬拦截**：`rm -rf /...`、`mkfs.*`、写裸盘 `dd`、fork bomb、`chmod -R 777 /` 等在任何安全级别下都会被直接拒绝。
2. **shell `rm` 默认禁用，改用 SFTP 受控删除**：
   - 直接在命令行执行 `rm` / `rmdir` / `unlink`（包括 `sudo rm`、`xargs rm`、`bash -c "rm ..."`）会被拦截。
   - **安全替代**：直接让 AI 使用 `ssh_file_transfer(direction="delete", ...)` 删除远程文件或目录，支持 `remote_paths` 批量删除与 `recursive=true` 递归删除，且会自动拦截 `/etc`、`/root`、`C:\Windows` 等系统敏感路径与路径遍历。
   - 如确需放开 shell `rm`，在 MCP 的 `env` 中设置 `"SSH_FORBID_RM_COMMANDS": "false"` 并重启。
3. **远程与本地目录隔离**：
   - 远程路径受 `SSH_BASE_DIR`（默认 `/home`）和系统敏感目录黑名单限制。
   - 本地上传/下载受 `SSH_LOCAL_BASE_DIR`（默认当前工作目录）限制，且禁止传输 `.ssh`、`.aws`、`.gnupg` 凭证目录。

更多安全策略细节见 [安全边界与加固配置](SECURITY.md)。

---

## 七、常见问题排查

| 现象 / 报错关键词 | 原因 | 解决方法 |
|---|---|---|
| `Connection failed ... known_hosts` / `host key` | 首次连接新服务器，`known_hosts` 中无记录 | 运行 `ssh-keyscan -p 22 <host> >> ~/.ssh/known_hosts`，或在首次调用 `ssh_connect` 时传 `accept_new_host_key=true` |
| `Local path is outside SSH_LOCAL_BASE_DIR` | 本地上传/下载路径不在允许的本地根目录内 | 在 MCP `env` 中设置 `"SSH_LOCAL_BASE_DIR"` 为你的本地工作目录并重启 |
| `路径遍历攻击被阻止` / `允许的基础路径：/home` | 远程操作路径超出了 `SSH_BASE_DIR` | 在 MCP `env` 中把 `"SSH_BASE_DIR"` 改成目标业务目录（如 `"/opt"`），或在可信测试环境设为 `SSH_SECURITY_LEVEL=relaxed` |
| `删除命令已被全局禁用（category=rm_forbidden）` | 默认禁用 shell `rm/rmdir/unlink` | 改用 `ssh_file_transfer(direction="delete", ...)`；如确需 shell `rm`，设置 `SSH_FORBID_RM_COMMANDS=false` |
| `python` 未找到或启动失败 | MCP 客户端找不到 `python` 命令 | 把 `"command"` 改成 Python 的绝对路径（如 `C:\\Python312\\python.exe` 或 `/usr/bin/python3`），或先确认 `pip install ssh-licco` 装在同一个 Python 环境中 |
