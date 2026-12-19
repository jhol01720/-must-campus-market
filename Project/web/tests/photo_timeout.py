"""Exercise the ordinary publisher against a loopback model that receives the request and stalls."""
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
from threading import Event, Thread

received = Event()
finished = Event()


class StalledModel(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/api/chat":
            self.send_error(404)
            return
        self.rfile.read(int(self.headers["Content-Length"]))
        print("Local model received /api/chat; withholding response for the production deadline", flush=True)
        received.set()
        finished.wait(105)


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), StalledModel) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            subprocess.run([sys.executable, str(Path(__file__).with_name("live_browser.py"))], check=True,
                           env={**os.environ, "MCM_BROWSER_SCENARIO": "photo-timeout",
                                "MCM_OLLAMA_HOST": f"http://127.0.0.1:{server.server_port}"})
            if not received.is_set():
                raise RuntimeError("The model backend never received an inference request")
        finally:
            finished.set()
            server.shutdown()
            thread.join()
