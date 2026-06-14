from __future__ import annotations

import json
import pathlib
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from python_posthorn import (
    DryRunResponse,
    PosthornAuthError,
    PosthornClient,
    PosthornConflictError,
    PosthornRateLimitError,
    PosthornTransportError,
    PosthornValidationError,
    SuccessResponse,
)


class _TestHandler(BaseHTTPRequestHandler):
    last_headers = None
    last_body = None

    def log_message(self, format, *args):
        return

    def do_GET(self):
        if self.path == "/healthz":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"ok")
            return
        if self.path == "/metrics":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"posthorn_submissions_total 1\n")
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(content_length).decode("utf-8")
        _TestHandler.last_headers = dict(self.headers.items())
        _TestHandler.last_body = body

        if self.path == "/auth":
            self.send_response(401)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"unauthorized\n")
            return

        if self.path == "/validation":
            self.send_response(422)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {
                        "error": "validation failed",
                        "code": "validation_failed",
                        "fields": {"email": "required"},
                    }
                ).encode("utf-8")
            )
            return

        if self.path == "/conflict":
            self.send_response(409)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"duplicate request in flight for this Idempotency-Key\n")
            return

        if self.path == "/rate-limit":
            self.send_response(429)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"rate limit exceeded\n")
            return

        if self.path == "/transport":
            self.send_response(502)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"submission could not be delivered\n")
            return

        if self.path == "/dry-run":
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {
                        "status": "dry_run",
                        "submission_id": "sub-456",
                        "prepared_message": {
                            "from": "from@example.com",
                            "to": ["alice@example.com"],
                            "reply_to": "reply@example.com",
                            "subject": "Subject",
                            "body_text": "Body",
                        },
                    }
                ).encode("utf-8")
            )
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps({"status": "ok", "submission_id": "sub-123"}).encode("utf-8"))


class PosthornClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _TestHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join(timeout=2)
        cls.server.server_close()

    def test_healthz(self):
        client = PosthornClient(self.base_url)
        self.assertEqual(client.healthz(), "ok")

    def test_metrics(self):
        client = PosthornClient(self.base_url)
        self.assertIn("posthorn_submissions_total", client.metrics())

    def test_send_success(self):
        client = PosthornClient(self.base_url, "secret", default_path="/send")
        response = client.send({"message": "hello"}, idempotency_key="idem-1")
        self.assertIsInstance(response, SuccessResponse)
        self.assertEqual(response.status, "ok")
        self.assertEqual(response.submission_id, "sub-123")
        self.assertEqual(_TestHandler.last_headers["Authorization"], "Bearer secret")
        self.assertEqual(_TestHandler.last_headers["Idempotency-Key"], "idem-1")
        self.assertEqual(json.loads(_TestHandler.last_body), {"message": "hello"})

    def test_send_dry_run(self):
        client = PosthornClient(self.base_url, "secret", default_path="/dry-run")
        response = client.send({"message": "hello"})
        self.assertIsInstance(response, DryRunResponse)
        self.assertEqual(response.prepared_message.from_, "from@example.com")
        self.assertEqual(response.prepared_message.to, ["alice@example.com"])

    def test_validation_error(self):
        client = PosthornClient(self.base_url, "secret", default_path="/validation")
        with self.assertRaises(PosthornValidationError) as ctx:
            client.send({})
        self.assertEqual(ctx.exception.validation.fields["email"], "required")

    def test_auth_error(self):
        client = PosthornClient(self.base_url, "secret", default_path="/auth")
        with self.assertRaises(PosthornAuthError) as ctx:
            client.send({"message": "hello"})
        self.assertEqual(ctx.exception.status_code, 401)

    def test_conflict_error(self):
        client = PosthornClient(self.base_url, "secret", default_path="/conflict")
        with self.assertRaises(PosthornConflictError):
            client.send({"message": "hello"})

    def test_rate_limit_error(self):
        client = PosthornClient(self.base_url, "secret", default_path="/rate-limit")
        with self.assertRaises(PosthornRateLimitError):
            client.send({"message": "hello"})

    def test_transport_error(self):
        client = PosthornClient(self.base_url, "secret", default_path="/transport")
        with self.assertRaises(PosthornTransportError):
            client.send({"message": "hello"})


if __name__ == "__main__":
    unittest.main()
