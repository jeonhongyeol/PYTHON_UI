"""Serve exactly one local test document when the test browser cannot open files."""

import os
import tempfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch


@contextmanager
def fixture_url(path):
    with tempfile.TemporaryDirectory() as profile, patch.dict(os.environ, {"DAS_CHROME_PROFILE_ROOT": profile}):
        with _fixture_url(path):
            yield


@contextmanager
def _fixture_url(path):
    if os.getenv("TEST_HTTP_FIXTURE") != "1":
        yield
        return
    data = Path(path).read_bytes()

    class Fixture(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/fixture":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            original = Path.as_uri

            def uri(p):
                if p.resolve() == Path(path).resolve():
                    return f"http://127.0.0.1:{server.server_port}/fixture"
                return original(p)

            with patch.object(Path, "as_uri", uri):
                yield
        finally:
            server.shutdown()
            thread.join()
