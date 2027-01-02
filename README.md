# 🚀 SSH LICCO

<!-- mcp-name: io.github.Echoqili/ssh-licco -->

[![PyPI version](https://img.shields.io/pypi/v/ssh-licco.svg?cacheSeconds=1800)](https://pypi.org/project/ssh-licco/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![MCP Registry](https://img.shields.io/badge/MCP-Registry-green.svg)](https://registry.modelcontextprotocol.io/)

> **让 AI 帮你操作服务器！** 通过自然语言对话，AI 可以帮你执行命令、管理文件、查看日志、部署应用等。

---

## 📚 文档导航

### 快速开始
- **[🐣 新手指南](docs/BEGINNER_GUIDE.md)** - 零基础上手（推荐从这开始）
- **[⬇️ 安装指南](#-快速安装)** - 2 种安装方式
- **[🚀 快速开始](#-快速开始)** - 5 分钟上手
- **[📋 配置模板](#-完整配置示例)** - 开箱即用的配置

### 核心功能
- **[🔐 安全配置](#-安全配置)** - 多级安全策略（含三档实际行为对照）
- **[🔒 最小权限账号](#-最小权限账号推荐)** - 给 AI 单独开受限账号（推荐）
- **[🛠️ 可用工具](#-可用工具)** - 完整功能列表
- **[💡 使用示例](#-使用示例)** - 实际应用场景

### 高级主题
- **[📖 完整环境变量速查](#-完整环境变量速查)** - 所有配置选项与默认值
- **[🧱 三层沙盒部署](docs/sandbox.md)** - L1 账号 / L2 命令 / L3 进程
- **[🛡️ 安全边界与加固](docs/SECURITY.md)** - 策略细节与迁移说明
- **[🔧 故障排除](docs/API_REFERENCE.md)** - 常见问题解决
- **[📊 API 参考](docs/API_REFERENCE.md)** - 详细 API 文档

### 开发资源
- **[🎓 Skills 文档](docs/skills/)** - 开发、运维、安装指南
- **[📦 发布指南](#-发布指南一体化命令)** - 一体化版本发布命令
- **[🐛 GitHub Issues](https://github.com/Echoqili/ssh-licco/issues)** - 问题反馈

---

## ✨ 特性亮点

- 🎯 **自然语言控制** - 用对话方式操作服务器
- 🔐 **多种认证方式** - 密码、密钥、Agent 转发
- 🔗 **长连接支持** - 自动保活（30 秒心跳），避免账户锁定
- ⏱️ **可配置超时** - Banner 超时 (60s)、会话超时 (2 小时)，支持自动重连
- 📦 **异步高性能** - 基于 Paramiko 的异步架构（线程池 + asyncio）
- 🛡️ **完善的异常处理** - 统一的错误处理机制（7 层异常层次）
- 📊 **会话管理** - 支持多个并发 SSH 会话（最大 10 个，每主机 3 个）
- 📁 **SFTP 文件传输** - 上传、下载、目录管理
- 🖊️ **远程文件编辑** - 直接写入/追加文件内容，无需下载再上传
- 🔑 **密钥管理** - 生成和管理 SSH 密钥对（RSA/Ed25519）
- 📝 **审计日志** - 完整的操作审计记录（JSON 结构化日志）
- 🚀 **连接池** - 高性能连接复用（PooledConnection + ConnectionPool）
- 📊 **批量执行** - 多主机并行命令执行（BatchExecutor + AsyncBatchExecutor）
- 🐳 **Docker 支持** - Docker 构建和状态监控
- 📋 **后台任务** - 可靠的后台进程启动（nohup + bash -c 包装，单次 SSH 调用无竞态）
- 🖥️ **screen/tmux 会话** - 持久化远程会话，SSH 断开后进程依然存活
- 🪟 **Windows 服务器支持** - 支持 Windows Server（OpenSSH for Windows）与 Linux/macOS 目标主机
- 🔍 **进程管理** - 启动/停止/查询远程进程、SSH 端口转发（tunnel）
- 🔍 **看门狗** - 任务监控、心跳检测、全局异常处理
- 🛡️ **文件传输路径安全校验** - `ssh_file_transfer` delete 自动识别 Windows / Unix 路径风格并拦截敏感路径与路径遍历
- 🗂️ **SFTP 批量/递归删除** - `delete` 支持 `remote_paths` 批量路径与 `recursive` 目录递归删除，单次 MCP 请求完成，不占用额外频率配额

---

## 🖥️ 目标主机支持

SSH-LICCO 基于标准 SSH/SFTP 协议，可连接以下目标主机：

| 操作系统 | 要求 | 备注 |
|---|---|---|
| **Linux** | OpenSSH 7.0+ | 推荐，完整支持所有功能 |
| **Windows Server** | OpenSSH for Windows / PowerShell Remoting over SSH | v2.1.3+ 支持 Windows 路径风格与安全校验 |
| **macOS** | 系统内置 OpenSSH | 完整支持 |

> **提示**：连接 Windows 服务器时，请使用 Windows 风格路径（如 `C:\temp\file.txt`），系统会自动识别并进行路径安全校验。

---

## 📦 快速安装

### 方式一：pip 安装（推荐）

```bash
pip install ssh-licco
```

### 方式二：从源码安装

```bash
git clone https://github.com/Echoqili/ssh-licco.git
cd ssh-licco
pip install -e .
```

**Python 版本要求：** Python 3.10+，依赖 `mcp>=2.2.0`

> 安装排障：若报 `No matching distribution found for setuptools`（部分国内镜像缺包），先加官方源兜底再重试：
> `pip config set global.extra-index-url https://pypi.org/simple`。
> 若启动报 `AttributeError: 'Server' object has no attribute 'add_request_handler'`，说明当前解释器的 `mcp` 是 1.x，执行 `pip install -U "mcp>=2.2.0"`。

---

## 🚀 快速开始

### 1️⃣ 配置 MCP 服务器

#### 在 Trae / Cursor / Claude Desktop 中使用

打开设置 → MCP → 添加新服务器：

```json
{
  "mcpServers": {
    "ssh": {
      "command": "python",
      "args": ["-m", "ssh_mcp"]
    }
  }
}
```

### 2️⃣ 配置 SSH 连接（可选但推荐）

#### 方式 A：环境变量配置（推荐）

```json
{
  "mcpServers": {
    "ssh": {
      "command": "python",
      "args": ["-m", "ssh_mcp"],
      "env": {
        "SSH_HOST": "192.168.1.100",
        "SSH_USER": "root",
        "SSH_PASSWORD": "your_password",
        "SSH_PORT": "22",
        "SSH_TIMEOUT": "60",
        "SSH_KEEPALIVE_INTERVAL": "30",
        "SSH_SESSION_TIMEOUT": "7200",
        "SSH_CLIENT_TYPE": "paramiko"
      }
    }
  }
}
```

全部环境变量的默认值与说明见下方 **[完整环境变量速查](#-完整环境变量速查)**（本仓库唯一配置源）。

---

## 🔐 安全配置

新增加固默认值与迁移说明见 **[安全边界与加固配置](docs/SECURITY.md)**：
连接默认验证主机密钥，确认参数不再绕过命令策略，文件传输执行目录隔离。
下表是项目的模式说明，不是第三方平台的安全评分。

> **重要**：从 v0.2.1 开始，ssh-licco 提供多级安全策略，可根据使用场景灵活配置。

### 多级安全策略

| 级别 | 名称 | 适用场景 | 防护强度 |
|------|------|----------|----------|
| **STRICT** | 严格模式 | 生产环境、公共服务器 | 最高 ⭐⭐⭐ |
| **BALANCED** | 平衡模式 | 开发环境、个人服务器（默认） | 高 ⭐⭐ |
| **RELAXED** | 宽松模式 | 测试环境、完全信任的服务器 | 中等 ⭐ |

**各档实际行为对照（实测口径，v2.9.2）**

| 能力 | strict | balanced（默认） | relaxed |
|------|--------|------------------|---------|
| 命令白名单 | 仅只读小集合 | 广泛运维命令白名单 | 不设白名单（黑名单模式） |
| 管道 `\|`、`;`、`$()` | 拦截 | 拦截 | 放行 |
| 后台 `&` | 拦截 | 拦截 | 放行（建议改用 `background=true`） |
| 输出重定向 `>` | 拦截 | **放行** | 放行 |
| `sed -i` 就地改文件 | 拦截 | **放行**（白名单内） | 放行 |
| 读取 `/etc/shadow` 等敏感关键字 | 拦截 | 拦截 | 放行（靠远端账号权限兜底） |
| 灾难命令（`rm -rf /`、`mkfs`、raw-disk `dd`、fork bomb…） | 拦截 | 拦截 | 拦截 |
| `rm` 家族与等效删除（`shred`/`truncate`/`os.remove`） | 拦截 | 拦截 | 拦截 |
| SFTP 敏感路径 / 路径遍历 | 拦截 | 拦截（且限于 `SSH_BASE_DIR`） | 拦截（黑名单） |

> 选档提示：`balanced` 仍允许输出重定向与 `sed -i`，即可以覆盖该账号可写的文件；如需「写文件也受限」请用 `strict`。策略是护栏而非沙箱，最终边界取决于远端账号权限，建议配合「最小权限账号」使用（见下文）。

### 快速配置

#### 方式 1：环境变量（推荐）

**Windows PowerShell**:
```powershell
$env:SSH_SECURITY_LEVEL = "balanced"
$env:SSH_EXTRA_ALLOWED_COMMANDS = "git,pip,npm"
```

**Linux/Mac**:
```bash
export SSH_SECURITY_LEVEL="balanced"
export SSH_EXTRA_ALLOWED_COMMANDS="git,pip,npm"
```

#### 方式 2：MCP 配置文件

```json
{
  "mcpServers": {
    "ssh": {
      "command": "python",
      "args": ["-m", "ssh_mcp"],
      "env": {
        "SSH_SECURITY_LEVEL": "balanced",
        "SSH_EXTRA_ALLOWED_COMMANDS": "git,pip,npm",
        "SSH_BASE_DIR": "/home"
      }
    }
  }
}
```

### 📖 详细文档

- **[配置示例](#-完整配置示例)** - 5 种典型使用场景
- **[docs/SECURITY.md](docs/SECURITY.md)** - 安全配置详解

### 🛡️ 硬拦截灾难性命令（v2.2.0 新增）

为防止任何误操作或越权调用直接打到远程 shell，ssh-licco 在所有安全级别下都**无条件**拦截以下灾难性命令模式，**无法通过 `confirm_dangerous=true`、`confirmation_layer=N`、调整 `SSH_SECURITY_LEVEL` 等任何方式绕过**：

- `rm -rf` 作用于绝对路径（含 `/`、`/*`、`/path`、`/path/*`，`-fr` 变体同效）
- `mkfs.*` 任意文件系统格式化
- `dd if=/dev/(zero|random|urandom) of=/dev/(sd|nvme)` 覆写裸盘
- bash fork-bomb（`:(){ :|:& };:` 及空白变体）
- `chmod -R 777 /` / `chmod -R 000 /` 根目录递归改权限
- `> /dev/(sd|nvme)` / `>> /dev/(sd|nvme)` 裸设备重定向

如确需执行上述操作，请直接通过 SSH 登录服务器（绕过 MCP 网关）进行。安全且可逆的替代方案：

```bash
# 旧做法（v2.2.0 之前）：rm -rf /path/to/junk  ← 现已被硬拦截
# 推荐做法：mv 到回收站，约定时间后清理
mv /path/to/junk /tmp/.trash_$(date +%s)/
```

命中硬拦截时会输出 `WARNING` 审计日志（含 category 与命令），便于 SOC 监控。

**等效删除同样被拦截（v2.9.0 新增）**：`shred -u`、`truncate -s 0`、`python -c "os.remove(...)"` / `shutil.rmtree(...)` 等「换个写法删文件」的命令，与 `rm` 一样在所有安全级别被拒绝；绝对路径 `shred` 还会触发 CRITICAL 级多层确认。删除请统一走 `ssh_file_transfer(direction="delete")`。

### 🔒 最小权限账号（推荐）

网关层拦不住「用另一条路删文件」，真正的兜底是远端账号权限。推荐给 AI 单独开一个受限账号（无 `sudo`、无 `docker` 组，`sshd` 禁用转发/隧道），在 `config/hosts.json` 里与管理员条目**并存**：

```json
{ "name": "prod-01",         "host": "10.0.0.5", "username": "admin" },
{ "name": "prod-01-sandbox", "host": "10.0.0.5", "username": "ssh-licco" }
```

日常巡检用 `-sandbox` 条目，部署类操作才用管理员条目。部署步骤与 7 项验收清单见 [沙盒部署指南](docs/sandbox.md) 与 [新手指南 · 第八节](docs/BEGINNER_GUIDE.md)。

### 审核配置

高危操作默认需要操作者批准。客户端支持 MCP elicitation 时弹出确认；否则打开本地一次性审批页（URL 只出现在服务端 stderr）。超时或拒绝均不执行。审批页倒计时与 `SSH_APPROVAL_TIMEOUT` 一致，到 0 后显示「已过期，自动拒绝」并禁用批准/拒绝按钮。

| 变量 | 默认 | 说明 |
|------|------|------|
| `SSH_APPROVAL_MODE` | `high-risk` | `off` 关闭审批；`high-risk` 仅 R2 高危操作需批准；`all-writes` 写操作（R1+R2）均需批准 |
| `SSH_APPROVAL_TIMEOUT` | `120` | 等待批准的秒数，超时自动拒绝。最小 5 秒；非法值回退为 120 |
| `SSH_APPROVAL_OPEN_BROWSER` | `true` | 降级到本地审批页时是否自动打开浏览器。设为 `false` / `0` / `no` / `off` 则只把 URL 打到 stderr |

**Linux/Mac 示例**：
```bash
export SSH_APPROVAL_MODE="high-risk"
export SSH_APPROVAL_TIMEOUT="60"
export SSH_APPROVAL_OPEN_BROWSER="true"
```

**MCP 配置 `env` 示例**：
```json
{
  "SSH_APPROVAL_MODE": "high-risk",
  "SSH_APPROVAL_TIMEOUT": "60",
  "SSH_APPROVAL_OPEN_BROWSER": "true"
}
```

---

## 🛠️ 可用工具（v2.9.0 维持 9 个；v2.1.0 曾增加的 3 个审批工具因流程闭环风险已下线）

| 工具 | 描述 | 核心能力 |
|------|------|---------|
| `ssh_connect` | 连接管理 | 自动读取环境变量/配置，支持密码+密钥认证，可保存配置，登录后自动执行命令 |
| `ssh_execute` | 命令执行 | 自动连接、智能后台检测、长任务等待、超时控制，支持 nohup/screen/tmux 三种后台模式；v2.2.0 起对灾难性命令（rm -rf 绝对路径、mkfs、raw-disk dd、fork-bomb 等）做**无条件硬拦截** |
| `ssh_disconnect` | 会话管理 | 断开指定会话 OR 列出所有活跃会话 |
| `ssh_file_transfer` | 文件传输 | 上传/下载/列表/写入/追加/删除/创建目录/查看元信息（8 种操作）；delete 支持 `remote_paths` 批量与 `recursive` 递归删除（单次请求完成）；v2.1.3+ 具备 Windows/Unix 敏感路径拦截与路径遍历防护 |
| `ssh_host` | 主机管理 | `action=list/add/remove` 增删查主机配置 |
| `ssh_docker` | Docker 管理 | `action=ps/images/build/logs` 全生命周期管理 |
| `ssh_generate_key` | 密钥生成 | RSA / Ed25519 密钥对 |
| `ssh_session` | screen/tmux 会话 | 持久化远程会话管理（create/send/capture/list/kill），SSH 断开后进程依然存活 |
| `ssh_process` | 进程管理 | 启动/停止/查询远程进程，SSH 端口转发（tunnel_open/tunnel_close/tunnel_list） |

> **关于 v2.1.0 引入的 3 个审批工具**（`ssh_request_approval` / `ssh_approve_command` / `ssh_list_approvals`）：已从 MCP `list_tools()` 移除，**代码已在 v2.2.0 删除**（`ssh_mcp/approval.py`、`ssh_mcp/handlers/approval.py`）。审批流程依赖 AI 自报命令、运维侧背书，存在闭环风险；v2.2.0 的硬拦截更直接——灾难性命令在 MCP 网关层就被拒绝，运维侧不需要再走"先申请再审批"流程。

### 📖 详细文档

- **[docs/API_REFERENCE.md](docs/API_REFERENCE.md)** - 完整 API 参考
- **[docs/skills/ssh-mcp-ops/SKILL.md](docs/skills/ssh-mcp-ops/SKILL.md)** - 运维操作指南

---

## 💡 使用示例

### 示例 1：执行命令

```
用户：帮我查看服务器上的 Docker 容器
AI：调用 ssh_connect → ssh_execute "docker ps"

[执行结果]
CONTAINER ID   IMAGE     COMMAND   STATUS   PORTS
abc123         nginx     "nginx"   Up 2 days 80:80
```

### 示例 2：文件上传

```
用户：把这个文件上传到 /var/www/html
AI：调用 ssh_connect → ssh_file_transfer

[上传成功]
本地：./index.html
远程：/var/www/html/index.html
大小：2.3 KB
```

### 示例 3：Docker 构建（长任务）

```
用户：帮我构建 Docker 镜像
AI：调用 ssh_execute(background=True) 后台执行 docker build...

[后台任务已启动]
Session ID: a1b2c3d4
命令：docker build -t myapp .
使用 ssh_execute(session_id="a1b2c3d4", command="cat /tmp/build.log") 查看进度
```

### 示例 4：数据库检查

```
用户：检查 PostgreSQL 是否正常运行
AI：调用 ssh_execute "pg_isready -h localhost -p 5432"

[检查结果]
localhost:5432 - accepting connections
✅ PostgreSQL 运行正常
```

### 示例 5：批量/递归删除远程文件

```
用户：把 /home/user/cache 和 /home/user/old.log 都删掉
AI：调用 ssh_file_transfer(direction="delete", remote_paths=[...], recursive=true)

[删除完成]
✅ Deleted 2 path(s), 14501 entries removed
  - /home/user/cache (14500 entries)
  - /home/user/old.log (1 entries)
```

批量与递归删除在单次 MCP 请求内完成，不会因逐文件调用触发频率限制；敏感路径仍会被拦截。

### 📖 更多示例

- **[docs/skills/ssh-mcp-ops/SKILL.md](docs/skills/ssh-mcp-ops/SKILL.md)** - 运维操作示例
- **[docs/skills/ssh-mcp-dev/SKILL.md](docs/skills/ssh-mcp-dev/SKILL.md)** - 开发场景示例

---

## 📋 完整配置示例

### 场景 1：Web 开发者

```json
{
  "mcpServers": {
    "ssh": {
      "command": "python",
      "args": ["-m", "ssh_mcp"],
      "env": {
        "SSH_SECURITY_LEVEL": "balanced",
        "SSH_EXTRA_ALLOWED_COMMANDS": "git,npm,docker,composer,pm2",
        "SSH_BASE_DIR": "/var/www",
        "SSH_HOST": "192.168.1.100",
        "SSH_USER": "deploy",
        "SSH_PASSWORD": "your-password"
      }
    }
  }
}
```

### 场景 2：Python 开发者

```json
{
  "mcpServers": {
    "ssh": {
      "command": "python",
      "args": ["-m", "ssh_mcp"],
      "env": {
        "SSH_SECURITY_LEVEL": "balanced",
        "SSH_EXTRA_ALLOWED_COMMANDS": "pip,poetry,python3,pytest,black",
        "SSH_HOST": "192.168.1.100",
        "SSH_USER": "developer",
        "SSH_PASSWORD": "your-password"
      }
    }
  }
}
```

### 场景 3：数据库管理员

```json
{
  "mcpServers": {
    "ssh": {
      "command": "python",
      "args": ["-m", "ssh_mcp"],
      "env": {
        "SSH_SECURITY_LEVEL": "balanced",
        "SSH_EXTRA_ALLOWED_COMMANDS": "psql,mysql,mongosh,pg_isready",
        "SSH_HOST": "192.168.1.100",
        "SSH_USER": "dbadmin",
        "SSH_PASSWORD": "your-password"
      }
    }
  }
}
```

### 场景 4：系统管理员

```json
{
  "mcpServers": {
    "ssh": {
      "command": "python",
      "args": ["-m", "ssh_mcp"],
      "env": {
        "SSH_SECURITY_LEVEL": "relaxed",
        "SSH_EXTRA_ALLOWED_COMMANDS": "sudo,apt,yum,systemctl,journalctl,docker,kubectl",
        "SSH_HOST": "192.168.1.100",
        "SSH_USER": "root",
        "SSH_PASSWORD": "your-password"
      }
    }
  }
}
```

### 场景 5：生产环境（最高安全）

```json
{
  "mcpServers": {
    "ssh": {
      "command": "python",
      "args": ["-m", "ssh_mcp"],
      "env": {
        "SSH_SECURITY_LEVEL": "strict",
        "SSH_HOST": "192.168.1.100",
        "SSH_USER": "app-user",
        "SSH_PASSWORD": "your-password",
        "SSH_BASE_DIR": "/home/app-user"
      }
    }
  }
}
```

### 📖 更多配置

- 全部环境变量、默认值与优先级见上方 **[完整环境变量速查](#-完整环境变量速查)**
- 安全边界与删除策略见 **[docs/SECURITY.md](docs/SECURITY.md)**

### 🌐 完整环境变量速查

> 下表是仓库内唯一的环境变量说明。**注意**：
> - `SSH_RATE_LIMIT` 是 **bool** 总开关（true/false），`SSH_RATE_LIMIT_MAX` 才是次数上限，两者分开配置
> - 主机密钥检查（strict_host_key_checking）**不通过 env 配置**，请用 `ssh_connect(known_hosts_path=...)` 工具参数或 `hosts.json`
> - `SSH_FORBID_RM_COMMANDS=true`（默认）会让命令删除直接硬拦截，删除备份确认与路径校验仅在关闭该开关后生效；SFTP `delete` 不受该开关影响

#### 连接与会话

| 变量 | 默认 | 说明 |
|------|------|------|
| `SSH_HOST` / `SSH_PORT` / `SSH_USER` / `SSH_PASSWORD` | `127.0.0.1` / `22` / `root` / (空) | 单 host 模式默认连接参数；只有设置了 `SSH_HOST` 时整套才生效 |
| `SSH_TIMEOUT` | `60` | 连接超时（秒） |
| `SSH_KEEPALIVE_INTERVAL` | `30` | keepalive 间隔（秒） |
| `SSH_SESSION_TIMEOUT` | `7200` | 会话空转超时（秒） |
| `SSH_CLIENT_TYPE` | `paramiko` | SSH 客户端实现：`paramiko` / `asyncssh` |
| `SSH_SUDO_PASSWORD` | (空) | sudo 密码，配合 `use_sudo=true` 走 `sudo -S` |
| `SSH_MAX_SESSIONS` | `20` | 全局并发会话上限（应用层限制，独立于 sshd `MaxSessions`） |
| `SSH_MAX_SESSIONS_PER_HOST` | `5` | 单主机并发会话上限；**与上一项互不联动**，只改总上限不会放松单主机 |

#### 限流

| 变量 | 默认 | 说明 |
|------|------|------|
| `SSH_RATE_LIMIT` | `true` | 限流总开关（bool） |
| `SSH_RATE_LIMIT_MAX` | `30` | 窗口内请求次数上限 |
| `SSH_RATE_LIMIT_WINDOW` | `60` | 限流窗口（秒） |

#### 三层防护：命令策略 / 人工审批 / 沙盒

| 变量 | 默认 | 说明 |
|------|------|------|
| `SSH_SECURITY_LEVEL` | `balanced` | 命令策略档位：`strict` / `balanced` / `relaxed` |
| `SSH_EXTRA_ALLOWED_COMMANDS` | (空) | 白名单追加命令（逗号分隔）；**只对「未知命令」生效**，挡不住默认禁止项与 rm 家族 |
| `SSH_ALLOW_PRIVILEGED_COMMANDS` | `false` | 操作者放开默认禁止能力：内联代码、特权容器、监听端口、电源命令、凭据路径 |
| `SSH_FORBID_RM_COMMANDS` | `true` | 全局禁止 `rm`/`rmdir`/`unlink`/`find -delete`/等效删除，与安全级别、审批、确认参数均无关 |
| `SSH_APPROVAL_MODE` | `high-risk` | 人工审批：`off` / `high-risk`（高危需批准）/ `all-writes` |
| `SSH_APPROVAL_TIMEOUT` | `120` | 等待人工批准秒数，超时拒绝；最小 5，非法值回落 120 |
| `SSH_APPROVAL_OPEN_BROWSER` | `true` | 本地审批页是否自动打开浏览器；`false`/`0`/`no`/`off` 关闭 |
| `SSH_SANDBOX_MODE` | `off` | 远程命令沙盒：`off` / `readonly` / `limited`（见 docs/sandbox.md） |
| `SSH_SANDBOX_ENGINE` | `auto` | 沙盒引擎：`auto` / `bwrap` / `systemd-run`（`auto` 按远端可用性选择，两者都缺则拒绝裸跑） |

#### 路径与文件

| 变量 | 默认 | 说明 |
|------|------|------|
| `SSH_BASE_DIR` | `/home` | **远程** SFTP 路径校验基目录（注意：名字里没有 remote，别与下一项混淆） |
| `SSH_LOCAL_BASE_DIR` | 当前工作目录 | **本地**文件上传源与下载目标的允许目录 |
| `SSH_ALLOW_SAVE_CONFIG` | `false` | 操作者允许 `save_config` 明文保存密码到 `hosts.json` |

#### 审计与主机密钥

| 变量 | 默认 | 说明 |
|------|------|------|
| `SSH_AUDIT_LOG_PATH` | `~/.ssh-licco/audit.log` | 审计日志路径（脱敏、0600、轮转）；设 `off` 关闭 |
| `SSH_ALLOW_ACCEPT_NEW_HOST_KEY` | `false` | 操作者允许调用方弱化主机密钥校验 |

#### 无开关的硬拦截

| 变量 | 默认 | 说明 |
|------|------|------|
| *(无 env)* | — | `rm -rf` 绝对路径、`mkfs`、`dd` 覆盘、fork bomb 等零配置零绕过 |

#### 🔀 配置来源与优先级

连接参数有三条来源，**按顺序命中即止**，后者不会覆盖前者：

| 优先级 | 来源 | 示例 | 说明 |
|--------|------|------|------|
| 1 | 工具调用参数 | `ssh_connect(host="10.0.0.5", username="ops")` | 显式参数优先级最高 |
| 2 | `hosts.json` 条目 | `ssh_connect(name="prod-01")` | 新增条目后需重载 MCP 会话才可见 |
| 3 | 环境变量 | `SSH_HOST` / `SSH_USER` / … | 兜底，仅在设置了 `SSH_HOST` 时整套生效 |

`sudo_password` 是唯一按「参数 → hosts.json → 环境变量」逐级回退的字段。
`SSH_FORCE_ENV_CONFIG` 目前只被读入内部配置、尚未参与合并逻辑（预留开关），不要依赖它覆盖 `hosts.json`。

#### 🧱 三层防护的拦截顺序

一条命令从下发到执行，依次经过：

1. **硬拦截**（无开关）：灾难命令、rm 家族与等效删除、凭据路径 —— 直接拒绝，没有确认参数可以绕过（删除类需 `SSH_FORBID_RM_COMMANDS=false`）。
2. **命令策略层**：`SSH_SECURITY_LEVEL` 判定白名单/黑名单；`SSH_EXTRA_ALLOWED_COMMANDS` 只补充「未知命令」，`SSH_ALLOW_PRIVILEGED_COMMANDS` 才放开内置默认禁止项。
3. **人工审批层**：`SSH_APPROVAL_MODE` 对 R2 高危操作要求操作者批准，超时即拒绝。
4. **沙盒层**：`SSH_SANDBOX_MODE` 用 bubblewrap / systemd-run 包裹远程命令。
5. **远端账号权限**：最终边界，由登录账号自身的系统权限决定。

两个最常见的误配：

- **把命令加进 `SSH_EXTRA_ALLOWED_COMMANDS` 却仍被拦**：命中的是硬拦截或默认禁止项，白名单对这两层无效 —— rm 家族只能关 `SSH_FORBID_RM_COMMANDS`，内联代码/特权容器等只能开 `SSH_ALLOW_PRIVILEGED_COMMANDS`。
- **想靠降档解决问题**：`relaxed` 只放松命令策略层，硬拦截、审批、沙盒照样生效。

---

## ⚠️ 依赖版本兼容性

### 已知依赖冲突

以下依赖版本冲突已在测试环境中验证，**不影响 ssh-licco 的正常使用**：

#### 1. starlette 版本冲突

```
fastapi 需要 starlette<0.51.0
但安装了 starlette 0.52.1
```

**影响范围：**
- ✅ **ssh-licco**: 无影响，正常工作
- ⚠️ **fastapi**: 可能存在兼容性问题（如果同时使用 fastapi）

**解决方案：**
- 如果只使用 ssh-licco，可以忽略此警告
- 如果同时使用 fastapi，建议：
  ```bash
  pip install starlette==0.50.0
  ```

#### 2. cryptography 版本冲突

```
pyopenssl 需要 cryptography<45
但安装了 cryptography 46.0.5
```

**影响范围：**
- ✅ **ssh-licco**: 无影响，正常工作
- ⚠️ **pyopenssl**: 可能存在兼容性问题（如果同时使用 pyopenssl）

**解决方案：**
- 如果只使用 ssh-licco，可以忽略此警告
- 如果同时使用 pyopenssl，建议：
  ```bash
  pip install cryptography==44.0.0
  ```

### 测试环境

**测试通过的配置：**
- ✅ starlette 0.52.1 + ssh-licco 0.4.1
- ✅ cryptography 46.0.5 + ssh-licco 0.4.1
- ✅ mcp 1.26.0 + ssh-licco 0.4.1

**测试场景：**
- ✅ SSH 连接和执行命令
- ✅ 文件上传和下载
- ✅ 后台任务执行
- ✅ Docker 构建和监控
- ✅ 多语言后台命令自动检测

### 为什么允许这些冲突？

ssh-licco 的核心依赖是：
- `mcp` - MCP 协议实现
- `asyncssh` - SSH 客户端
- `paramiko` - SSH 客户端（稳定模式）
- `pydantic` - 数据验证

而 `starlette` 和 `cryptography` 是通过 `mcp` 间接引入的。ssh-licco 本身不直接使用这些库的 API，因此版本冲突不会影响 ssh-licco 的功能。

---

## 🔧 故障排查

### 常见问题

#### 1. 连接失败

**错误**: `Connection refused`

**解决**:
- 检查 SSH 服务是否运行：`systemctl status sshd`
- 检查防火墙设置：`ufw status`
- 确认端口正确：默认 22

#### 2. 认证失败

**错误**: `Authentication failed`

**解决**:
- 检查用户名和密码
- 尝试使用密钥认证
- 查看 SSH 日志：`/var/log/auth.log`

#### 3. 命令被阻止

**错误**: `命令 'xxx' 不在允许列表中`

**解决**:
```json
{
  "SSH_SECURITY_LEVEL": "balanced",
  "SSH_EXTRA_ALLOWED_COMMANDS": "被阻止的命令"
}
```

### 📖 详细文档

- **[docs/API_REFERENCE.md](docs/API_REFERENCE.md)** - API 参考和错误处理
- **[docs/skills/ssh-mcp-troubleshoot/SKILL.md](docs/skills/ssh-mcp-troubleshoot/SKILL.md)** - 故障排除指南
- **[docs/SECURITY.md](docs/SECURITY.md)** - 安全边界、硬拦截与删除策略

---

## 🎓 学习资源

### Skills 文档

- **[📦 发布指南](docs/skills/RELEASE_SKILL.md)** - 完整的版本发布流程
- **[🔧 开发指南](docs/skills/ssh-mcp-dev/SKILL.md)** - 开发环境和流程
- **[🛠️ 运维指南](docs/skills/ssh-mcp-ops/SKILL.md)** - 运维操作最佳实践
- **[⚙️ 安装指南](docs/skills/ssh-mcp-setup/SKILL.md)** - 安装和配置步骤
- **[🔍 故障排除](docs/skills/ssh-mcp-troubleshoot/SKILL.md)** - 常见问题解决

### 配置文档

- **[完整环境变量速查](#-完整环境变量速查)** - 唯一配置源与默认值
- **[docs/SECURITY.md](docs/SECURITY.md)** - 安全配置详解

### API 文档

- **[docs/API_REFERENCE.md](docs/API_REFERENCE.md)** - API 参考文档

---

## 🔗 相关链接

### 项目资源

- **GitHub**: https://github.com/Echoqili/ssh-licco
- **PyPI**: https://pypi.org/project/ssh-licco/
- **MCP Registry**: https://registry.modelcontextprotocol.io/servers/io.github.Echoqili/ssh-licco
- **Issues**: https://github.com/Echoqili/ssh-licco/issues

### 文档索引

| 文档 | 描述 | 位置 |
|------|------|------|
| 🐣 新手指南 | 从零上手：安装、配置、排障、沙盒账号 | [docs/BEGINNER_GUIDE.md](docs/BEGINNER_GUIDE.md) |
| 📖 配置速查 | 完整环境变量与默认值 | [完整环境变量速查](#-完整环境变量速查) |
| 🔐 安全指南 | 安全配置详解 | [docs/SECURITY.md](docs/SECURITY.md) |
| 🧱 三层沙盒部署 | L1 账号 / L2 命令 / L3 进程 | [docs/sandbox.md](docs/sandbox.md) |
| 🛡️ 生产加固 | 四项必做加固与迁移说明 | [docs/SECURITY_HARDENING.md](docs/SECURITY_HARDENING.md) |
| 📊 API 参考 | 完整 API 文档 | [docs/API_REFERENCE.md](docs/API_REFERENCE.md) |
| 🎓 Skills | 开发、运维、安装、排障指南 | [docs/skills/](docs/skills/) |
| 📦 发布流程 | 版本发布与失败恢复 | [docs/RELEASING.md](docs/RELEASING.md) |
| 🤝 贡献指南 | 开发环境与测试要求 | [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) |
| 📐 OpenSpec 工作流 | 规格驱动开发约定 | [docs/OPENSPEC_GUIDE.md](docs/OPENSPEC_GUIDE.md) |

---

## 🧪 测试

### 测试状态

| 指标 | 状态 |
|------|------|
| **测试用例** | 514 passed（v2.9.2；其中 1 条符号链接用例需 Windows 开发者模式/管理员权限） |
| **覆盖率** | 16 个源模块全覆盖 |
| **测试框架** | pytest + pytest-asyncio |

### 测试模块覆盖

| 源模块 | 测试文件 | 用例数 |
|--------|----------|--------|
| `exceptions.py` | `test_exceptions.py` | 7 |
| `connection_config.py` | `test_connection_config.py` | 8 |
| `security.py` | `test_security.py` | 24 |
| `logging_config.py` | `test_logging_config.py` | 8 |
| `audit_logger.py` | `test_audit_logger.py` | 12 |
| `executor.py` | `test_executor.py` | 8 |
| `watchdog.py` | `test_watchdog.py` | 18 |
| `key_manager.py` | `test_key_manager.py` | 6 |
| `config_manager.py` | `test_config_manager.py` | 10 |
| `clients/interface.py` | `test_factory.py` | 10 |
| `clients/paramiko_client.py` | `test_paramiko_client.py` | 18 |
| `clients/factory.py` | `test_factory.py` | 10 |
| `session_manager.py` | `test_session_manager.py` | 18 |
| `connection_pool.py` | `test_connection_pool.py` | 10 |
| `batch_executor.py` | `test_batch_executor.py` | 10 |
| `server.py` | `test_server.py` | 30+ |
| `service.py` | `test_service.py` | 14 |

### 运行测试

```bash
# 运行全部测试
pytest tests/ -v

# 运行特定模块测试
pytest tests/test_security.py -v

# 查看覆盖率
pytest --cov=ssh_mcp --cov-report=term-missing
```

---

## 📦 发布流程

先在独立分支同步版本并运行测试：

```powershell
python sync_version.py x.y.z --no-commit --no-tag
python sync_version.py --check
python -m pytest tests -q
node --test tests/install.test.cjs
```

代码合并后推送 `vX.Y.Z` 标签，现有发布流程依次执行版本校验、测试、打包、
PyPI 上传、公开安装源码核验，再创建或补齐 GitHub Release。
不需要向 npm 注册表发布；Node 安装包通过 GitHub Release 下载。

支持手动只验证，以及针对原标签恢复中断的发布。网络查询失败时停止上传；
已有 PyPI 文件和 Release 安装包不会重复覆盖。
详细操作及凭据配置见 **[发布与失败恢复](docs/RELEASING.md)**。

---

## 📊 版本历史

## Companion Project / 生态协同

- **[ssh-echo](https://github.com/Echoqili/ssh-echo)** — SSH-Echo Desktop Client：基于 Tauri 2 + React 19 + Rust 构建的轻量级桌面 SSH 客户端，集成终端、SFTP、数据库、Docker、MCP 与 AI 能力。命令行/AI 客户端 MCP 后端选本仓库 `ssh-licco`，图形化桌面工作台选 `ssh-echo`。
