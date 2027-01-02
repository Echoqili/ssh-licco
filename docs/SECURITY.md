# 安全边界与加固配置

本项目可执行远程命令、修改远程文件。安全检查用于减少误操作，不构成远程 shell 沙箱。
远程账号的操作系统权限仍是最终权限边界。建议使用专用的非 root 账号，按任务授权，
通过远程目录权限、容器或 SSH 服务端限制控制可访问范围。

## 本次行为变更

- `ssh_connect` 默认 `accept_new_host_key=false`，严格验证已信任的主机密钥。
  请通过可信渠道核对服务器指纹，并预先配置 `~/.ssh/known_hosts`，
  或传入 `known_hosts_path`。密钥变更时应核查原因。
  显式开启自动接受未知密钥会削弱首次连接的身份校验；已有密钥仍会加载并检查。
- `confirm_dangerous` 只表示确认操作风险，不能绕过命令白名单、语法检查或硬拦截。
  该参数由调用方提供，不能当作独立的人类审批记录。
- `strict` 使用较小的基础命令列表，默认不开放 shell、解释器、构建器等通用执行工具。
  如确有需要，由操作者配置 `SSH_EXTRA_ALLOWED_COMMANDS` 或白名单文件。
  添加 `bash`、`python` 等会扩大执行权限；`balanced` 和 `relaxed` 仍允许广泛运维操作。
- `balanced` 也会拒绝换行、回车和 `&` 命令分隔。需要后台执行时使用工具的
  `background` 参数。
- 本地上传源和下载目标使用独立的 `SSH_LOCAL_BASE_DIR`，默认当前工作目录。
  相对本地路径按此目录解释；解析符号链接后越界的路径和凭据目录会拒绝访问。
- Unix SFTP 路径在远端规范化后检查：`strict` / `balanced` 限于 `SSH_BASE_DIR`
  （默认 `/home`），所有模式均保护系统敏感路径与 `.ssh` 目录。
  校验失败会终止操作。`SSH_BASE_DIR` 是 Unix 路径配置，不是 Windows ACL。
- `remote_copy` 强制检查目标主机密钥，端口限整数 1–65535，目标路径限简单绝对路径。
  不再支持通过 `target_password` 把密码放入 `sshpass` 命令行；请在源服务器配置密钥认证。
  源服务器也需要预先信任目标主机。该操作由源端 scp/rsync 执行，不能提供与 SFTP 相同的
  路径隔离保证；对非可信来源不要开放服务器间复制。
- 删除操作（命令中的 `rm`/`rmdir` 目标与 SFTP `delete`）默认拒绝敏感路径。
  命令删除默认由 `SSH_FORBID_RM_COMMANDS=true` 直接禁止；关闭该开关后，敏感路径
  （`/`、`.ssh`、`/etc`、`/root`、`/boot`、`/var/log` 等）仍会被拒绝。
- SFTP `delete` 的 `remote_paths` 批量删除会逐条校验每个路径；`recursive=true` 时
  仅删除目录内部条目并删除链接本身（不跟随目录内的符号链接），根路径仍按上述
  敏感路径规则在远端规范化后校验。批量/递归删除在单个 MCP 请求内执行，
  但删除范围更大，调用方应确认路径与 `SSH_BASE_DIR` 边界。
- `SSH_FORBID_RM_COMMANDS` 默认 `true`，全局禁止执行 `rm`/`rmdir`/`unlink`
  以及 `find ... -delete`；通过 `sudo`、`xargs`、`bash -c` 包装同样会被拦截。
  该策略与安全级别、`confirm_dangerous`、`confirmation_layer` 无关。确需放开时，
  显式设置 `SSH_FORBID_RM_COMMANDS=false` 并重启服务。SFTP `delete` 不受此开关影响，
  仍按敏感路径黑名单校验。完整环境变量表见 README「完整环境变量速查」。
- 核心依赖已锁定至已修复已知 CVE 的最低安全版本：`mcp>=2.2.0`、`pydantic>=2.10.0`、
  `paramiko>=3.4.0`、`asyncssh>=2.17.0`、`pydantic-settings>=2.6.0`（开发依赖 `requests>=2.32.4`）。

## 示例

```json
{
  "SSH_SECURITY_LEVEL": "strict",
  "SSH_BASE_DIR": "/home/deploy/app",
  "SSH_LOCAL_BASE_DIR": "D:/transfers",
  "SSH_FORBID_RM_COMMANDS": "true"
}
```

上述环境变量放在 MCP 启动配置的 `env` 中。主机密钥参数通过 `ssh_connect` 提供，
不通过环境变量设置。启用严格模式后，部署、Docker 和其他写操作可能需要显式扩展白名单。

## 验证与限制

回归测试使用模拟 SSH/SFTP，覆盖确认参数绕过、命令分隔符、目录边界、敏感路径、
远程符号链接、本地目录隔离和端口注入。测试不访问真实服务器。
符号链接检查与实际文件操作之间仍可能发生竞态；应以文件系统权限和专用传输目录限制
非可信进程改写路径。命令黑名单不能穷举编码、解释器及脚本中的所有行为。

可在本地运行 `python -m pytest tests -q` 验证回归测试；
依赖漏洞检查可安装 `pip-audit` 后运行 `python -m pip_audit --desc`。
MCP Market 的评分依据和刷新时间由平台控制；本地测试通过不代表平台已重新评分。

## 报告漏洞

请勿在公开 Issue 中提交密码、私钥或可攻击真实主机的细节。
优先使用仓库的 GitHub 私密漏洞报告入口（若已启用），否则先联系维护者确认私密沟通方式。

## 推荐档加固（safe 分支）

以下能力在 `strict` / `balanced` 下默认禁止，只有操作者在 MCP 启动配置的
`env` 中显式设置 `SSH_ALLOW_PRIVILEGED_COMMANDS=true` 才能放开；调用方
（AI）无法通过工具参数自行开启：

- 读取凭据路径（`.ssh/`、`id_rsa`/`id_ed25519` 等私钥、`authorized_keys`、
  `.aws/credentials`、`.gnupg/`、`/etc/shadow`）与云元数据地址
  （`169.254.169.254` 等）
- 解释器内联代码（`python -c`、`node -e`、`ruby -e`、`php -r`）；
  `bash -c` 的内层命令会按同一策略递归校验
- `docker run/create/exec` 的 `--privileged`、`--cap-add SYS_ADMIN/ALL`、
  host 命名空间、`--device`、挂载 `/`、`/etc`、`/root` 等敏感目录或
  `docker.sock`
- `nc` 监听/执行模式、`find -exec`、awk `system()`、sed `e` 命令、
  tar 命令执行选项、`git -c` 配置注入
- `reboot` / `shutdown` / `poweroff` / `eval` / `xargs`（balanced 白名单已移除，
  `relaxed` 仍可用）、`systemctl stop sshd`、`kill` PID 0/1
- 重定向或 `tee` 写入 `.ssh`、cron、sudoers、systemd 等持久化位置；
  shell 启动文件（`.bashrc`、`.bash_profile`、`.profile`、`.zshrc` 等）
  与 `.config/autostart`、`.config/systemd` 同样受保护，`sed -i`、
  cp/mv/install/ln 的目标与 `dd of=` 也按同一名单校验（读出备份不受影响）
- 等效删除与 rm 同等对待：`SSH_FORBID_RM_COMMANDS=true`（默认）时，
  `shred`、`truncate -s 0`、解释器内联代码中的删除调用
  （`os.remove`、`shutil.rmtree` 等）在所有安全级别（含 relaxed）
  都被拦截；确需放开时由操作者设置 `SSH_FORBID_RM_COMMANDS=false`
- 审批分类：解释器内联代码、等效删除、持久化位置写入均为 R2，
  逐次审批、不可会话放行（relaxed 下策略不拦时由审批兜底）
- 凭据路径（`.ssh/`、私钥、`authorized_keys`、`.aws/credentials`、
  `.gnupg/`、`/etc/shadow`）与云元数据地址在所有安全级别（含
  relaxed）硬拦，与 rm 禁令同级；操作者设置
  `SSH_ALLOW_PRIVILEGED_COMMANDS=true` 才能放开，审批分类中同为
  R2 兜底。relaxed 的管道、`;`、`$()` 等复合命令仍放行

其他变更：

- `accept_new_host_key=true` 或 `strict_host_key_checking=false` 需要操作者
  设置 `SSH_ALLOW_ACCEPT_NEW_HOST_KEY=true`；`save_config=true` 需要
  `SSH_ALLOW_SAVE_CONFIG=true`（会明文保存密码）。否则直接拒绝并说明原因。
- 结构化工具参数（docker 镜像名/`tail`、process `task_id`/pid/信号、
  隧道端口与主机、session 行数）全部校验后再拼命令，杜绝 shell 注入绕过。
- 生成私钥：RSA 至少 2048 位；保存时拒绝覆盖已有文件与
  `authorized_keys`/`config`/`known_hosts`，私钥以 0600 独占创建。
- 含密码的配置文件原子写入且权限 0600。
- 审计日志默认开启（`~/.ssh-licco/audit.log`，`SSH_AUDIT_LOG_PATH=off`
  可关闭），命令与详情中的密码/token/私钥自动脱敏，文件 0600 并轮转。
- 命令超时上限 3600 秒，stdout/stderr 各截断于 5 MB，文件写入内容与
  批量删除路径数设上限，防止资源耗尽。
- 核心依赖加安全上界，并显式声明直接依赖 `cryptography`。

迁移提示：升级后若某条命令被拦，先看报错中的环境变量名；确属操作者
意图时，在 MCP 配置 `env` 中设置对应开关并重启服务，不要改用
`relaxed` 绕过全部策略。

## 人工审批（默认开启）

高危操作（R2：sudo、删除、docker run/build、开隧道、kill、连接新主机、
保存私钥等）执行前需要操作者批准：优先通过 MCP elicitation 弹窗，
客户端不支持时降级为本地一次性审批页（自动打开浏览器，URL 只出现在
服务端 stderr，绝不返回给调用方）；超时或拒绝则不执行。
`SSH_APPROVAL_MODE=off|high-risk|all-writes`（默认 `high-risk`），
`SSH_APPROVAL_TIMEOUT` 默认 120 秒。批准/拒绝全部进审计日志。
调用方传入的 `confirm_dangerous` 不构成授权。

## 配置层级与拦截顺序

排查「为什么配了开关还是被拦」时，先按这条链路定位层级，再改对应层的开关。

### 连接参数的来源优先级

| 优先级 | 来源 | 说明 |
|--------|------|------|
| 1 | 工具调用显式参数 | `ssh_connect(host=..., username=...)` |
| 2 | `hosts.json` 条目 | `ssh_connect(name="prod-01")`，新增条目需重载 MCP 会话 |
| 3 | 环境变量 | `SSH_HOST` 等，作为兜底 |

`sudo_password` 是唯一逐级回退的字段（参数 → hosts.json → 环境变量）。
`SSH_FORCE_ENV_CONFIG` 目前只被读入内部配置、尚未参与合并逻辑（预留），
不能用来覆盖 `hosts.json`。

### 拦截顺序（前面的层命中后不再往下走）

1. **硬拦截（无开关）**：灾难命令（`rm -rf` 绝对路径、`mkfs`、`dd` 覆盘、
   fork bomb）、rm 家族与等效删除、凭据路径与云元数据地址。
2. **命令策略层**：`SSH_SECURITY_LEVEL` 决定白名单/黑名单判定。
3. **操作者例外层**：`SSH_EXTRA_ALLOWED_COMMANDS` 只补充「未知命令」；
   `SSH_ALLOW_PRIVILEGED_COMMANDS=true` 才放开内置默认禁止项
   （内联代码、特权容器、监听端口、电源命令、凭据路径）。
4. **人工审批层**：`SSH_APPROVAL_MODE` 要求对 R2 高危操作批准。
5. **沙盒层**：`SSH_SANDBOX_MODE` 用 bubblewrap / systemd-run 包裹命令。
6. **远端账号权限**：最终边界，取决于登录账号本身的系统权限。

### 三个常见误配

- **白名单加了命令仍被拦**：命中的是第 1 层硬拦截或第 3 层的默认禁止项，
  `SSH_EXTRA_ALLOWED_COMMANDS` 对这两层无效。
  rm 家族只能靠 `SSH_FORBID_RM_COMMANDS=false` 放开；
  内联代码、特权容器、凭据路径只能靠 `SSH_ALLOW_PRIVILEGED_COMMANDS=true`。
- **靠降档绕过限制**：`relaxed` 只放松第 2 层命令策略，第 1、4、5 层照旧生效。
- **只调了总会话上限**：`SSH_MAX_SESSIONS`（默认 20）与
  `SSH_MAX_SESSIONS_PER_HOST`（默认 5）互不联动，单主机上限需单独设置。

### 主机密钥文件

不支持用环境变量指定 `known_hosts` 文件（`SSH_KNOWN_HOSTS` 未实现），
请用 `ssh_connect(known_hosts_path=...)` 工具参数；弱化校验收仍受
`SSH_ALLOW_ACCEPT_NEW_HOST_KEY=true` 的操作者授权约束。
