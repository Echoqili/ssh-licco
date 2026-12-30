"""
SSH-LICCO Security Module
安全验证和防护模块 - 支持多级安全策略
"""

import logging
import os
import re
import shlex
from enum import Enum
from pathlib import Path, PurePosixPath

logger = logging.getLogger(__name__)


class SecurityLevel(Enum):
    """安全级别枚举"""

    STRICT = "strict"  # 严格模式 - 生产环境
    BALANCED = "balanced"  # 平衡模式 - 默认
    RELAXED = "relaxed"  # 宽松模式 - 开发/测试


class RiskLevel(Enum):
    """风险级别枚举"""

    SAFE = "safe"  # 安全 - 无风险
    LOW = "low"  # 低风险 - 轻微影响
    MEDIUM = "medium"  # 中风险 - 需要注意
    HIGH = "high"  # 高风险 - 需要确认
    CRITICAL = "critical"  # 严重风险 - 需要多次确认


class SecurityError(Exception):
    """安全异常类

    Attributes:
        hard_block: 若为 True，表示该错误来自硬拦截（无法通过参数绕过），
            调用方应在错误响应中不要提示任何 bypass 方案。
    """

    def __init__(self, message: str, hard_block: bool = False):
        super().__init__(message)
        self.hard_block = hard_block


# 全局禁止删除命令（rm/rmdir/unlink）的开关，默认开启
RM_FORBID_ENV = "SSH_FORBID_RM_COMMANDS"
_RM_COMMAND_NAMES = {"rm", "rmdir", "unlink"}
_FIND_DELETE_RE = re.compile(r"(?:^|[\s;&|])find\b[^;&|\n]*\s-delete\b")


def rm_commands_forbidden() -> bool:
    """读取 SSH_FORBID_RM_COMMANDS，默认 True（严禁 rm 相关命令）。"""
    raw = os.getenv(RM_FORBID_ENV, "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def privileged_commands_allowed() -> bool:
    """Operator opt-in (MCP env) for capabilities blocked by default in
    strict/balanced mode: inline interpreter code, privileged containers,
    listeners, power commands and credential-path access.

    The MCP caller cannot set this; only the operator who launches the
    server can, via SSH_ALLOW_PRIVILEGED_COMMANDS=true.
    """
    return os.getenv("SSH_ALLOW_PRIVILEGED_COMMANDS", "").strip().lower() in {
        "1", "true", "yes", "on",
    }


# 等效删除：不叫 rm，但效果相同。shred 覆写（-u 时删除）、
# truncate -s 0 清空文件、解释器内联代码里的删除调用。
_TRUNCATE_ZERO_RE = re.compile(
    r"\btruncate\b[^;&|\n]*?(?:-s\s*0(?:\s|$)|--size[= ]0(?:\s|$))"
)
_RSYNC_DELETE_RE = re.compile(
    r"\brsync\b[^;&|\n'\"]*\s--del(?:ete)?(?:\b|[-=])"
)
_GIT_CLEAN_RE = re.compile(
    r"\bgit\b[^;&|\n'\"]*\bclean\b[^;&|\n]*(?:--force|-[a-zA-Z]*f[a-zA-Z]*)"
)
_INLINE_DELETE_RE = re.compile(
    r"\b(?:os\.remove|os\.unlink|os\.rmdir|os\.removedirs|os\.truncate|"
    r"shutil\.rmtree|fs\.unlink|fs\.rm|fs\.rmSync|fs\.rmdir|fs\.rmdirSync)\b|"
    r"\.unlink\s*\("
)


def _contains_rm_command(command: str) -> bool:
    """判断命令中是否调用了删除操作（含 sudo、xargs、bash -c 等包装）。

    覆盖 rm/rmdir/unlink、find -delete，以及等效删除手段
    shred、truncate -s 0、解释器内联代码中的删除调用、rsync --delete、git clean——
    否则 rm 禁令在 relaxed 模式下可被这些手段绕过。
    """
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()

    for token in tokens:
        # 引号包裹的完整子命令（如 bash -c "rm -rf /"）会作为单个 token 出现
        for part in re.split(r"[\s;&|()`'\"]+", token):
            if part.rsplit("/", 1)[-1] in _RM_COMMAND_NAMES | {"shred"}:
                return True

    # find ... -delete 不是 rm 命令，但属于同类删除操作
    if _FIND_DELETE_RE.search(command):
        return True
    if _TRUNCATE_ZERO_RE.search(command):
        return True
    if _RSYNC_DELETE_RE.search(command):
        return True
    if _GIT_CLEAN_RE.search(command):
        return True
    return bool(_INLINE_DELETE_RE.search(command))


class CommandValidator:
    """命令验证器 - 防止命令注入攻击"""

    # Strict defaults omit interpreters and tools with general execution features.
    # Explicit operator additions remain possible through the configured allowlist.
    STRICT_ALLOWED_COMMANDS = {
        "ls", "pwd", "cat", "head", "tail", "grep", "egrep", "fgrep",
        "wc", "cut", "sort", "uniq", "tr", "uname", "whoami", "id",
        "uptime", "ps", "free", "df", "du", "stat", "readlink", "realpath",
        "echo", "printf", "true", "false",
    }

    # 基础允许的命令白名单（所有模式都允许）
    BASE_ALLOWED_COMMANDS: set[str] = {
        # Shell
        "bash",
        "sh",
        "zsh",
        "csh",
        "tcsh",
        "ksh",
        "dash",
        # 基础命令
        "ls",
        "dir",
        "cd",
        "pwd",
        "cat",
        "head",
        "tail",
        "less",
        "more",
        "grep",
        "egrep",
        "fgrep",
        "find",
        "which",
        "whereis",
        "type",
        # 系统信息
        "uname",
        "hostname",
        "whoami",
        "id",
        "uptime",
        "date",
        "cal",
        "top",
        "htop",
        "ps",
        "free",
        "df",
        "du",
        "vmstat",
        "iostat",
        "mpstat",
        # 网络
        "ping",
        "ping6",
        "netstat",
        "ss",
        "dig",
        "nslookup",
        "host",
        "nc",
        "telnet",
        "traceroute",
        "mtr",
        # 文件操作
        "cp",
        "mv",
        "rm",
        "mkdir",
        "rmdir",
        "touch",
        "chmod",
        "chown",
        "chgrp",
        "ln",
        "tar",
        "gzip",
        "gunzip",
        "bzip2",
        "bzcat",
        "zip",
        "unzip",
        "rsync",
        "scp",
        "sftp",
        "rsync",
        # 文本处理
        "echo",
        "printf",
        "sed",
        "awk",
        "cut",
        "sort",
        "uniq",
        "wc",
        "tr",
        "nl",
        "fmt",
        "fold",
        "paste",
        "join",
        # Docker & Container
        "docker",
        "docker-compose",
        "docker-compose-v2",
        "podman",
        "containerd",
        "runc",
        # 系统管理
        "systemctl",
        "journalctl",
        "service",
        # 开发工具
        "git",
        "git-lfs",
        "svn",
        "hg",
        "make",
        "cmake",
        "autoconf",
        "automake",
        "gcc",
        "g++",
        "clang",
        "rustc",
        "cargo",
        "go",
        "npm",
        "yarn",
        "npx",
        "python",
        "python3",
        "pip",
        "pip3",
        "node",
        "nodejs",
        "java",
        "javac",
        "mvn",
        "gradle",
        "dotnet",
        "csharp",
        "ruby",
        "rails",
        "bundle",
        # 包管理
        "apt-get",
        "apt",
        "apt-cache",
        "apt-key",
        "dpkg",
        "dpkg-deb",
        "yum",
        "dnf",
        "rpm",
        "dnf-yum",
        "pacman",
        "makepkg",
        "brew",
        "port",
        # 文本编辑器
        "vim",
        "vi",
        "nano",
        "emacs",
        "nedit",
        "pico",
        "joe",
        # 进程管理
        "kill",
        "pkill",
        "killall",
        "nice",
        "renice",
        "bg",
        "fg",
        "jobs",
        # 后台/会话/等待（部署、压测、构建等长任务必需）
        "sleep",
        "nohup",
        "setsid",
        "disown",
        "wait",
        "screen",
        "tmux",
        "byobu",
        "timeout",
        "watch",
        "time",
        "true",
        "false",
        "test",
        "[",
        # 安全工具
        "openssl",
        "gpg",
        "ssh-keygen",
        "ssh-agent",
        # 实用工具
        "wget",
        "curl",
        "httpie",
        "jq",
        "curlftpfs",
        "ncftp",
        # 数据库
        "mysql",
        "mysqladmin",
        "mysqldump",
        "psql",
        "pg_dump",
        "pg_restore",
        "mongosh",
        "mongodump",
        "mongorestore",
        "redis-cli",
        "redis-server",
        # 监控工具
        "prometheus",
        "grafana-server",
        "telegraf",
        "influxd",
        "zabbix",
        "nagios",
        # Web 服务器（运维常用，之前遗漏导致 relaxed 之外的模式被拦截）
        "nginx",
        "nginx-debug",
        "apache2",
        "apache2ctl",
        "httpd",
        "caddy",
        "haproxy",
        "traefik",
        "envoy",
        "openresty",
        "tengine",
        # Node.js 进程管理
        "pm2",
        "forever",
        "nodemon",
        # 系统硬件信息
        "lscpu",
        "lsblk",
        "lspci",
        "lsusb",
        # 网络配置
        "ip",
        "ifconfig",
        "route",
        "arp",
        # 包管理（补充）
        "snap",
        # 文本处理（补充）
    }

    # 扩展命令（仅在 relaxed 模式允许）
    EXTENDED_COMMANDS: set[str] = {
        "sudo",
        "su",
        "doas",
        "rm",
        "rmdir",
        "shutdown",
        "reboot",
        "poweroff",
        "halt",
        "chmod",
        "chown",
        "chgrp",
        "mount",
        "umount",
        "fsck",
        "mkfs",
        "dd",
        "fdisk",
        "parted",
        "lvcreate",
        "vgcreate",
        "useradd",
        "userdel",
        "groupadd",
        "groupdel",
        "setfacl",
        "getfacl",
        "chcon",
        "restorecon",
        "eval",
        "chpasswd",
        "passwd",
        "xargs",
        "iptables",
        "ip6tables",
        "firewalld",
        "ufw",
        "systemctl",
        "service",
    }

    # 危险字符模式（strict 模式检查）
    DANGEROUS_PATTERNS_STRICT = [
        r"\|",  # 管道
        r"&",  # 后台执行
        r";",  # 命令分隔
        r"\$\(",  # 命令替换 $()
        r"`",  # 命令替换 ``
        r">",  # 重定向
        r"<",  # 输入重定向
        r"\n",  # 换行注入
        r"\r",  # 回车注入
    ]

    # 危险字符模式（balanced 模式检查）
    DANGEROUS_PATTERNS_BALANCED = [
        r"&",  # additional commands, including && and background execution
        r"\n",
        r"\r",
        r"\|",  # 管道
        r";",  # 命令分隔
        r"\$\(",  # 命令替换
        r"`",  # 命令替换
    ]

    # relaxed 模式黑名单：即使宽松模式也必须阻止的高危命令模式
    # relaxed 不再使用白名单，改为黑名单机制——只阻止已知高危操作
    RELAXED_BLOCKED_PATTERNS = [
        r"rm\s+-rf\s+/(?:\s|$)",  # rm -rf /  (根目录递归删除)
        r"rm\s+-rf\s+/\*",  # rm -rf /*
        r"rm\s+-fr\s+/(?:\s|$)",  # rm -fr /
        r"rm\s+-rf\s+/[^\s]+/\*",  # rm -rf /任意路径/*  (递归删除任意子目录内容)
        r"rm\s+-rf\s+/[^\s]+",  # rm -rf /任意路径    (递归删除任意绝对路径)
        r"mkfs\.\w+",  # mkfs.*  (格式化文件系统)
        r"dd\s+if=/dev/(?:zero|random|urandom)\s+of=/dev/sd",  # dd 覆写磁盘
        r"dd\s+if=/dev/(?:zero|random|urandom)\s+of=/dev/nvm",  # dd 覆写 NVMe
        r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;",  # fork bomb :(){ :|:& };:
        r"chmod\s+-R\s+777\s+/(?:\s|$)",  # chmod -R 777 /
        r"chmod\s+-R\s+000\s+/(?:\s|$)",  # chmod -R 000 /
        r">\s*/dev/sd[a-z]",  # 写裸磁盘设备
        r">\s*/dev/nvme",  # 写裸 NVMe 设备
        r"shutdown\s+now",  # 立即关机
        r"poweroff\s+-f",  # 强制关机
        r"reboot\s+-f",  # 强制重启
        r"init\s+0",  # 关机
        r"killall\s+-9\s+",  # killall -9 (批量强杀)
        r"pkill\s+-9\s+",  # pkill -9 (批量强杀)
    ]

    # 硬拦截模式集：任何安全级别、confirm_dangerous、confirmation_layer 都不能绕过
    # 每条 (regex, category) 配对，category 用于审计日志识别命中类别
    # 对应 spec ssh-security "Hard Block on Catastrophic Commands"
    HARD_BLOCKED_PATTERNS: list[tuple[str, str]] = [
        # rm -rf / 任意绝对路径（含 -rf / -fr 两种顺序）
        (r"rm\s+-rf\s+/(?:\s|$|\*)", "absolute_path_rm_rf"),
        (r"rm\s+-fr\s+/(?:\s|$|\*)", "absolute_path_rm_rf"),
        (r"rm\s+-rf\s+/[^\s]+/\*", "absolute_path_rm_rf"),
        (r"rm\s+-fr\s+/[^\s]+/\*", "absolute_path_rm_rf"),
        (r"rm\s+-rf\s+/[^\s]+", "absolute_path_rm_rf"),
        (r"rm\s+-fr\s+/[^\s]+", "absolute_path_rm_rf"),
        # mkfs 任意文件系统格式化
        (r"mkfs\.\w+", "disk_format"),
        # dd 覆写磁盘
        (r"dd\s+if=/dev/(?:zero|random|urandom)\s+of=/dev/sd", "raw_disk_dd"),
        (r"dd\s+if=/dev/(?:zero|random|urandom)\s+of=/dev/nvm", "raw_disk_dd"),
        # bash fork-bomb（含各种空白变体）
        (r":\s*\(\s*\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;", "fork_bomb"),
        # chmod -R 777/000 /
        (r"chmod\s+-R\s+777\s+/(?:\s|$)", "root_chmod"),
        (r"chmod\s+-R\s+000\s+/(?:\s|$)", "root_chmod"),
        # 写裸磁盘设备（含 >> 重定向）
        (r">\s*/dev/sd[a-z]", "raw_disk_redirect"),
        (r">\s*/dev/nvme", "raw_disk_redirect"),
        (r">>\s*/dev/sd[a-z]", "raw_disk_redirect"),
        (r">>\s*/dev/nvme", "raw_disk_redirect"),
        # 凭据路径 / 云元数据：所有级别硬拦，不受 privileged opt-in 影响
        (r"(?i)/(?:root|home/[^/\s]+)/(?:\.+/?|/+)*\.ssh/", "credential_path"),
        (r"""(?i)(?:^|[\s=:'"])(?:~|\$HOME|\$\{HOME\})/(?:\.+/?|/+)*\.ssh/""", "credential_path"),
        (r"""(?i)(?:^|[/\s=:'"])(?:id_rsa|id_ed25519|id_ecdsa|id_dsa)(?:$|[\s'";|&])""", "credential_path"),
        (r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----", "credential_path"),
        (r"(?i)\.aws/credentials\b", "credential_path"),
        (r"(?i)application_default_credentials\.json", "credential_path"),
        (r"(?i)\.git-credentials\b", "credential_path"),
        (r"(?i)/etc/(?:g?shadow)\b", "credential_path"),
        (r"169\.254\.169\.254", "cloud_metadata"),
        (r"169\.254\.170\.2", "cloud_metadata"),
        (r"2852039166|0xa9fea9fe", "cloud_metadata"),
        (r"(?i)%31%36%39%2e%32%35%34%2e%31%36%39%2e%32%35%34", "cloud_metadata"),
        (r"(?i)fd00:ec2::254", "cloud_metadata"),
        (r"100\.100\.100\.200", "cloud_metadata"),
        (r"(?i)metadata\.google\.internal", "cloud_metadata"),
        (r"(?i)metadata\.tencentyun\.com", "cloud_metadata"),
        (r"/latest/meta-data/", "cloud_metadata"),
        (r"/computeMetadata/v1/", "cloud_metadata"),
        (r"(?i)x-aws-ec2-metadata-token", "cloud_metadata"),
    ]

    # 危险关键字
    # Substrings that mark credential material or cloud-metadata endpoints.
    # Checked in every security level unless the operator opted in to privileged
    # commands. Public keys are not exempted: .ssh access as a whole is
    # treated as credential access (SFTP enforces the same rule).
    DANGEROUS_KEYWORDS = [
        "passwd",
        "shadow",
        "/etc/shadow",
        "/etc/gshadow",
        "/root/.ssh",
        "/.ssh/",
        ".aws/credentials",
        ".gnupg/",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "id_dsa",
        "authorized_keys",
        "169.254.169.254",
        "169.254.170.2",
        "metadata.google.internal",
        "fd00:ec2::254",
    ]

    # 多层安全确认配置
    MULTI_LAYER_CONFIRMATION_ENABLED = True  # 是否启用多层确认
    CONFIRMATION_LAYERS = {
        RiskLevel.CRITICAL: 3,  # 严重风险需要3次确认
        RiskLevel.HIGH: 2,  # 高风险需要2次确认
        RiskLevel.MEDIUM: 1,  # 中风险需要1次确认
        RiskLevel.LOW: 0,  # 低风险不需要确认
        RiskLevel.SAFE: 0,  # 安全不需要确认
    }

    # 危险命令分类和风险评估
    DANGEROUS_COMMAND_PATTERNS = {
        # 删除操作 - 最高风险
        RiskLevel.CRITICAL: [
            r"rm\s+-rf\s+/",  # rm -rf / (根目录删除)
            r"rm\s+-rf\s+/\*",  # rm -rf /*
            r"rm\s+-fr\s+/",  # rm -fr /
            r"rm\s+-rf\s+/[^/]+/\*",  # rm -rf /path/*
            r"rm\s+-rf\s+/[^/]+$",  # rm -rf /path
            r"shred\s+-.*\s+/",  # shred 安全删除
        ],
        # 系统操作 - 高风险
        RiskLevel.HIGH: [
            r"reboot",  # 重启系统
            r"shutdown",  # 关机系统
            r"poweroff",  # 强制关机
            r"init\s+0",  # 关机
            r"rm\s+-rf\s+",  # 任何 rm -rf 操作
            r"rm\s+-fr\s+",  # 任何 rm -fr 操作
        ],
        # 文件系统操作 - 中高风险
        RiskLevel.MEDIUM: [
            r"mkfs\.\w+",  # 格式化文件系统
            r"fdisk",  # 磁盘分区
            r"parted",  # 磁盘分区工具
            r"dd\s+if=/dev/",  # dd 操作磁盘设备
            r"mount\s+.*\s+/",  # 挂载到根目录
            r"chmod\s+-R\s+777\s+/",  # 递归设置根目录权限
            r"userdel",  # 删除用户
            r"groupdel",  # 删除组
        ],
        # 网络和防火墙操作 - 中等风险
        RiskLevel.LOW: [
            r"iptables",  # 防火墙规则
            r"firewalld",  # 防火墙管理
            r"ufw",  # Ubuntu防火墙
            r"route\s+del",  # 删除路由
        ],
    }

    # 风险描述和警告消息
    RISK_DESCRIPTIONS = {
        RiskLevel.CRITICAL: "🔴 严重风险 - 可能导致系统完全损坏或数据永久丢失",
        RiskLevel.HIGH: "🟠 高风险 - 可能影响系统运行或导致重要数据丢失",
        RiskLevel.MEDIUM: "🟡 中等风险 - 可能影响系统配置或部分功能",
        RiskLevel.LOW: "🟢 低风险 - 轻微影响，但仍需注意",
        RiskLevel.SAFE: "✅ 安全 - 无明显风险",
    }

    def __init__(
        self,
        security_level: SecurityLevel = SecurityLevel.BALANCED,
        extra_allowed_commands: set[str] | None = None,
    ):
        """
        初始化命令验证器

        Args:
            security_level: 安全级别
            extra_allowed_commands: 额外允许的命令
        """
        self.security_level = security_level
        self.extra_allowed_commands = extra_allowed_commands or set()

        # 根据安全级别设置严格程度
        if security_level == SecurityLevel.STRICT:
            self.strict_mode = True
            self.dangerous_patterns = self.DANGEROUS_PATTERNS_STRICT
        elif security_level == SecurityLevel.BALANCED:
            self.strict_mode = True
            self.dangerous_patterns = self.DANGEROUS_PATTERNS_BALANCED
        else:  # RELAXED
            self.strict_mode = False
            self.dangerous_patterns = []

        self.allowed_commands = self._build_allowed_commands()
        self._compile_patterns()

        # 编译风险评估正则表达式
        self._risk_pattern_regex = {}
        for risk_level, patterns in self.DANGEROUS_COMMAND_PATTERNS.items():
            self._risk_pattern_regex[risk_level] = [re.compile(pattern) for pattern in patterns]

        # relaxed 模式黑名单正则（独立编译，与白名单模式的 dangerous_regex 区分）
        self._relaxed_blocked_regex = [
            re.compile(pattern) for pattern in self.RELAXED_BLOCKED_PATTERNS
        ]

        # 硬拦截正则：所有安全级别都生效，confirm_dangerous 也无法绕过
        # 存储为 (compiled_regex, category) 元组列表，category 用于审计日志
        self._hard_block_regex: list[tuple[re.Pattern, str]] = [
            (re.compile(pattern), category)
            for pattern, category in self.HARD_BLOCKED_PATTERNS
        ]

    def _build_allowed_commands(self) -> set[str]:
        """构建允许的命令集合"""
        allowed = (
            self.STRICT_ALLOWED_COMMANDS.copy()
            if self.security_level == SecurityLevel.STRICT
            else self.BASE_ALLOWED_COMMANDS.copy()
        )

        # 在 relaxed 模式添加扩展命令（兼容性保留，relaxed 实际用黑名单）
        if self.security_level == SecurityLevel.RELAXED:
            allowed.update(self.EXTENDED_COMMANDS)

        # 添加用户自定义命令
        allowed.update(self.extra_allowed_commands)

        return allowed

    def _compile_patterns(self):
        """编译危险模式正则"""
        self.dangerous_regex = [re.compile(pattern) for pattern in self.dangerous_patterns]

    def check_hard_block(self, command: str) -> None:
        """硬拦截检查：与安全级别、confirm_dangerous、confirmation_layer 无关。

        任何匹配 HARD_BLOCKED_PATTERNS 的命令都会被拒绝并抛出 SecurityError(hard_block=True)。
        调用方应在错误响应中不要提示任何 bypass 方案。

        Args:
            command: 要检查的命令

        Raises:
            SecurityError: hard_block=True
        """
        if not command:
            return
        for regex, category in self._hard_block_regex:
            if regex.search(command):
                # 审计日志：仅记录命令和 category，不回显正则（避免泄露黑名单形状）
                logger.warning(
                    "hard-block command rejected: category=%s command=%s",
                    category,
                    command,
                )
                raise SecurityError(
                    f"命令被硬拦截（{category}），无法通过任何参数绕过。\n"
                    f"被阻止的命令：{command}\n"
                    f"如确需执行，请直接登录服务器操作。",
                    hard_block=True,
                )

        # 全局删除命令禁用（默认开启，可通过 SSH_FORBID_RM_COMMANDS=false 关闭）
        if rm_commands_forbidden() and _contains_rm_command(command):
            logger.warning(
                "hard-block command rejected: category=rm_forbidden command=%s",
                command,
            )
            raise SecurityError(
                "删除命令已被全局禁用（category=rm_forbidden）。\n"
                f"被阻止的命令：{command}\n"
                "当前 SSH_FORBID_RM_COMMANDS=true，rm/rmdir/unlink、shred、"
                "truncate -s 0、内联代码删除调用，以及通过 "
                "sudo、xargs、bash -c 等方式包装的删除都会被拦截。\n"
                "安全替代：推荐使用 ssh_file_transfer(direction='delete', remote_path=...) "
                "（支持 remote_paths 批量删除与 recursive=true 递归删除）。\n"
                "如确需放开 shell 删除命令，请在 MCP 配置中设置 SSH_FORBID_RM_COMMANDS=false 并重启服务。",
                hard_block=True,
            )

    def _check_hard_block(self, command: str) -> None:
        """validate_command 内部使用的硬拦截短路检查。"""
        self.check_hard_block(command)

    def validate_command(self, command: str, _depth: int = 0) -> bool:
        """
        验证命令是否安全

        Args:
            command: 要验证的命令

        Returns:
            bool: 是否安全

        Raises:
            SecurityError: 如果命令不安全
        """
        if not command or not command.strip():
            raise SecurityError("命令不能为空")

        # 0. 硬拦截：所有安全级别都生效，confirm_dangerous / confirmation_layer 也无法绕过
        # 先于所有其他检查，包括 RELAXED 模式的短路径，避免出现不同模式下行为不一致
        self._check_hard_block(command)

        # 分割命令获取基础命令
        try:
            cmd_parts = shlex.split(command)
        except ValueError as e:
            raise SecurityError(f"命令格式错误：{e}")

        if not cmd_parts:
            raise SecurityError("命令不能为空")

        base_command = cmd_parts[0]

        # 0.5 受限关键字（补充）：凭据路径 / 云元数据硬拦已在第 0 步
        # check_hard_block 完成，无法通过 SSH_ALLOW_PRIVILEGED_COMMANDS 放开；
        # 此处 DANGEROUS_KEYWORDS 仅作为可配置的关键字兜底。
        if not privileged_commands_allowed():
            lowered = command.lower()
            for keyword in self.DANGEROUS_KEYWORDS:
                if keyword in lowered:
                    raise SecurityError(
                        f"命令包含受限关键字：'{keyword}'\n"
                        f"这是为了保护系统安全，防止未授权访问敏感文件。\n"
                        f"如确需使用，请由操作者在 MCP 配置中设置 "
                        f"SSH_ALLOW_PRIVILEGED_COMMANDS=true 并重启服务。"
                    )

        # 1. relaxed 模式：黑名单机制（不检查白名单，只阻止高危命令）
        if self.security_level == SecurityLevel.RELAXED:
            for regex in self._relaxed_blocked_regex:
                if regex.search(command):
                    raise SecurityError(
                        f"命令匹配高危模式黑名单，已被阻止。\n"
                        f"被阻止的命令：{command}\n"
                        f"当前安全级别：relaxed（黑名单模式）\n"
                        f"如确需执行，请手动登录服务器操作。"
                    )
            # relaxed 模式跳过白名单和危险字符检查，直接通过
            # 仍检查命令长度
            if len(command) > 4096:
                raise SecurityError("命令过长（最大 4096 字符）")
            return True

        # 2. strict / balanced 模式：白名单机制
        if base_command not in self.allowed_commands:
            # 提供友好提示
            similar_cmds = self._find_similar_commands(base_command)
            hint = ""
            if similar_cmds:
                hint = f"\n提示：您可能是想用 {' 或 '.join(similar_cmds[:3])}？"

            raise SecurityError(
                f"命令 '{base_command}' 不在允许列表中。{hint}\n"
                f"当前安全级别：{self.security_level.value}\n"
                f"如需使用该命令，请设置环境变量：SSH_EXTRA_ALLOWED_COMMANDS={base_command}"
            )

        # 3. 严格模式下检查危险字符
        if self.strict_mode:
            for regex in self.dangerous_regex:
                if regex.search(command):
                    raise SecurityError(
                        f"命令包含危险字符，可能被用于命令注入。\n被阻止的命令：{command}"
                    )

        # 4. 检查命令长度
        if len(command) > 4096:
            raise SecurityError("命令过长（最大 4096 字符）")

        # 5. 特权能力检查（凭据关键字已在第 0.5 步全模式检查）
        if not privileged_commands_allowed():
            self._check_privileged_capabilities(command, cmd_parts, _depth)

        return True

    # -- privileged-capability checks (strict/balanced, operator opt-in) --
    _SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "csh", "tcsh"}
    _INLINE_CODE_FLAGS = {
        "python": {"-c"}, "python3": {"-c"},
        "node": {"-e", "--eval"}, "nodejs": {"-e", "--eval"},
        "ruby": {"-e"}, "perl": {"-e", "-E"}, "php": {"-r"},
    }
    _SENSITIVE_WRITE_TARGETS = (
        ".ssh", "authorized_keys", "/etc/cron", "/etc/sudoers",
        "/etc/systemd", "/lib/systemd", "/usr/lib/systemd",
        "/boot/", "/etc/shadow", "/etc/gshadow",
        "/var/spool/cron", "/etc/profile.d",
        ".config/autostart", ".config/systemd",
        "/etc/ld.so.conf", "/etc/ld.so.preload",
        "/etc/rc.local", "/etc/init.d",
        "/etc/passwd", "/etc/group",
        "/etc/ssh/sshd_config",
        ".git/hooks", ".local/share/autostart",
    )
    # Shell 启动文件：写入即持久化（下次登录自动执行）。
    _SENSITIVE_WRITE_BASENAMES = {
        ".bashrc", ".bash_profile", ".bash_login", ".bash_aliases",
        ".bash_logout", ".profile", ".zshrc", ".zprofile", ".zshenv", ".zlogin",
        ".cshrc", ".tcshrc", ".kshrc", ".login",
        ".pam_environment", "authorized_keys",
        ".netrc", ".pgpass",
    }

    @classmethod
    def _is_sensitive_write_target(cls, target: str) -> bool:
        target = target.strip("'\"").strip()
        target = re.sub(r"/+", "/", target).replace("/./", "/")
        basename = target.rstrip("/").rsplit("/", 1)[-1]
        if basename in cls._SENSITIVE_WRITE_BASENAMES:
            return True
        return any(t in target for t in cls._SENSITIVE_WRITE_TARGETS)

    def _check_privileged_capabilities(self, command, cmd_parts, _depth):
        base = cmd_parts[0].rsplit("/", 1)[-1]
        args = cmd_parts[1:]
        hint = (
            "如确需使用，请由操作者在 MCP 配置中设置 "
            "SSH_ALLOW_PRIVILEGED_COMMANDS=true 并重启服务。"
        )

        def block(what):
            raise SecurityError(f"{what}默认被禁止。\n{hint}")

        # Shell -c: validate the inner command with the same policy instead
        # of letting it bypass the allowlist.
        if base in self._SHELLS:
            for i, arg in enumerate(args):
                if arg.startswith("-") and "c" in arg[1:] and not arg.startswith("--"):
                    if _depth >= 3:
                        block("嵌套 shell 命令过深，")
                    if i + 1 >= len(args):
                        block("shell -c 缺少命令，")
                    self.validate_command(args[i + 1], _depth=_depth + 1)
                    break

        # Interpreter inline code cannot be allowlist-checked.
        flags = self._INLINE_CODE_FLAGS.get(base)
        if flags and any(a in flags or any(a.startswith(f + "=") for f in flags) for a in args):
            block(f"{base} 内联代码执行")

        # find -exec/-ok runs an unchecked command; -delete is hard-blocked.
        if base == "find" and any(a in {"-exec", "-execdir", "-ok", "-okdir"} for a in args):
            block("find -exec/-ok")

        # awk system()/getline and GNU sed e-command execute unchecked code.
        if base in {"awk", "gawk", "mawk", "nawk"} and re.search(
            r"\bsystem\s*\(|\bgetline\b", command
        ):
            block("awk system()/getline")
        if base == "sed" and re.search(r"(?:^|[\s'\";])e\s+\S|s/[^/]*/[^/]*/[a-z]*e\b", command):
            block("sed e 命令执行")

        # tar/zip helpers that run a command during extraction.
        if base in {"tar", "gtar"} and any(
            a.startswith(("--checkpoint-action", "--to-command", "--use-compress-program"))
            or a in {"-I", "--use-compress-program"}
            for a in args
        ):
            block("tar 命令执行选项")
        if base == "git" and any(a == "-c" or a.startswith("--config-env") for a in args):
            block("git -c 配置注入")

        # Docker container escape surface.
        if base in {"docker", "podman"} and args and args[0] in {"run", "create", "exec"}:
            joined = " ".join(args)
            if "--privileged" in args:
                block("docker --privileged")
            if re.search(r"--cap-add[= ]+(SYS_ADMIN|ALL)\b", joined):
                block("docker --cap-add SYS_ADMIN/ALL")
            if re.search(r"--(net|network|pid|ipc|uts)[= ]+host\b", joined):
                block("docker host 命名空间共享")
            if "--device" in args or any(a.startswith("--device=") for a in args):
                block("docker --device")
            if "docker.sock" in joined:
                block("挂载 docker.sock")
            for a in args:
                src = None
                if a in {"-v", "--volume"}:
                    idx = args.index(a)
                    src = args[idx + 1].split(":")[0] if idx + 1 < len(args) else None
                elif a.startswith(("-v", "--volume=", "--mount")):
                    m = re.search(r"(?:source|src)=([^,]+)", a) or re.match(r"-v([^:]+):", a)
                    src = m.group(1) if m else None
                if src in {"/", "/etc", "/root", "/proc", "/sys", "/dev", "/boot"}:
                    block(f"docker 挂载敏感目录 {src}")

        # Network listeners / exec (reverse-shell shape).
        if base in {"nc", "ncat", "netcat", "socat"} and any(
            a in {"-l", "-e", "-c", "--listen", "--exec", "--sh-exec"}
            or a.startswith(("--listen=", "--exec="))
            for a in args
        ):
            block(f"{base} 监听/执行模式")

        # Power and SSH-service control via systemctl/service.
        if base == "systemctl" and args:
            sub = next((a for a in args if not a.startswith("-")), "")
            if sub in {"reboot", "poweroff", "halt", "kexec"}:
                block(f"systemctl {sub}")
            if sub in {"stop", "disable", "mask", "kill"} and any(
                u in {"ssh", "sshd", "ssh.service", "sshd.service"} for u in args
            ):
                block("停止/禁用 SSH 服务")
        if base == "service" and len(args) >= 2 and args[0] in {"ssh", "sshd"} \
                and args[1] in {"stop", "restart"}:
            block("停止/重启 SSH 服务")

        # kill pid 0/1 (process group / init).
        if base in {"kill", "pkill", "killall"} and re.search(r"\s[01](?:\s|$)", command):
            block("kill PID 0/1")

        # Redirect / tee into persistence or credential locations.
        for m in re.finditer(r">>?\s*([^\s;|&]+)", command):
            target = m.group(1).strip("'\"")
            if self._is_sensitive_write_target(target):
                block(f"重定向写入敏感路径 {target}")
        if base == "tee":
            for a in args:
                if self._is_sensitive_write_target(a):
                    block(f"tee 写入敏感路径 {a}")

        # In-place edit / copy / move / dd onto persistence locations.
        if base == "sed" and any(
            a.startswith("-i") or a.startswith("--in-place") for a in args
        ):
            for a in args:
                if not a.startswith("-") and self._is_sensitive_write_target(a):
                    block(f"sed -i 修改敏感路径 {a}")
        if base in {"cp", "mv", "install", "ln", "rsync"}:
            dests = [a for a in args if not a.startswith("-")]
            if dests and self._is_sensitive_write_target(dests[-1]):
                block(f"{base} 写入敏感路径 {dests[-1]}")
        if base == "dd":
            for a in args:
                if a.startswith("of=") and self._is_sensitive_write_target(a[3:]):
                    block(f"dd 写入敏感路径 {a[3:]}")
        if base in {"curl", "wget"}:
            for i, a in enumerate(args):
                if a in {"-o", "-O", "--output", "--output-document", "-P", "--directory-prefix"}:
                    dest = args[i + 1] if i + 1 < len(args) else None
                elif a.startswith(("--output=", "--output-document=", "--directory-prefix=")):
                    dest = a.split("=", 1)[1]
                elif a.startswith(("-o", "-O")) and len(a) > 2:
                    dest = a[2:]
                else:
                    continue
                if dest and self._is_sensitive_write_target(dest):
                    block(f"{base} 写入敏感路径 {dest}")
        if base in {"sed", "awk", "gawk", "mawk", "nawk"}:
            for m in re.finditer(r"(?:^|[\s;{])(?:w|print)\s*>*\s*['\"]?([^\s;'\"]+)", command):
                if self._is_sensitive_write_target(m.group(1)):
                    block(f"{base} 写入敏感路径 {m.group(1)}")
            if re.search(r"\binplace\b", command):
                for a in args:
                    if not a.startswith("-") and self._is_sensitive_write_target(a):
                        block(f"{base} 原地写入敏感路径 {a}")
        if base in {"cp", "mv", "install", "ln"}:
            for i, a in enumerate(args):
                if a in {"-t", "--target-directory"} and i + 1 < len(args):
                    if self._is_sensitive_write_target(args[i + 1]):
                        block(f"{base} 写入敏感路径 {args[i + 1]}")
                elif a.startswith("--target-directory="):
                    dest = a.split("=", 1)[1]
                    if self._is_sensitive_write_target(dest):
                        block(f"{base} 写入敏感路径 {dest}")

    def _find_similar_commands(self, cmd: str) -> list:
        """查找相似的允许命令（用于友好提示）"""
        similar = []
        for allowed in self.allowed_commands:
            # 简单的前缀匹配
            if allowed.startswith(cmd[:3]) and len(allowed) < len(cmd) + 3:
                similar.append(allowed)
                if len(similar) >= 5:
                    break
        return similar

    def assess_risk_level(self, command: str) -> RiskLevel:
        """
        评估命令的风险级别

        Args:
            command: 要评估的命令

        Returns:
            RiskLevel: 风险级别
        """
        # 按风险级别从高到低检查
        for risk_level in [RiskLevel.CRITICAL, RiskLevel.HIGH, RiskLevel.MEDIUM, RiskLevel.LOW]:
            if risk_level in self._risk_pattern_regex:
                for regex in self._risk_pattern_regex[risk_level]:
                    if regex.search(command):
                        return risk_level

        return RiskLevel.SAFE

    def get_required_confirmations(self, command: str) -> int:
        """
        获取命令需要的确认次数

        Args:
            command: 要检查的命令

        Returns:
            int: 需要的确认次数
        """
        if not self.MULTI_LAYER_CONFIRMATION_ENABLED:
            return 0

        risk_level = self.assess_risk_level(command)
        return self.CONFIRMATION_LAYERS.get(risk_level, 0)

    def get_risk_description(self, command: str) -> tuple[RiskLevel, str]:
        """
        获取命令的风险描述

        Args:
            command: 要检查的命令

        Returns:
            tuple[RiskLevel, str]: 风险级别和描述信息
        """
        risk_level = self.assess_risk_level(command)
        description = self.RISK_DESCRIPTIONS.get(risk_level, "未知风险")
        return risk_level, description

    def generate_warning_message(self, command: str, layer: int = 1) -> str:
        """
        生成多层确认的警告消息

        Args:
            command: 要执行的命令
            layer: 当前确认层级（从1开始）

        Returns:
            str: 警告消息
        """
        risk_level, risk_description = self.get_risk_description(command)
        required_confirmations = self.get_required_confirmations(command)

        warning_header = {
            RiskLevel.CRITICAL: "🚨 严重危险操作警告",
            RiskLevel.HIGH: "⚠️  高风险操作警告",
            RiskLevel.MEDIUM: "⚡ 中等风险操作提醒",
            RiskLevel.LOW: "📌 低风险操作提示",
            RiskLevel.SAFE: "✅ 安全操作确认",
        }

        message = f"""
{"=" * 60}
{warning_header.get(risk_level, "操作确认")}
{"=" * 60}

{risk_description}

📋 将要执行的命令：
   {command}

🔐 安全确认流程：
   当前层级：{layer}/{required_confirmations}
   剩余确认：{required_confirmations - layer}

{"⚠️  重要提醒：" if risk_level in [RiskLevel.CRITICAL, RiskLevel.HIGH] else "💡 提示："}
   {
            "此操作不可逆！请确保您完全理解其后果。"
            if risk_level == RiskLevel.CRITICAL
            else "此操作可能影响系统稳定性，请谨慎操作。"
            if risk_level == RiskLevel.HIGH
            else "此操作可能影响系统配置，建议先备份。"
            if risk_level == RiskLevel.MEDIUM
            else "此操作影响较小，但建议仔细检查参数。"
        }

🛑 如需终止操作，请不设置 confirm_dangerous 参数
✅ 如确认执行，请设置 confirm_dangerous=true 并重试

{"=" * 60}
"""
        return message

    def check_multi_layer_confirmation(
        self, command: str, confirm_dangerous: bool = False, current_layer: int = 1
    ) -> tuple[bool, str]:
        """
        检查多层安全确认

        Args:
            command: 要执行的命令
            confirm_dangerous: 是否已确认危险操作
            current_layer: 当前确认层级

        Returns:
            tuple[bool, str]: (是否允许执行, 消息)
        """
        if not self.MULTI_LAYER_CONFIRMATION_ENABLED:
            return True, ""

        required_confirmations = self.get_required_confirmations(command)

        if required_confirmations == 0:
            return True, ""

        # 如果没有确认，返回警告消息
        if not confirm_dangerous:
            warning_message = self.generate_warning_message(command, current_layer)
            return False, warning_message

        # 检查确认层级是否足够
        if current_layer < required_confirmations:
            next_warning = self.generate_warning_message(command, current_layer + 1)
            return False, f"需要更多确认层级才能执行此操作。\n\n{next_warning}"

        # 所有确认层级都已完成
        risk_level, risk_description = self.get_risk_description(command)
        return (
            True,
            f"✅ 已完成 {required_confirmations} 层安全确认，允许执行 {risk_level.value} 风险操作。",
        )


# -----------------------------------------------------------------------------
# 删除操作备份辅助函数
# -----------------------------------------------------------------------------

def parse_deletion_command(command: str) -> tuple[bool, list[str]]:
    """解析命令是否为需要备份确认的删除操作，并返回目标路径列表。

    支持的形式（含 sudo 前缀）：
      - rm <path>
      - rm -f <path>
      - rm -rf <path>
      - rm -r <path>
      - rmdir <path>
      - rm --recursive --force <path>

    只要有明确删除目标（排除 --help/--version 等无目标用法）就返回 True。
    绝对路径的 rm -rf 会在硬拦截阶段被阻止，因此此处主要针对相对路径或
    已通过安全策略显式允许的删除操作。

    Args:
        command: 原始 shell 命令

    Returns:
        tuple[bool, list[str]]: (是否为删除操作, 目标路径列表)
    """
    try:
        parts = shlex.split(command)
    except ValueError:
        return False, []

    if not parts:
        return False, []

    # 支持 sudo rm ... / sudo rmdir ... 前缀
    if parts[0] == "sudo" and len(parts) > 1 and parts[1] in ("rm", "rmdir"):
        parts = parts[1:]
    elif parts[0] not in ("rm", "rmdir"):
        return False, []

    base = parts[0]
    targets: list[str] = []

    for part in parts[1:]:
        # 忽略帮助/版本信息类选项（无实际删除目标）
        if part in ("--help", "--version", "-V"):
            return False, []
        # 普通短选项（非 -- 长选项）不收集为 target
        if part.startswith("-") and len(part) > 1 and not part.startswith("--"):
            continue
        # 显式终止选项 `--` 本身不是 target
        if part == "--":
            continue
        # 长选项（如 --recursive）不是 target
        if part.startswith("--"):
            continue
        targets.append(part)

    # 有明确删除目标才触发备份确认
    if targets:
        return True, targets

    return False, []


def validate_deletion_targets(targets: list[str]) -> None:
    """校验删除目标是否命中远程敏感路径黑名单。

    命令执行层与 SFTP 文件层共用同一套黑名单（``FORBIDDEN_REMOTE_PATHS``），
    避免 ``rm -r /etc`` 之类的删除命令绕过文件传输层的路径保护。
    相对路径无法确定实际工作目录，交由调用方的工作目录约束，此处仅做格式检查。

    Args:
        targets: 待删除的目标路径列表

    Raises:
        SecurityError: 任一目标命中敏感路径或格式非法
    """
    from .remote_paths import _validate_remote_path

    for target in targets:
        if not target or target in (".", ".."):
            continue
        is_safe, error_message = _validate_remote_path(target, operation="delete")
        if not is_safe:
            raise SecurityError(error_message)


def generate_backup_command(targets: list[str]) -> str:
    """为删除目标生成前置备份命令。

    备份目录：/tmp/ssh_mcp_backup_<timestamp>/
    使用 cp -a 保留文件属性，失败时通过 && 阻止后续删除执行。

    Args:
        targets: 删除目标路径列表

    Returns:
        str: 备份命令；若目标均无效则返回空字符串
    """
    from datetime import datetime

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = f"/tmp/ssh_mcp_backup_{timestamp}"
    valid_targets = [t for t in targets if t and t not in (".", "..")]
    if not valid_targets:
        return ""

    quoted_targets = " ".join(shlex.quote(t) for t in valid_targets)
    return (
        f"mkdir -p {shlex.quote(backup_dir)} && "
        f"cp -a {quoted_targets} {shlex.quote(backup_dir)}/ && "
        f"echo 'Backed up to {shlex.quote(backup_dir)}/'"
    )


def format_backup_prompt(command: str, targets: list[str]) -> str:
    """生成备份确认提示文案。"""
    targets_str = ", ".join(targets)
    # rmdir 删除的是目录但非递归；rm -r/rf 属于递归删除。
    operation_type = "目录删除操作" if command.lstrip().startswith("rmdir") else "递归删除操作"
    return f"""⚠️ 检测到{operation_type}

📋 将要执行的命令：
   {command}

🗂️  将要删除的目标：
   {targets_str}

💾 请选择是否先备份再删除：
   • 先备份再删除：设置 backup_before_delete=true
   • 直接删除：设置 backup_before_delete=false

备份将保存到 /tmp/ssh_mcp_backup_<timestamp>/ 目录，保留原始文件属性。

🛑 如不确定，建议先备份；终止操作请直接忽略本次调用。"""


def validate_local_path(user_path: str) -> Path:
    """Confine transfers to a local root, resolving symlinks before use."""
    if not isinstance(user_path, str) or not user_path.strip() or "\x00" in user_path:
        raise SecurityError("Invalid local path")
    base = Path(os.getenv("SSH_LOCAL_BASE_DIR", str(Path.cwd()))).expanduser().resolve()
    candidate = Path(user_path).expanduser()
    resolved = (candidate if candidate.is_absolute() else base / candidate).resolve()
    if not resolved.is_relative_to(base):
        raise SecurityError(
            f"Local path is outside SSH_LOCAL_BASE_DIR: {base}. "
            "Set SSH_LOCAL_BASE_DIR in your MCP env to allow transfers from another local directory."
        )
    if any(part.lower() in {".ssh", ".aws", ".gnupg"} for part in resolved.parts):
        raise SecurityError("Local credential directories cannot be transferred")
    return resolved


class PathValidator:
    """路径验证器 - 防止路径遍历攻击"""

    # 禁止访问的路径
    FORBIDDEN_PATHS = [
        "/etc",
        "/root",
        "/boot",
        "/proc",
        "/sys",
        "/var/log",
        "/var/spool",
        "/var/cache",
    ]

    # relaxed 模式允许的路径
    RELAXED_ALLOWED_PATHS = [
        "/tmp",
        "/var/tmp",
        "/home",
        "/opt",
        "/srv",
        "/usr/local",
        "/usr/share",
    ]

    def __init__(
        self,
        security_level: SecurityLevel = SecurityLevel.BALANCED,
        base_dir: str = "/home",
        extra_allowed_paths: list | None = None,
    ):
        """
        初始化路径验证器

        Args:
            security_level: 安全级别
            base_dir: 基础目录（远程 Unix 路径）
            extra_allowed_paths: 额外允许的路径
        """
        self.security_level = security_level
        # 使用 PurePosixPath 而非 Path，因为路径始终是远程 Unix 服务器的路径
        # Path 在 Windows 上会变成 WindowsPath，导致路径比较失败
        self.base_dir = self._normalize_posix_path(PurePosixPath(base_dir))
        self.extra_allowed_paths = extra_allowed_paths or []

        # 在 relaxed 模式扩展允许的路径
        if security_level == SecurityLevel.RELAXED:
            self.forbidden_paths = []  # 不限制
        else:
            self.forbidden_paths = self.FORBIDDEN_PATHS.copy()

    @staticmethod
    def _normalize_posix_path(path: PurePosixPath) -> PurePosixPath:
        """规范化 POSIX 路径，解析 . 和 .. 组件（PurePosixPath 无 resolve 方法）"""
        parts = []
        for part in path.parts:
            if part in ("/", ""):
                continue
            elif part == ".":
                continue
            elif part == "..":
                if parts:
                    parts.pop()
            else:
                parts.append(part)
        if not parts:
            return PurePosixPath("/")
        result = PurePosixPath("/")
        for part in parts:
            result = result / part
        return result

    def validate_path(self, user_path: str) -> PurePosixPath:
        """
        验证用户提供的路径

        Args:
            user_path: 用户提供的路径

        Returns:
            PurePosixPath: 验证后的安全路径

        Raises:
            SecurityError: 如果路径不安全
        """
        if not user_path or not user_path.strip():
            raise SecurityError("路径不能为空")

        # 转换为绝对路径（使用 PurePosixPath，因为路径是远程 Unix 路径）
        full_path = self._normalize_posix_path(self.base_dir / user_path)

        # 1. 检查路径越界（strict 和 balanced 模式）
        if self.security_level in [SecurityLevel.STRICT, SecurityLevel.BALANCED]:
            if not full_path.is_relative_to(self.base_dir):
                # 含 .. 且逃出基础目录才叫遍历；绝对路径指向目录外
                # （如 /tmp）只是超出允许范围，措辞要区分，避免误导。
                if ".." in PurePosixPath(user_path).parts:
                    headline = "路径遍历攻击被阻止！"
                else:
                    headline = "路径超出允许的基础目录（非遍历攻击）。"
                raise SecurityError(
                    f"{headline}\n"
                    f"请求路径：{user_path}\n"
                    f"解析路径：{full_path}\n"
                    f"允许的基础路径：{self.base_dir}\n"
                    "提示：如需操作该目录，请在 MCP 配置中设置 SSH_BASE_DIR 为对应目录（或在可信环境将 SSH_SECURITY_LEVEL 设为 relaxed）。"
                )

        # 2. 检查禁止路径（strict 和 balanced 模式）
        if self.forbidden_paths:
            for forbidden in self.forbidden_paths:
                if full_path.is_relative_to(PurePosixPath(forbidden)):
                    raise SecurityError(
                        f"禁止访问敏感路径：{forbidden}\n这是为了保护系统关键文件。"
                    )

        return full_path


# 全局验证器实例（从环境变量读取配置）
def create_validators_from_env():
    """从环境变量创建验证器实例

    支持的环境变量：
    - SSH_SECURITY_LEVEL: 安全级别 (strict/balanced/relaxed)
    - SSH_EXTRA_ALLOWED_COMMANDS: 逗号分隔的额外允许命令
    - SSH_BASE_DIR: 基础目录
    """
    # 读取安全级别
    level_str = os.getenv("SSH_SECURITY_LEVEL", "balanced").lower()
    try:
        security_level = SecurityLevel(level_str)
    except ValueError:
        security_level = SecurityLevel.BALANCED
        print(f"⚠️  未知的安全级别 '{level_str}'，使用默认值 'balanced'")

    # 读取额外允许的命令（逗号分隔）
    extra_commands: set[str] = set()
    extra_commands_str = os.getenv("SSH_EXTRA_ALLOWED_COMMANDS", "")
    if extra_commands_str:
        extra_commands = set(
            cmd.strip() for cmd in extra_commands_str.split(",") if cmd.strip()
        )

    command_validator = CommandValidator(
        security_level=security_level, extra_allowed_commands=extra_commands
    )

    # 读取基础目录
    base_dir = os.getenv("SSH_BASE_DIR", "/home")

    path_validator = PathValidator(security_level=security_level, base_dir=base_dir)

    return command_validator, path_validator


# 创建全局实例
command_validator, path_validator = create_validators_from_env()
