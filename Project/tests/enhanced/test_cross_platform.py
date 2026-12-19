"""Release, environment and isolation tests, with local temporary files only."""

import hashlib
import json
import os
from pathlib import Path
import subprocess

import pytest

from gateway import smtp_config
from scripts import market_tools, market_download, setup_local_vision, wsl_workspace

ROOT = Path(__file__).resolve().parents[2]


def fake_zip(root):
    entries = [
        "scripts/start_market.sh",
        "scripts/run_web_demo.py",
        "web/dist/index.html",
        "web/src/中文.tsx",
        "web/index.html",
        "web/package.json",
        "web/package-lock.json",
        "gateway/.env.example",
        "Makefile",
    ]
    lines = []
    for name in entries:
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(name.encode())
        lines.append(hashlib.sha256(file.read_bytes()).hexdigest() + "  " + name)
    (root / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_native_copy_reopens_its_own_data_and_never_copies_secrets(tmp_path):
    root, native = tmp_path / "校 园", tmp_path / "linux"
    fake_zip(root)
    (root / ".env.smtp.json").write_text("secret")
    dest = wsl_workspace.prepare(root, native)
    assert not (dest / ".env.smtp.json").exists()
    assert os.access(dest / "scripts/start_market.sh", os.X_OK)
    private = dest / "my-db"
    private.write_bytes(b"local")
    assert wsl_workspace.prepare(root, native) == dest
    assert private.read_bytes() == b"local"
    assert not market_tools.should_rebuild(dest)
    (dest / "web/src/中文.tsx").write_bytes(b"new code")
    assert market_tools.should_rebuild(dest)


@pytest.mark.parametrize(
    "path",
    [
        "../unsafe",
        ".env.smtp.json",
        "data/runtime/secret",
        "/usr/bin/sh",
        ".tools/bin/app",
    ],
)
def test_windows_copy_rejects_foreign_paths(tmp_path, path):
    fake_zip(tmp_path)
    (tmp_path / "SHA256SUMS.txt").write_text("0" * 64 + "  " + path + "\n")
    with pytest.raises(ValueError):
        wsl_workspace.prepare(tmp_path, tmp_path / "native")


def test_windows_damaged_zip_leaves_no_partial_install(tmp_path):
    fake_zip(tmp_path)
    (tmp_path / "Makefile").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="Makefile"):
        wsl_workspace.prepare(tmp_path, tmp_path / "native")
    assert not list((tmp_path / "native").iterdir())


def test_launchers_share_code_and_use_native_line_endings():
    launchers = Path(os.environ.get("MCM_LAUNCHER_DIR", ROOT.parent))
    bat = (launchers / "Windows.bat").read_bytes()
    assert b"\n" not in bat.replace(b"\r\n", b"")
    assert b"--windows" in bat and b"Ubuntu-24.04" in bat
    assert b"start_market.sh" in bat and b"--unregister" not in bat
    for path in (
        launchers / "macOS.command",
        launchers / "Linux.sh",
        ROOT / "scripts/start_market.sh",
    ):
        assert b"\r" not in path.read_bytes()
        subprocess.run(["/bin/bash", "-n", path], check=True)


def test_vision_installer_uses_arch_specific_digests():
    assets = [
        setup_local_vision.asset("Linux", "x86_64"),
        setup_local_vision.asset("Linux", "aarch64"),
        setup_local_vision.asset("Darwin", "arm64"),
    ]
    assert len({setup_local_vision.ASSETS[name] for name in assets}) == 3
    with pytest.raises(SystemExit):
        setup_local_vision.asset("Linux", "unsupported")


def test_resume_does_not_fetch_or_execute_unknown_bytes(tmp_path, monkeypatch):
    file = tmp_path / "asset"
    expected = hashlib.sha256(b"good").hexdigest()
    monkeypatch.setattr(
        subprocess, "run", lambda *args, **kwargs: pytest.fail("network")
    )
    file.with_suffix(".part").write_bytes(b"good")
    market_download.download(file, expected, "https://example.invalid")
    assert file.read_bytes() == b"good"
    file.write_bytes(b"bad")
    with pytest.raises(SystemExit):
        market_download.download(file, expected, "https://example.invalid")


def test_setup_mail_private_cancellable_and_not_logged(tmp_path, monkeypatch, capsys):
    for key in smtp_config.KEYS:
        monkeypatch.delenv("MCM_SMTP_" + key, raising=False)
    path = tmp_path / "settings"
    monkeypatch.setattr(smtp_config, "LOCAL_FILE", path)
    values = iter(
        [
            "smtp.example.org",
            "user@example.org",
            "",
            "587",
            "changed.example.org",
            "",
            "",
            "465",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _: next(values))
    monkeypatch.setattr(smtp_config, "getpass", lambda _: "private-secret")
    smtp_config.setup()
    before = path.read_bytes()
    assert path.stat().st_mode & 0o077 == 0
    assert json.loads(before)["STARTTLS"] == "1"
    assert smtp_config.settings()["USER"] == "user@example.org"
    monkeypatch.setattr(smtp_config, "getpass", lambda _: "")
    with pytest.raises(SystemExit):
        smtp_config.setup()
    assert (
        "private-secret" not in capsys.readouterr().out and path.read_bytes() == before
    )


def test_reopening_cannot_mix_two_copies_with_identical_websites(tmp_path, monkeypatch):
    from io import BytesIO

    first = tmp_path / "first"
    second = tmp_path / "second"
    fake_zip(first)
    fake_zip(second)
    monkeypatch.setattr(market_tools, "ROOT", first)
    health = dict(
        ok=True,
        student_login=True,
        test_mode=True,
        installation=market_tools.installation_id(),
    )

    class Local:
        def open(self, url, timeout):
            if url.endswith("health"):
                return BytesIO(json.dumps(health).encode())
            return BytesIO((first / "web/dist/index.html").read_bytes())

    monkeypatch.setattr(market_tools, "build_opener", lambda _: Local())
    assert market_tools.existing(8001, True)
    assert not market_tools.existing(8001, False)
    monkeypatch.setattr(market_tools, "ROOT", second)
    with pytest.raises(SystemExit, match="其他目录"):
        market_tools.existing(8001, True)


def test_linux_fast_path_uses_same_qwen_files_in_isolated_mode(tmp_path, monkeypatch):
    from gateway import fast_vision

    monkeypatch.setattr(
        fast_vision, "__file__", str(tmp_path / "gateway/fast_vision.py")
    )
    monkeypatch.setattr(fast_vision.sys, "platform", "linux")
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:39125")
    monkeypatch.setenv("MCM_FAST_VISION", "1")
    monkeypatch.delenv("MCM_OLLAMA_BIN", raising=False)
    tools = tmp_path / ".tools"
    binary = tools / "ollama/lib/ollama/llama-server"
    binary.parent.mkdir(parents=True)
    binary.touch(mode=0o700)
    (tools / "models/blobs").mkdir(parents=True)
    for part in (fast_vision.MODEL, fast_vision.PROJECTOR):
        (tools / "models/blobs" / ("sha256-" + part)).touch()
    preview = fast_vision.LocalPreview.installed(
        "qwen3-vl:2b-instruct", "http://127.0.0.1:39125"
    )
    assert preview.binary == binary
    assert (
        fast_vision.LocalPreview.installed(
            "qwen3-vl:2b-instruct", "https://example.org"
        )
        is None
    )
