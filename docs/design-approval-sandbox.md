# 设计：人工审批（HITL）与沙盒

状态：人工审批（P1+P2）与沙盒（P3+P4）已实现。目标分支：`safe`。
基线：推荐档加固后自评 84/100（见 docs/SECURITY.md「推荐档加固」）。
预期：人工审批 +4~5 分，沙盒三层 +3 分左右，合计约 92 分。

## 0. 威胁模型与原则

- 调用方是 AI，可能被提示注入、误判，或被恶意指令驱动。任何由调用方
  自己传入的「已确认」参数（如现有 `confirm_dangerous`）都不构成授权。
- 操作者是启动 MCP 服务的人。授权只能来自：操作者启动配置（env）、
  操作者对单次操作的实时批准、远程服务器的 OS 权限。
- 原则：默认拒绝升级路径；批准绑定具体操作（哈希、一次性、过期）；
  审批不可用时拒绝而不是放行；所有批准/拒绝进审计日志。

## 1. 人工审批

### 1.1 风险分级

在工具分发层（`server._handle_call_tool`）对每次调用分类，handler
内部不再各自判断。分级 R0–R3：

| 级别 | 含义 | 例子 | 默认处置 |
|---|---|---|---|
| R0 | 只读 | `ssh_execute` 的 ls/cat/ps/df、`ssh_docker ps/logs`、列会话、列主机 | 自动放行 |
| R1 | 普通写 | SFTP 上传到工作目录、写普通文件、docker restart、systemctl restart 应用服务 | `all-writes` 模式才审批 |
| R2 | 高危 | sudo 执行、删除文件、docker run、改 /etc 下配置、开隧道、kill 进程、后台长任务、生成并保存私钥、连接新主机 | 审批 |
| R3 | 禁止 | 凭据路径、特权容器、内联代码、电源命令等现有硬拦截 | 直接拒绝，审批也不能放行 |

分类依据：工具名 + action + 命令解析结果（复用 `security.py` 的
allowlist/关键字/能力检查，新增 `classify_risk()` 返回级别与原因列表）。
无法确定级别时按 R2 处理（fail-safe）。

### 1.2 审批通道（按优先级）

1. **MCP elicitation**（首选）：服务端通过 `session.elicit_form()` 请
   客户端弹窗。mcp 2.4 SDK 已支持；各客户端支持度不一，运行时探测
   客户端 capability，不支持则降级。
2. **本地审批页**（降级）：服务在本机 `127.0.0.1:<随机端口>` 起一个
   一次性页面，URL 只写进审计日志和 stderr，不返回给调用方（防止 AI
   自己点）。页面显示操作详情，批准/拒绝按钮，token 一次性。
3. **无通道**：直接拒绝并说明原因。CI/无头场景应显式
   `SSH_APPROVAL_MODE=off`，而不是默默放行。

不采用：让 AI 转述「用户已同意」、聊天里输入批准码（AI 可见即可伪造）、
`confirm_dangerous` 参数（保留兼容但不再作为授权依据）。

### 1.3 批准的绑定与防疲劳

- 批准记录：`{id, tool, host, command_hash, risk, reasons, created_at,
  expires_at, decision}`。执行前校验哈希一致，批准一次性消费，
  默认 120 秒过期。
- 会话级放行：审批弹窗提供「本会话内同类操作放行」选项，范围限定为
  同一主机 + 同一风险类别（如 docker restart），会话结束失效，
  不跨主机、不跨类别、不覆盖 R2 中的 sudo/删除/隧道。
- 弹窗文案必须包含：目标主机、完整命令（截断显示时标注）、风险原因、
  以及「拒绝」为默认焦点。命令文本来自调用方，按纯文本渲染防注入。

### 1.4 配置

| env | 默认 | 说明 |
|---|---|---|
| `SSH_APPROVAL_MODE` | `high-risk` | `off` / `high-risk`（R2 审批）/ `all-writes`（R1+R2 审批） |
| `SSH_APPROVAL_TIMEOUT` | `120` | 等待批准秒数，超时拒绝 |
| `SSH_APPROVAL_FALLBACK` | `local-page` | `local-page` / `deny`（elicitation 不可用时） |

决策（2026-12-27）：审批默认开启（`high-risk`）；elicitation 不可用时
降级到本地审批页。无头/CI 场景由操作者显式设 `SSH_APPROVAL_MODE=off`。

### 1.5 审计与测试

- 审计事件：`approval_requested / approved / denied / timeout /
  session_grant`，含风险级别与原因，命令按现有规则脱敏。
- 测试：分类器表驱动测试（每类工具/action 至少一例）、批准哈希不匹配
  拒绝、过期拒绝、重复消费拒绝、elicitation 不可用时降级/拒绝、
  会话放行范围不越界。全部 mock，不连真实主机。

## 2. 沙盒

### 2.1 L1 远程账号沙盒（服务端强制，收益最高）

目标机部署（文档 + 脚本模板，不自动执行）：

- 专用账号 `ssh-licco`（非 root、无 sudo 或仅 sudoers 白名单具体命令）；
- `authorized_keys` 加 `restrict,from="<操作者IP>"`；
- sshd `Match User ssh-licco`：`AllowTcpForwarding no`（隧道功能需
  单独放开）、`X11Forwarding no`、`PermitTunnel no`、`MaxSessions` 限额；
- 工作目录独立，应用目录 ACL 只给必要写权限。

配套自检：新增 `ssh_process action=sandbox_check`（或独立工具，待定），
连接后探测：当前 uid 是否 root、sudo -l 输出、转发是否可用、
家目录权限、sshd 配置关键项，输出 0–100 沙盒分与整改建议。
自检只读，不改远程配置。

### 2.2 L2 远程命令沙盒（可选 profile）

`SSH_SANDBOX_MODE=off|readonly|limited`，默认 `off`：

- `readonly`：execute 命令经 `systemd-run --scope -p ProtectSystem=strict
  -p PrivateTmp=true -p NoNewPrivileges=true`（或 bubblewrap 等价参数）
  包裹，系统目录只读，适合排查/巡检；
- `limited`：在 readonly 基础上开放工作目录写权限，并加
  `CPUQuota/MemoryMax/TasksMax` 资源上限；
- 远程无 systemd/bwrap 时明确报错，不静默裸跑；
- 与 sudo、docker、后台任务、screen/tmux 的组合默认拒绝并说明。

### 2.3 L3 本地进程沙盒（部署形态）

提供容器化运行示例（Dockerfile/compose 模板）：只读根文件系统、
仅挂载配置与审计目录、出站网络只允许目标主机端口、不挂载
`~/.ssh` 全目录（只挂单把密钥文件）。定位为可选部署方式，
不改变默认本地运行体验。

## 3. 组合策略

- 审批与沙盒互补：沙盒限制「能做什么」，审批决定「这次做不做」。
- R3 硬拦截不因沙盒/审批放宽；`SSH_ALLOW_PRIVILEGED_COMMANDS` 与
  审批同时开启时，R2 操作仍需批准。
- 沙盒自检分低（如 root 登录）时，文档建议把审批模式提升为
  `all-writes`；不做自动联动，避免行为不可预测。

## 4. 分期与工作量

| 期 | 内容 | 预估 |
|---|---|---|
| P1 | 风险分类器 + elicitation 审批 + 审计 + 测试（MVP） | 1 个工作会话 |
| P2 | 本地审批页降级 + 会话级放行 | 0.5 |
| P3 | L1 部署指南 + sandbox_check 自检 | 0.5 |
| P4 | L2 命令沙盒 profile + L3 容器模板 | 1 |

## 5. 待决策

1. ~~审批默认模式~~ 已定：默认开（`high-risk`）。
2. ~~elicitation 降级~~ 已定：本地审批页。
3. ~~sandbox_check 形态~~ 已定：`ssh_process` 的 `action=sandbox_check`。
4. ~~L2 引擎~~ 已定：auto（优先 bwrap，降级 systemd-run，都没有则拒绝）。
