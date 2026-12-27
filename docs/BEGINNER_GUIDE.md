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

### 安装自检（30 秒）

```bash
python -c "from ssh_mcp import __version__; print(__version__)"
python -c "import importlib.metadata as m; print('mcp', m.version('mcp'))"   # 必须 >= 2.2.0
python -m ssh_mcp   # 应停住等待 stdio 输入，不报错即启动正常（Ctrl+C 退出）
```

在 AI 客户端里连上后，工具列表应有 9 个工具：`ssh_connect`、`ssh_execute`、`ssh_disconnect`、`ssh_file_transfer`、`ssh_host`、`ssh_docker`、`ssh_generate_key`、`ssh_session`、`ssh_process`。

### 安装排障

| 报错 | 原因 | 解决 |
|---|---|---|
| `No matching distribution found for setuptools` / `Could not find a version that satisfies the requirement setuptools>=68` | 国内镜像源缺 `setuptools`（部分镜像返回「from versions: none」） | `pip config set global.extra-index-url https://pypi.org/simple` 后重试；或临时 `pip install -e . --index-url https://pypi.org/simple` |
| `AttributeError: 'Server' object has no attribute 'add_request_handler'` | 当前 Python 里的 `mcp` 是 1.x | `pip install -U "mcp>=2.2.0"`（同一个解释器） |
| `pip install` 成功但 `python -m ssh_mcp` 报找不到模块 | 安装与运行不是同一个 Python | 用 `python -m pip install ssh-licco`，并确保 MCP 配置里的 `command` 指向同一个解释器 |

> 提示：editable 安装（`pip install -e .`）时如果报构建隔离失败，先确认镜像里到底有没有这个包：
> `pip download setuptools --no-deps -d %TEMP%\probe`。确实缺包就用上面的 `extra-index-url` 兜底，比直接加 `--no-build-isolation` 更可靠。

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
4. **等效删除手段同样被拦截**（2.9.0 起）：`shred -u`、`truncate -s 0`、`python -c "os.remove(...)/shutil.rmtree(...)"` 等「换种写法删文件」的命令，与 `rm` 同样在所有安全级别被拒绝。注意这仍是策略护栏，不是沙箱——真正的边界是远端账号的操作系统权限，见第八节。

### 安全级别对照（选档前先看这张表）

| 能力 | strict | balanced（默认） | relaxed |
|---|---|---|---|
| 允许的命令 | 仅只读小集合（`ls`/`cat`/`grep` 等） | 广泛运维命令白名单 | 不设白名单（只挡黑名单） |
| 管道 `\|`、`;`、`$()` | 拦截 | 拦截 | 放行 |
| 后台 `&` | 拦截 | 拦截 | 放行（建议改用工具自带 `background=true`） |
| 输出重定向 `>` | 拦截 | **放行** | 放行 |
| `sed -i` 就地改文件 | 拦截 | **放行**（白名单内） | 放行 |
| 读取 `/etc/shadow` 等敏感关键字 | 拦截 | 拦截 | 放行（靠远端权限兜底） |
| 灾难命令（`rm -rf /`、`mkfs`、`dd` 覆盘、fork bomb…） | 拦截 | 拦截 | 拦截 |
| `rm` 家族与等效删除（`shred`/`truncate`/`os.remove`） | 拦截 | 拦截 | 拦截 |
| SFTP 敏感路径 / 路径遍历 | 拦截 | 拦截（且限于 `SSH_BASE_DIR`） | 拦截（黑名单） |

要点：`balanced` 虽然会拦截管道和命令注入字符，但**允许输出重定向与 `sed -i`**，也就是能覆盖该账号可写的文件；需要「连写文件都要受限」就用 `strict`。

更多安全策略细节见 [安全边界与加固配置](SECURITY.md)，三层沙盒部署见 [沙盒部署指南](sandbox.md)。

---

## 七、常见问题排查

| 现象 / 报错关键词 | 原因 | 解决方法 |
|---|---|---|
| `Connection failed ... known_hosts` / `host key` | 首次连接新服务器，`known_hosts` 中无记录 | 运行 `ssh-keyscan -p 22 <host> >> ~/.ssh/known_hosts`，或在首次调用 `ssh_connect` 时传 `accept_new_host_key=true` |
| `Local path is outside SSH_LOCAL_BASE_DIR` | 本地上传/下载路径不在允许的本地根目录内 | 在 MCP `env` 中设置 `"SSH_LOCAL_BASE_DIR"` 为你的本地工作目录并重启 |
| `路径遍历攻击被阻止` / `允许的基础路径：/home` | 远程操作路径超出了 `SSH_BASE_DIR` | 在 MCP `env` 中把 `"SSH_BASE_DIR"` 改成目标业务目录（如 `"/opt"`），或在可信测试环境设为 `SSH_SECURITY_LEVEL=relaxed` |
| `删除命令已被全局禁用（category=rm_forbidden）` | 默认禁用 shell `rm/rmdir/unlink` | 改用 `ssh_file_transfer(direction="delete", ...)`；如确需 shell `rm`，设置 `SSH_FORBID_RM_COMMANDS=false` |
| `python` 未找到或启动失败 | MCP 客户端找不到 `python` 命令 | 把 `"command"` 改成 Python 的绝对路径（如 `C:\\Python312\\python.exe` 或 `/usr/bin/python3`），或先确认 `pip install ssh-licco` 装在同一个 Python 环境中 |
| `AttributeError: 'Server' object has no attribute 'add_request_handler'` | `mcp` 版本过低（1.x） | `pip install -U "mcp>=2.2.0"`；用 `python -c "import importlib.metadata as m;print(m.version('mcp'))"` 确认 |
| `pip` 构建隔离失败 / `setuptools` 找不到 | 镜像源缺包 | `pip config set global.extra-index-url https://pypi.org/simple` 后重试 |
| 沙盒账号下 `docker ps`、`sudo`、写 `/etc` 失败 | 预期行为（最小权限账号） | 日常巡检用沙盒条目，部署类操作改用管理员条目；不要把账号加进 `docker` 组（等同 root） |
| 新增 `hosts.json` 主机后 AI 仍说找不到 | MCP 主机列表在会话创建时读取 | 新开对话或重启 MCP 进程后再试 |
| `pytest` 报 `PermissionError: [WinError 5] ... pytest-of-licco` | Windows 临时目录权限损坏 | 删除该目录，或改用 `pytest --basetemp 新目录` |

---

## 八、多主机与最小权限账号（推荐做法）

### 1. 用 `hosts.json` 管理多台服务器

在 MCP 工作目录下维护 `config/hosts.json`（已在 `.gitignore` 中，不会泄露到仓库）：

```json
{
  "ssh_hosts": [
    {
      "name": "prod-01",
      "host": "192.168.1.10",
      "port": 22,
      "username": "deploy",
      "password": "你的密码",
      "sudo_password": "",
      "timeout": 30
    }
  ]
}
```

之后对话里直接说「连接 prod-01」，或调用 `ssh_connect(name="prod-01")` 即可，不必每次重复 IP 和密码。

### 2. 推荐：给 AI 单独开一个最小权限账号

管理员账号交给 AI 意味着 AI 能做你账号能做的一切。更稳的做法是建一个专用受限账号，日常巡检都用它：

1. 在目标机上以 root 执行一次部署脚本（含账号创建、sshd `Match` 限制、可选目录 ACL），参考 [沙盒部署指南](sandbox.md) 的 L1 部分；
2. 部署后用 root 校验生效配置：`sudo sshd -T -C user=<账号>,host=localhost,addr=127.0.0.1 | grep -E 'allowtcpforwarding|permittunnel|maxsessions'`；
3. 在 `hosts.json` 里**并存**两条：管理员条目用于部署，沙盒条目用于日常：

```json
{ "name": "prod-01",        "host": "192.168.1.10", "username": "deploy" },
{ "name": "prod-01-sandbox","host": "192.168.1.10", "username": "ssh-licco" }
```

### 3. 部署后的验收清单

用沙盒条目连接，逐条确认下表（每条给出预期结果）：

| 检查 | 命令 | 预期 |
|---|---|---|
| 身份 | `id` | 普通用户，`groups=` 只有自身组 |
| 家目录可写 | `echo ok > ~/t.txt && cat ~/t.txt` | 成功 |
| 系统目录只读 | `echo x > /etc/t.txt` | `Permission denied` |
| 提权被拒 | `sudo -n true` | 要求密码 / 被拒 |
| Docker 被拒 | `docker ps` | `permission denied ... docker.sock` |
| 建用户被拒 | `useradd probe` | `Permission denied` |
| 转发被禁 | 见上方 `sshd -T` | `allowtcpforwarding no` |

> 说明：`sshd -T` 必须以 root 执行，普通用户会报 `no hostkeys available`，这不是配置错误。
> 部署顺序建议：先用管理员账号做一次「网关层安全验收」（灾难命令、`rm`、SFTP 敏感路径），再用沙盒账号重跑一遍，两层都通过才算收口。
