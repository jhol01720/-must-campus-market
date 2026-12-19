"""Local delivery settings for student verification and case notifications."""

import json
import os
import tempfile
import argparse
from getpass import getpass
from pathlib import Path


LOCAL_FILE = Path(__file__).with_name(".env.smtp.json")
KEYS = {"HOST", "FROM", "USER", "PASSWORD", "PORT", "STARTTLS"}


def local_settings():
    try:
        raw = json.loads(LOCAL_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(raw, dict) or any(
        k not in KEYS or not isinstance(v, str) for k, v in raw.items()
    ):
        raise ValueError("发信配置格式错误")
    return raw


def settings():
    # Never combine credentials from one profile with another profile's host.
    env = {
        k: os.environ["MCM_SMTP_" + k] for k in KEYS if "MCM_SMTP_" + k in os.environ
    }
    return env or local_settings()


def configure_password():
    profile = local_settings()
    if not all(profile.get(k) for k in ("HOST", "FROM", "USER")):
        raise SystemExit("请先在本机发信配置中填写 HOST、FROM 和 USER。")
    print(f"发件邮箱 {profile['FROM']}  ·  服务器 {profile['HOST']}")
    password = getpass("粘贴 SMTP 授权码后按回车（输入时不显示字符）：").strip()
    if not password:
        raise SystemExit("未保存。")
    profile["PASSWORD"] = password
    _save(profile)


def setup():
    current = local_settings()
    if any("MCM_SMTP_" + k in os.environ for k in KEYS):
        raise SystemExit(
            "当前使用环境变量配置发信。请先移除 MCM_SMTP_ 开头的环境变量再配置。"
        )
    print("请使用自己的发件邮箱。仅保存在本机，请勿分享配置文件。按 Ctrl+C 取消。")

    def field(label, default=""):
        value = (
            input(f"{label}　" + (f"[{default}] " if default else "")).strip()
            or default
        )
        if not value or any(c.isspace() for c in value):
            raise SystemExit("填写不完整，原配置保持不变。")
        return value

    host = field("SMTP 服务器", current.get("HOST"))
    sender = field("发件邮箱", current.get("FROM"))
    if (
        sender.count("@") != 1
        or not all(sender.split("@"))
        or "://" in host
        or "/" in host
    ):
        raise SystemExit("请检查服务器地址和发件邮箱，原配置保持不变。")
    username = field(
        "登录账号",
        current.get("USER")
        if sender == current.get("FROM") and current.get("USER")
        else sender,
    )
    port = field("端口，465 使用 SSL，587 使用 STARTTLS", current.get("PORT") or "465")
    if port not in {"465", "587"}:
        raise SystemExit("请选择 465 或 587。其他端口请使用环境变量。")
    password = getpass("SMTP 授权码（输入不显示，直接回车取消）　").strip()
    if not password:
        raise SystemExit("未保存。")
    _save(
        dict(
            HOST=host,
            FROM=sender,
            USER=username,
            PORT=port,
            STARTTLS="1" if port == "587" else "0",
            PASSWORD=password,
        )
    )


def _save(profile):
    out = tempfile.NamedTemporaryFile(
        "w", dir=LOCAL_FILE.parent, encoding="utf-8", delete=False
    )
    tmp = Path(out.name)
    try:
        with out:
            json.dump(profile, out, ensure_ascii=False, indent=2)
            out.write("\n")
        os.replace(tmp, LOCAL_FILE)
    finally:
        tmp.unlink(missing_ok=True)
    print("授权码已保存。校园集市下次发信时会读取。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--setup", action="store_true")
    try:
        if parser.parse_args().setup:
            setup()
        else:
            configure_password()
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("已取消。") from None
