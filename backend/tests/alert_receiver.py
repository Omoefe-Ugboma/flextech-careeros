"""A stand-in for the alert channel, on this computer only."""

import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace


@contextmanager
def receiver(port: int = 0):
    """``got`` holds accepted alerts; ``answers`` the next status codes
    to give (200 when empty); ``tried`` counts every attempt."""
    state = SimpleNamespace(got=[], answers=[], tried=0)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state.tried += 1
            status = state.answers.pop(0) if state.answers else 200
            if status < 300:
                state.got.append(body)
            self.send_response(status)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    state.port = server.server_port
    state.url = f"http://127.0.0.1:{server.server_port}/services/SECRET-PART"
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def wait(count, seconds=20.0):
        end = time.time() + seconds
        while len(state.got) < count and time.time() < end:
            time.sleep(0.02)
        return [item["condition"] for item in state.got]

    state.wait = wait
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
