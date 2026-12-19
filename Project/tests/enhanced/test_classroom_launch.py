"""Run both launch profiles in a disposable copy. No credentials or user databases."""

from contextlib import contextmanager
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]


def copy_demo(root):
    for folder in ("gateway", "scripts", "include"):
        shutil.copytree(
            ROOT / folder,
            root / folder,
            ignore=shutil.ignore_patterns(".env*", "__pycache__"),
        )
    for path in (
        "bin/mcm-server",
        "web/dist/index.html",
        "tests/enhanced/fixtures/book.jpg",
        "tests/enhanced/fixtures/mug.jpg",
        "tests/enhanced/fixtures/lamp.jpg",
    ):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if path == "web/dist/index.html" and not (ROOT / path).exists():
            target.touch()
        else:
            shutil.copy2(ROOT / path, target)


@contextmanager
def launch(root, *args, vision=False):
    with socket.socket() as a, socket.socket() as b:
        for sock in (a, b):
            sock.bind(("127.0.0.1", 0))
        port, tcp = a.getsockname()[1], b.getsockname()[1]
    with subprocess.Popen(
        [
            sys.executable,
            "-u",
            "scripts/run_web_demo.py",
            *([] if vision else ["--no-ai"]),
            "--port",
            str(port),
            "--tcp-port",
            str(tcp),
            *args,
        ],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as proc:
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}/api/",
                headers={"x-mcm-client": "web"},
                trust_env=False,
            ) as api:
                end = time.monotonic() + 60  # includes fresh classroom provisioning
                while time.monotonic() < end:
                    if proc.poll() is not None:
                        pytest.fail(proc.stdout.read())
                    try:
                        if api.get("health").is_success:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.1)
                else:
                    pytest.fail("local gateway startup timed out")
                yield api
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=10)


def sign_in(api, letter="A", password="Campus2026!"):
    response = api.post(
        "auth/password",
        json={"email": f"test.stu{letter}@student.must.edu.mo", "password": password},
    )
    assert response.is_success, response.text
    assert response.json()["username"] == f"stu{letter}"
    assert "mcm_test_session" in api.cookies and "mcm_session" not in api.cookies


def test_both_launchers_seeding_persistence_and_reversible_reset(tmp_path):
    copy_demo(tmp_path)
    with launch(tmp_path) as real:
        assert not real.get("health").json().get("test_mode")
        assert real.get("classroom/photos/lamp").status_code == 404
        assert (
            real.post(
                "auth/challenges",
                json={"purpose": "login", "email": "test.stuA@student.must.edu.mo"},
            ).status_code
            == 422
        )
        with launch(tmp_path, "--test-mode") as demo:
            assert demo.get("health").json()["test_mode"]
            admin = "test.stuZ@student.must.edu.mo"
            proof = demo.post(
                "auth/challenges", json={"email": admin, "purpose": "staff"}
            )
            assert proof.is_success
            auth = demo.post(
                "auth/verify",
                json={
                    "challenge_id": proof.json()["challenge_id"],
                    "purpose": "staff",
                    "code": proof.json()["test_code"],
                },
            )
            assert auth.json()["can_review"] and demo.get("support/cases").is_success
            assert demo.post("logout").is_success
            assert (
                demo.post(
                    "auth/password", json={"email": admin, "password": "Campus2026!"}
                ).status_code
                != 200
            )
            for name in "ABCDE":
                sign_in(demo, name)
                products = demo.get("catalog").json()["items"]
                assert len(products) == 3
                if name == "A":
                    assert demo.get("classroom/photos/other").status_code == 404
                    samples = {"课程教材": "book", "宿舍阅读灯": "lamp", "陶瓷咖啡杯": "mug"}
                    for item in products:
                        sample = samples[item["title"]]
                        photo = demo.get("classroom/photos/" + sample)
                        assert photo.content == (ROOT / f"tests/enhanced/fixtures/{sample}.jpg").read_bytes()
                        assert photo.content != b"" and photo.headers["content-type"] == "image/jpeg"
                        check = demo.get(f'media/{item["images"][0]}/checks').json()
                        assert check["classroom_photo"] and check["declaration"] == "illustration"
                assert demo.get("support/cases").status_code == 403
                if name == "A":
                    assert demo.post(
                        "auth/change-password",
                        json={
                            "current_password": "Campus2026!",
                            "password": "TestChanged1",
                        },
                    ).is_success
                assert demo.post("logout").is_success
            assert (
                demo.post(
                    "auth/challenges",
                    json={"purpose": "login", "email": "real@student.must.edu.mo"},
                ).status_code
                == 422
            )
            proof = demo.post(
                "auth/challenges",
                json={
                    "purpose": "register",
                    "email": "test.stuF@student.must.edu.mo",
                    "username": "stuF",
                },
            ).json()
            assert len(proof["test_code"]) == 6
            assert demo.post(
                "auth/verify",
                json={
                    "challenge_id": proof["challenge_id"],
                    "purpose": "register",
                    "code": proof["test_code"],
                    "password": "Another123",
                },
            ).is_success
        with launch(tmp_path, "--test-mode") as demo:
            sign_in(demo, password="TestChanged1")
            assert len(demo.get("catalog").json()["items"]) == 3
        with launch(tmp_path, "--test-mode", "--reset-test") as demo:
            sign_in(demo)
            assert len(demo.get("catalog").json()["items"]) == 3
        assert real.get("health").is_success
        assert (
            len(
                list(
                    (tmp_path / "data/runtime").glob(
                        "classroom-backup-*/campus.sqlite3"
                    )
                )
            )
            == 1
        )


def test_wait_for_current_market_startup(tmp_path, monkeypatch):
    from scripts import run_web_demo
    from unittest.mock import Mock

    log = tmp_path / "c-server.log"
    ready = b"MCM server listening on 127.0.0.1:24031\n"
    log.write_bytes(ready)
    offset = log.stat().st_size
    server = Mock()
    server.poll.return_value = None
    output = iter([b"MCM server listening on 127.0.0.1:24032\n", ready[:8], ready[8:]])

    def advance(_delay):
        with log.open("ab") as writer:
            writer.write(next(output))

    monkeypatch.setattr(run_web_demo.time, "sleep", advance)
    run_web_demo.wait_for_market(server, log, offset, 24031)
    assert server.poll.call_count == 4
    server.poll.return_value = 1
    with pytest.raises(RuntimeError, match="交易服务启动失败"):
        run_web_demo.wait_for_market(server, log, offset, 24031)
