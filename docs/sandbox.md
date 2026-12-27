# 沙盒部署指南

三层沙盒，互补关系：L1 限制账号能做什么（服务端强制），L2 限制单条
命令的可见范围，L3 限制 MCP 进程本身。人工审批决定「这次做不做」，
沙盒决定「最多能做到什么程度」。

## L1 远程账号沙盒（推荐先做）

在每台目标机上以 root 执行一次（按实际 IP/目录修改）：

```bash
# 专用账号，无 sudo、无 docker 组
sudo useradd -m -s /bin/bash ssh-licco
sudo install -d -m 700 -o ssh-licco -g ssh-licco /home/ssh-licco/.ssh
# 把操作者的公钥写入 authorized_keys，并加来源限制：
echo 'restrict,from="203.0.113.10" ssh-ed25519 AAAA... operator' \
  | sudo tee /home/ssh-licco/.ssh/authorized_keys
sudo chown ssh-licco:ssh-licco /home/ssh-licco/.ssh/authorized_keys
sudo chmod 600 /home/ssh-licco/.ssh/authorized_keys
```

`/etc/ssh/sshd_config` 追加后 `sudo sshd -t && sudo systemctl reload sshd`：

```
Match User ssh-licco
    AllowTcpForwarding no
    X11Forwarding no
    PermitTunnel no
    MaxSessions 4
```

注意：关转发后 ssh-licco 的隧道功能不可用；确需隧道时改为
`AllowTcpForwarding local` 并接受相应风险。

确需 sudo 时，只放行具体命令（`sudo visudo -f /etc/sudoers.d/ssh-licco`）：

```
ssh-licco ALL=(root) NOPASSWD: /usr/bin/systemctl restart nginx, /usr/bin/systemctl status nginx
```

应用目录按需授权，例如 `sudo setfacl -R -m u:ssh-licco:rwX /srv/app`，
不要把账号加进 `docker` 组（等同 root）。

部署后用 MCP 自检：`ssh_process` 的 `action=sandbox_check`，
输出 0–100 分与整改建议（root 登录、无密码 sudo、特权组都会扣分）。

## L2 远程命令沙盒

操作者在 MCP env 设置：

```
SSH_SANDBOX_MODE=readonly   # 或 limited / off（默认）
SSH_SANDBOX_ENGINE=auto     # auto / bwrap / systemd-run
```

- `readonly`：命令在只读根文件系统 + 私有 /tmp + 无新权限下执行，
  适合巡检排查；
- `limited`：额外开放当前目录写权限，并（systemd-run 时）限制
  内存 1G、CPU 100%、进程数 256；
- 远程没有 bwrap/systemd-run 时直接报错退出，绝不裸跑；
- 与 sudo、后台任务互斥，同时开启会明确拒绝。

远程安装 bubblewrap：`sudo apt install bubblewrap`（Debian/Ubuntu）
或 `sudo dnf install bubblewrap`（RHEL 系）。

## L3 本地进程沙盒（可选部署形态）

见 `deploy/docker-compose.sandbox.yml`：只读根文件系统、仅挂载配置
与审计目录、单把密钥文件只读挂载。按注释改路径与目标主机后
`docker compose -f deploy/docker-compose.sandbox.yml up`，
MCP 客户端改为连接该容器暴露的 stdio/端口方式以部署为准。
