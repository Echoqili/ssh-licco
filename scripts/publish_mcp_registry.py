"""
自动发布到 MCP Registry 的脚本
用于 GitHub Actions 自动化

参考官方文档:
  https://modelcontextprotocol.io/tools/registry/publishing/
  https://raw.githubusercontent.com/modelcontextprotocol/registry/refs/heads/main/docs/reference/server-json/generic-server-json.md
"""

import requests
import os
import json
import re

# 配置
PYPI_PACKAGE_NAME = "ssh-licco"
SERVER_NAME = "io.github.Echoqili/ssh-licco"
GITHUB_TOKEN = os.getenv('GITHUB_TOKEN', '')
GITHUB_REPOSITORY = os.getenv('GITHUB_REPOSITORY', 'Echoqili/ssh-licco')

REGISTRY_BASE_URL = "https://registry.modelcontextprotocol.io/v0.1"
SCHEMA_URL = "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json"

def get_version():
    """从 pyproject.toml 获取版本号"""
    with open('pyproject.toml', 'r', encoding='utf-8') as f:
        for line in f:
            if line.startswith('version = '):
                version = line.split('=')[1].strip().strip('"')
                return version
    return None

OIDC_AUDIENCES = ("https://registry.modelcontextprotocol.io", "mcp-registry")


def _fetch_github_oidc_token(audience: str = OIDC_AUDIENCES[0]):
    """在 GitHub Actions 环境中获取指定 audience 的 OIDC Token。"""
    req_url = os.getenv("ACTIONS_ID_TOKEN_REQUEST_URL", "")
    req_token = os.getenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "")
    if not req_url or not req_token:
        return None
    sep = "&" if "?" in req_url else "?"
    url = f"{req_url}{sep}audience={audience}"
    try:
        response = requests.get(
            url,
            headers={"Authorization": f"Bearer {req_token}"},
            timeout=30,
        )
        if response.status_code == 200:
            return response.json().get("value")
        print(f"[ERROR] 获取 GitHub OIDC Token 失败: HTTP {response.status_code}")
        return None
    except Exception as e:
        print(f"[ERROR] 获取 GitHub OIDC Token 异常: {type(e).__name__}")
        return None


def _exchange_auth_token(auth_url: str, payload: dict):
    """向 MCP Registry 认证接口换取 registry_token（不输出敏感响应体）。"""
    try:
        response = requests.post(
            auth_url,
            json=payload,
            timeout=30,
        )
        print(f"[DEBUG] 登录 API 响应: status={response.status_code}")
        if response.status_code == 200:
            data = response.json()
            token = data.get("registry_token") or data.get("access_token")
            print(f"[DEBUG] 解析到 registry_token: {'有值' if token else 'None'}")
            if token:
                print("[OK] 登录成功！")
                return token
            print("[ERROR] 登录响应没有有效 token，停止发布")
            return None
        print(f"[ERROR] 登录 API 返回非 200: {response.status_code}")
        return None
    except Exception as e:
        print(f"[ERROR] 登录请求异常: {type(e).__name__}")
        return None


def login_registry():
    """登录 MCP Registry（GitHub Actions 优先使用 OIDC，本地回退到 GITHUB_TOKEN）。"""
    print("[DEBUG] 开始登录 MCP Registry...")

    if os.getenv("ACTIONS_ID_TOKEN_REQUEST_URL") and os.getenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN"):
        auth_url = f"{REGISTRY_BASE_URL}/auth/github-oidc"
        for audience in OIDC_AUDIENCES:
            oidc_token = _fetch_github_oidc_token(audience=audience)
            if not oidc_token:
                continue
            print(f"[DEBUG] 使用 GitHub OIDC 认证 (audience={audience})...")
            token = _exchange_auth_token(auth_url, {"oidc_token": oidc_token})
            if token:
                return token
        return None

    token_env = GITHUB_TOKEN or os.getenv("GITHUB_TOKEN", "")
    if not token_env:
        print("[ERROR] 未配置 GitHub OIDC 且 GITHUB_TOKEN 环境变量为空！")
        return None
    print("[DEBUG] 使用 GitHub Token 认证...")
    return _exchange_auth_token(
        f"{REGISTRY_BASE_URL}/auth/github-at",
        {"github_token": token_env},
    )

def build_publish_data(version):
    """
    按照 MCP Registry 官方规范构建发布数据
    
    参考: https://raw.githubusercontent.com/modelcontextprotocol/registry/refs/heads/main/docs/reference/server-json/generic-server-json.md
    """
    publish_data = {
        "$schema": SCHEMA_URL,
        "name": SERVER_NAME,
        "description": "SSH Model Context Protocol Server - Enable SSH functionality for AI models",
        "title": "SSH LICCO MCP Server",
        "version": version,
        "repository": {
            "url": f"https://github.com/{GITHUB_REPOSITORY}.git",
            "source": "github"
        },
        "packages": [
            {
                "registryType": "pypi",
                "registryBaseUrl": "https://pypi.org",
                "identifier": PYPI_PACKAGE_NAME,
                "version": version,
                "runtimeHint": "python",
                "transport": {
                    "type": "stdio"
                },
                "environmentVariables": [
                    {
                        "name": "SSH_HOST",
                        "description": "SSH server hostname or IP address",
                        "isRequired": True,
                    },
                    {
                        "name": "SSH_USER",
                        "description": "SSH username for authentication",
                        "isRequired": True,
                    },
                    {
                        "name": "SSH_PASSWORD",
                        "description": "SSH password for authentication",
                        "isRequired": False,
                        "isSecret": True
                    },
                    {
                        "name": "SSH_PORT",
                        "description": "SSH port number",
                        "isRequired": False,
                        "default": "22"
                    }
                ]
            }
        ],
    }
    
    return publish_data

def publish_to_registry(access_token):
    """发布到 MCP Registry"""
    version = get_version()
    if not version or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        print("[ERROR] 无有效发布版本，停止发布")
        return False
    
    print(f"[DEBUG] 准备发布 {SERVER_NAME} v{version}")
    
    publish_data = build_publish_data(version)
    
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json"
    }
    
    print(f"[DEBUG] 发送发布请求到 {REGISTRY_BASE_URL}/publish")
    print(f"[DEBUG] $schema: {publish_data['$schema']}")
    print(f"[DEBUG] 请求数据大小: {len(json.dumps(publish_data))} bytes")
    
    try:
        response = requests.post(
            f"{REGISTRY_BASE_URL}/publish",
            json=publish_data,
            headers=headers,
            timeout=120
        )
        
        print(f"[DEBUG] 发布 API 响应: status={response.status_code}")
        
        if response.status_code == 200:
            print(f"[OK] 发布成功！")
            print(f"     查看：https://registry.modelcontextprotocol.io/servers/{SERVER_NAME}")
            return True
        else:
            print(f"[ERROR] 发布失败: HTTP {response.status_code}")
            return False
            
    except Exception as e:
        print(f"[ERROR] 发布请求异常: {type(e).__name__}")
        return False

def main():
    print("=" * 60)
    print("MCP Registry 自动发布")
    print("=" * 60)
    
    access_token = login_registry()
    if not access_token:
        print("=" * 60)
        print("[FAIL] 发布终止 - 登录失败或无有效 token")
        exit(1)
    
    success = publish_to_registry(access_token)
    
    print("=" * 60)
    if success:
        print("[SUCCESS] 全部完成！")
        exit(0)
    else:
        print("[FAIL] 发布失败")
        exit(1)

if __name__ == "__main__":
    main()
