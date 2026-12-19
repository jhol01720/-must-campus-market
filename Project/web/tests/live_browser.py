"""Run the browser against the live C server, gateway and a disposable local mailbox."""
from pathlib import Path
import argparse
from datetime import datetime
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time

import uvicorn

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]


def run():
    parser = argparse.ArgumentParser(description="在隔离校园库运行真实浏览器场景")
    parser.add_argument("--move-out", action="store_true", help="运行出清交易三账号演示，并重建前端")
    parser.add_argument("--evidence", action="store_true", help="运行两宗独立争议的演示")
    parser.add_argument("--media-checks", action="store_true", help="运行四段媒体核查演示")
    parser.add_argument("--headed", action="store_true", help="显示浏览器窗口")
    parser.add_argument("--evidence-dir", type=Path, help="为此次演示保存截图与观察记录的新目录")
    args = parser.parse_args()
    if args.headed:
        os.environ["MCM_BROWSER_HEADED"] = "1"
    if args.move_out or args.evidence or args.media_checks:
        os.environ["MCM_BROWSER_SCENARIO"] = "media-checks" if args.media_checks else "evidence" if args.evidence else "move-out"
        subprocess.run(["npm", "--prefix", "web", "run", "build"], cwd=ROOT, check=True)
    subprocess.run(["make", "bin/mcm-server"], cwd=ROOT, check=True)
    with tempfile.TemporaryDirectory(prefix="mcm-browser-live-") as temporary:
        directory = Path(temporary)
        database = directory / "campus.sqlite3"
        # Importing gateway.app constructs its module-level ASGI application.
        # Keep that application inside the rehearsal's disposable workspace too.
        os.environ["MCM_CAMPUS_DB"] = str(directory / "import-default.sqlite3")
        os.environ["MCM_MEDIA_DIR"] = str(directory / "import-default-media")
        from gateway.app import create_app
        from gateway.identity import StudentIdentity
        from transaction_support import Server

        if os.environ.get("MCM_BROWSER_SCENARIO") == "move-out":
            clock = directory / "move-clock"
            clock.write_text(str(int(datetime.fromisoformat("2030-06-02T13:00+08:00").timestamp())))
            os.environ["MCM_MOVE_CLOCK_FILE"] = str(clock)
            evidence = args.evidence_dir or ROOT / "tests/results/local/move-out" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            evidence.mkdir(parents=True)
            os.environ["MCM_MOVE_EVIDENCE"] = str(evidence)
            print(f"本轮现场记录 {evidence}", flush=True)

        if os.environ.get("MCM_BROWSER_SCENARIO") == "rental":
            clock = directory / "rental-clock"
            clock.write_text(str(int(datetime.fromisoformat("2030-06-02T13:00+08:00").timestamp())))
            os.environ["MCM_RENTAL_CLOCK_FILE"] = str(clock)
            evidence = args.evidence_dir or ROOT / "tests/results/local/rental" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            evidence.mkdir(parents=True, exist_ok=True)
            os.environ["MCM_RENTAL_EVIDENCE"] = str(evidence.resolve())

        os.environ["MCM_CASE_STAFF_IDS"] = "" if os.environ.get("MCM_BROWSER_SCENARIO") in ("move-out","media-checks","media","student-trades","wanted","resale") else "24"
        if os.environ.get("MCM_BROWSER_SCENARIO") == "rental":
            os.environ["MCM_CASE_STAFF_IDS"] = "25"
        if os.environ.get("MCM_BROWSER_SCENARIO") == "dispute-and-pickup":
            os.environ["MCM_CASE_STAFF_IDS"] = "25"
        if args.evidence:
            evidence = args.evidence_dir or ROOT / "tests/results/local/evidence" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            evidence.mkdir(parents=True)
            os.environ["MCM_CASE_EVIDENCE"] = str(evidence)
            print(f"争议处理记录 {evidence}", flush=True)

        if args.media_checks:
            evidence = args.evidence_dir or ROOT / "tests/results/media/browser" / datetime.now().strftime("%Y%m%d-%H%M%S")
            evidence.mkdir(parents=True)
            os.environ["MCM_CHECK_EVIDENCE"] = str(evidence)
            # The browser can disable this local launcher for one controlled failure.
            # Recovery runs the real pinned model in its own environment.
            detector = Path(os.getenv("MCM_DETECTION_PYTHON", ROOT / ".tools/detector/bin/python")).absolute()
            wrapper = directory / "detect"
            wrapper.write_text("#!" + sys.executable + "\nimport os, sys\n" +
                               "exe = " + repr(str(detector)) + "\nos.execv(exe, [exe, *sys.argv[1:]])\n")
            wrapper.chmod(0o700)
            os.environ["MCM_DETECTION_PYTHON"] = str(wrapper)
            print(f"媒体核查记录 {evidence}", flush=True)

        def auth_clock():
            offset = directory / "auth-offset"
            return time.time() + (int(offset.read_text()) if args.evidence and offset.exists() else 0)

        def case_delivery(message):
            # Isolated mailbox. Never deliver demo correspondence on the network.
            with (directory / 'case-mail.txt').open('a') as mailbox:
                mailbox.write(str(message['To']) + " " + str(message['Message-ID']) + "\n")

        def deliver(address, code, purpose):
            (directory / (address.split("@")[0] + ".txt")).write_text(code)

        with (
            Server(ROOT / "bin/mcm-server", directory, extra_args=["--bind-host", "127.0.0.1", "--database", str(database)]) as tcp,
            socket.socket() as listener,
        ):
            listener.bind(("127.0.0.1", 0))
            listener.listen(32)
            url = f"http://127.0.0.1:{listener.getsockname()[1]}"
            os.environ["MCM_ALLOWED_ORIGINS"] = url
            # Fresh database: seller 22, buyer 23, support agent 24.
            app = create_app(port=tcp.port, identity=StudentIdentity(database, deliver, clock=auth_clock), case_mail_delivery=case_delivery, media_root=directory / "media")
            gateway = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
            thread = threading.Thread(target=lambda: gateway.run(sockets=[listener]), daemon=True)
            thread.start()
            try:
                deadline = time.monotonic() + 5
                while not gateway.started:
                    if not thread.is_alive() or time.monotonic() > deadline:
                        raise TimeoutError("Gateway did not become ready")
                    time.sleep(.05)
                env = {**os.environ, "MCM_MAIL_FIXTURE": temporary, "MCM_BROWSER_URL": url, "MCM_TEST_PYTHON":sys.executable}
                subprocess.run(["node", str(Path(__file__).with_suffix(".cjs"))], env=env, check=True,
                               timeout=900 if args.media_checks else 480 if args.evidence else 240 if env.get("MCM_BROWSER_HEADED") == "1" else 120)
            finally:
                gateway.should_exit = True
                thread.join(5)


if __name__ == "__main__":
    run()
