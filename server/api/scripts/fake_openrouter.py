"""Fake OpenRouter server — dev-only stub for local end-to-end checks.

Serves the two calls Lumen makes (streaming + non-streaming
``/chat/completions``) with canned, clearly-labelled replies. It is NOT
a model and must never be used outside local development.

Run:
    python scripts/fake_openrouter.py            # listens on 127.0.0.1:8124
    OPENROUTER_API_KEY=fake-key-for-local-stub \\
    OPENROUTER_BASE_URL=http://127.0.0.1:8124 \\
    DATABASE_URL=<redacted> \\
    uvicorn app.main:app --port 8000
"""
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = 8124

STREAM_CHUNKS = ["这是本地假 OpenRouter 的回复", "（stub，不是真模型）。"]
SUMMARY_TEXT = "本地 stub 摘要：用户发了几条测试消息。"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep test output quiet
        pass

    def _send_json(self, payload, status=200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/chat/completions":
            self._send_json({"error": "not found"}, status=404)
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        model = body.get("model", "stub")
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            for chunk in STREAM_CHUNKS:
                event = {
                    "choices": [{"delta": {"content": chunk}}],
                    "usage": None,
                }
                self.wfile.write(f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode())
                self.wfile.flush()
                time.sleep(0.05)
            final = {
                "choices": [{"delta": {}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 7},
            }
            self.wfile.write(f"data: {json.dumps(final)}\n\ndata: [DONE]\n\n".encode())
            self.wfile.flush()
        else:
            self._send_json(
                {
                    "choices": [{"message": {"content": SUMMARY_TEXT}}],
                    "model": model,
                    "usage": {"prompt_tokens": 30, "completion_tokens": 9},
                }
            )


if __name__ == "__main__":
    print(f"Fake OpenRouter listening on http://{HOST}:{PORT} (dev stub only)")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
