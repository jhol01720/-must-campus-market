#!/usr/bin/env python3
"""用学校邮箱注册或验证码登录，再进入原生 MCM1 客户端。"""

import argparse
import getpass
import http.client
import ipaddress
import json
import os
import re
import sys
import warnings
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def post(gateway, path, form):
    url = urlsplit(gateway)
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
    ):
        raise ValueError("MCM_GATEWAY_URL 须为 HTTP(S) 网关地址")
    if url.scheme == "http" and url.hostname != "localhost":
        try:
            loopback = ipaddress.ip_address(url.hostname).is_loopback
        except ValueError:
            loopback = False
        if not loopback:
            raise ValueError("远程验证网关请使用 HTTPS，或通过本机端口转发连接")
    client_class = (
        http.client.HTTPSConnection
        if url.scheme == "https"
        else http.client.HTTPConnection
    )
    client = client_class(url.hostname, url.port, timeout=15)
    try:
        client.request(
            "POST",
            url.path.rstrip("/") + path,
            body=json.dumps(form).encode(),
            headers={"Content-Type": "application/json", "X-MCM-Client": "cli"},
        )
        response = client.getresponse()
        data = json.loads(response.read(16384))
        if response.status != 200:
            # Pydantic validation errors can include the submitted field, including credentials.
            detail = data.get("detail")
            raise ValueError(
                detail
                if isinstance(detail, str)
                else f"网关拒绝请求（HTTP {response.status}）"
            )
        return data
    finally:
        client.close()


def prompt(label, *, secret=False):
    if sys.stdin.isatty():
        if secret:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                return getpass.getpass(label)
        return input(label)
    # Avoid prefetching later native-client commands from a pipeline.
    print(label, end="", flush=True)
    with os.fdopen(sys.stdin.fileno(), "rb", buffering=0, closefd=False) as stream:
        line = stream.readline(512)
    if not line.endswith(b"\n"):
        raise ValueError("输入已结束或过长")
    return line.rstrip(b"\r\n").decode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "purpose", choices=("login", "register"), help="验证码登录或注册"
    )
    args = parser.parse_args()
    binary = ROOT / "bin/mcm-client"
    if not os.access(binary, os.X_OK):
        raise ValueError("请先在项目根目录运行 make client")
    gateway = os.getenv("MCM_GATEWAY_URL", "http://127.0.0.1:8000")
    host = os.getenv("MCM_C_HOST", "127.0.0.1")
    if host.lower() == "localhost":
        host = "127.0.0.1"
    try:
        address = ipaddress.IPv4Address(host)
    except ipaddress.AddressValueError:
        address = None
    if address is None or not address.is_loopback:
        raise ValueError(
            "原生 TCP 票据须经本机 IPv4 回环地址传送；远程服务请使用 SSH 端口转发"
        )
    port = os.getenv("MCM_C_PORT", "24030")
    email = prompt("学生邮箱：").strip()
    name = prompt("站内昵称：").strip() if args.purpose != "login" else ""
    challenge = post(
        gateway,
        "/api/auth/challenges",
        {"email": email, "username": name, "purpose": args.purpose},
    )
    form = {
        "challenge_id": challenge["challenge_id"],
        "purpose": args.purpose,
        "code": prompt("邮箱验证码：", secret=True),
    }
    if args.purpose == "register":
        form["password"] = prompt("集市密码（8–128 个字符）：", secret=True)
        if form["password"] != prompt("确认密码：", secret=True):
            raise ValueError("两次密码不一致")
    result = post(gateway, "/api/auth/cli-ticket", form)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,15}", result["username"]) or not re.fullmatch(
        r"[0-9a-f]{30}", result["ticket"]
    ):
        raise ValueError("网关返回的登录凭据无效")
    fields = result["username"].encode().ljust(16, b"\0") + result[
        "ticket"
    ].encode().ljust(32, b"\0")
    reader, writer = os.pipe()
    try:
        with os.fdopen(writer, "wb") as stream:
            stream.write(fields)
        os.set_inheritable(reader, True)
        os.execv(binary, [str(binary), "--ticket-fd", str(reader), host, port])
    finally:
        os.close(reader)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except getpass.GetPassWarning:
        sys.exit("终端无法隐藏输入，请在可关闭回显的终端重试")
    except (EOFError, OSError, http.client.HTTPException):
        sys.exit("无法完成认证，请检查服务地址、端口及终端连接")
    except (KeyError, json.JSONDecodeError):
        sys.exit("验证网关返回了无法读取的响应")
    except ValueError as exc:
        sys.exit(str(exc))
