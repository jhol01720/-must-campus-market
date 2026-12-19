"""Shared launcher actions. No external email, model pulls or browser activity during checks."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from urllib.request import build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / ".tools"
sys.path.insert(0, str(ROOT))


def should_rebuild(root=ROOT):
    """An unpacker can rewrite every timestamp. Prefer the delivery manifest."""
    dist = root / "web/dist/index.html"
    if not dist.is_file():
        return True
    source = root / "web"
    tracked = [
        p
        for folder in ("src", "public")
        for p in (source / folder).rglob("*")
        if p.is_file()
    ]
    tracked += [
        source / "index.html",
        source / "package-lock.json",
        source / "package.json",
    ]
    manifest = root / "SHA256SUMS.txt"
    if not manifest.exists():
        return any(p.stat().st_mtime_ns > dist.stat().st_mtime_ns for p in tracked)
    hashes = {
        row[66:]: row[:64] for row in manifest.read_text(encoding="utf-8").splitlines()
    }
    names = {str(p.relative_to(root)) for p in tracked}
    if not names.issuperset(
        n for n in hashes if n.startswith(("web/src/", "web/public/"))
    ):
        return True
    for path in tracked:
        with path.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != hashes.get(
                str(path.relative_to(root))
            ):
                # After a developer rebuild prefer normal source timestamps.
                return hashes.get("web/dist/index.html") == hashlib.sha256(
                    dist.read_bytes()
                ).hexdigest() or any(
                    p.stat().st_mtime_ns > dist.stat().st_mtime_ns for p in tracked
                )
    return False


def checked_tool(path):
    if not path:
        return False
    try:
        r = subprocess.run(
            [path, "--version"], timeout=12, capture_output=True, text=True
        )
        return r.returncode == 0 and r.stdout.strip() == "c2patool 0.27.23"
    except (OSError, subprocess.TimeoutExpired):
        return False


def features():
    runner = os.getenv("MCM_OLLAMA_BIN") or next(
        (
            str(path)
            for path in (TOOLS / "ollama/ollama", TOOLS / "ollama/bin/ollama")
            if os.access(path, os.X_OK)
        ),
        shutil.which("ollama"),
    )
    installed = (
        TOOLS / "models/manifests/registry.ollama.ai/library/qwen3-vl/2b-instruct"
    ).is_file()
    detector = Path(os.environ.get("MCM_DETECTION_MODEL_DIR", TOOLS / "detector"))
    python = os.environ.get("MCM_DETECTION_PYTHON", TOOLS / "detector/bin/python")
    from gateway.media_detection import FILES
    from gateway.smtp_config import settings

    try:
        smtp = settings()
        mail = bool(
            smtp.get("HOST")
            and smtp.get("FROM")
            and (not smtp.get("USER") or smtp.get("PASSWORD"))
        )
    except (ValueError, OSError):
        mail = False
    local = TOOLS / "c2patool/c2patool"
    binary = os.getenv("MCM_C2PATOOL") or (
        str(local) if local.is_file() else shutil.which("c2patool")
    )
    return {
        "看图生成名称和简介": bool(runner and os.access(runner, os.X_OK) and installed),
        "图片和视频核查": os.access(python, os.X_OK)
        and all((detector / f).is_file() for f in FILES),
        "原件凭证验证": checked_tool(binary),
    }, mail


def status(full=False):
    flags, mail = features()
    if full:
        print(
            f"系统　{platform.system()} {platform.machine()}　Python {platform.python_version()}"
        )
        print("安装目录　" + str(ROOT))
        print("发信邮箱　" + ("已配置，未发送邮件" if mail else "未配置，可在菜单选 4"))
    for name, ready in flags.items():
        print(f"{name}　" + ("已找到本地组件" if ready else "未就绪，请在菜单选 3"))
    if full:
        for name in ("mcm-server", "mcm-client", "mcm-udp-listener"):
            if not os.access(ROOT / "bin" / name, os.X_OK):
                raise SystemExit(f"缺少 {name}")
        subprocess.run([sys.executable, "-m", "pip", "check"], check=True)
        print("网站与本机交易程序已准备好。")
        if flags["图片和视频核查"]:
            verify_detector()
    return mail


def verify_detector():
    python = os.getenv("MCM_DETECTION_PYTHON") or TOOLS / "detector/bin/python"
    subprocess.run([python, "-c", "import cv2"], cwd=ROOT, check=True)
    subprocess.run(
        [
            python,
            "-c",
            "import torch, torchvision, av; from gateway.media_detection import load_predictor; load_predictor()",
        ],
        cwd=ROOT,
        check=True,
    )
    print("检测模型已通过文件校验并成功载入。")


def install_ai():
    jobs = [
        ("原件凭证验证", [sys.executable, "scripts/install_c2patool.py"]),
        ("图片和视频核查", ["/bin/sh", "scripts/setup_media_detection.sh"]),
        ("看图生成名称和简介", [sys.executable, "scripts/setup_local_vision.py"]),
    ]
    failed = []
    for label, command in jobs:
        print(f"\n正在准备{label}…", flush=True)
        try:
            subprocess.run(command, cwd=ROOT, check=True)
            if label == "图片和视频核查":
                verify_detector()
        except (OSError, subprocess.CalledProcessError) as exc:
            print(f"{label}准备失败，请查看上方提示。{exc}", file=sys.stderr)
            failed.append(label)
    if failed:
        raise SystemExit("以下项目尚未完成，请修复后重新选择 3　" + "、".join(failed))
    print("本地识图、图片视频核查和凭证工具已准备好。请重新启动集市。")


def open_browser(port):
    url = f"http://127.0.0.1:{port}/"
    if os.getenv("MCM_OPEN_BROWSER", "1") != "1":
        return
    if sys.platform == "darwin":
        cmd = ["/usr/bin/open", url]
    elif os.getenv("MCM_WINDOWS_HOST") or "microsoft" in platform.release().lower():
        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            f"Start-Process '{url}'",
        ]
    else:
        cmd = ["xdg-open", url]
    try:
        if (
            subprocess.run(
                cmd, timeout=8, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            ).returncode
            == 0
        ):
            return
    except (OSError, subprocess.TimeoutExpired):
        pass
    print("请在浏览器打开 " + url)


def installation_id():
    # Health probes distinguish identical web builds with different databases.
    stamp = ROOT / "SHA256SUMS.txt"
    identity = os.fsencode(ROOT) + (stamp.read_bytes() if stamp.exists() else b"")
    return hashlib.sha256(identity).hexdigest()[:24]


def existing(port, test_mode):
    url = f"http://127.0.0.1:{port}/"
    local = build_opener(ProxyHandler({}))
    try:
        with local.open(url + "api/health", timeout=2) as response:
            health = json.loads(response.read(4096))
        if (
            isinstance(health, dict)
            and health.get("ok")
            and health.get("student_login")
            and health.get("test_mode") is test_mode
        ):
            if health.get("installation") != installation_id():
                raise SystemExit(
                    f"端口 {port} 已有其他目录的集市。请在旧窗口按 Ctrl+C，再打开本版。"
                )
            with local.open(url, timeout=2) as response:
                if response.read(65536) == (ROOT / "web/dist/index.html").read_bytes():
                    return True
            raise SystemExit(
                f"端口 {port} 正在运行另一版集市。请先停止旧版，以免误用旧数据。"
            )
    except (OSError, ValueError):
        pass
    return False


def main(action):
    if action == "rebuild":
        return 0 if should_rebuild() else 1
    if action == "ai":
        install_ai()
        return 0
    if action == "check":
        status(True)
        return 0
    if action not in {"classroom", "campus", "reset"}:
        raise SystemExit("请选择测试或正式环境。")
    test = action != "campus"
    port = int(os.getenv("MCM_WEB_PORT", 8001 if test else 8000))
    tcp = int(os.getenv("MCM_TCP_PORT", 24031 if test else 24030))
    if not (0 < port < 65536 and 0 < tcp < 65536 and port != tcp):
        raise SystemExit("请指定两个不同的有效端口。")
    if existing(port, test):
        if action == "reset":
            raise SystemExit("请先在测试窗口按 Ctrl+C 停止服务，再进行重置。")
        print(f"本机已有相同模式的集市在运行　http://127.0.0.1:{port}/")
        open_browser(port)
        return 0
    mail = status()
    if test:
        print("测试环境　选择 stuA 至 stuE。模拟验证码显示在页面上，不发送真实邮件。")
    else:
        print("正式环境　买卖账号仅限 @student.must.edu.mo 学生邮箱。老师验收请在启动菜单选 1。")
        if not mail:
            print("发信邮箱未配置。需要注册或收码时，请在菜单选择 4。")
    flags = ["--test-mode"] if test else []
    if action == "reset":
        flags.append("--reset-test")
    os.environ["MCM_INSTALLATION_ID"] = installation_id()
    os.execv(
        sys.executable,
        [
            sys.executable,
            "-u",
            "scripts/run_web_demo.py",
            *flags,
            "--port",
            str(port),
            "--tcp-port",
            str(tcp),
            "--open-browser",
        ],
    )


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
