"""A stand-in for LiteLLM's OpenAI-compatible API, for offline image tests.

    python3 mock_litellm.py PORT LOGFILE

Answers every POST .../chat/completions with the reply "mock-ok" (as SSE when
the request asks to stream) and appends each request body to LOGFILE as one
JSON line (preceded by an "AUTH <Authorization header>" line), so a test can
check what opencode sent: the key, the variant's reasoning_effort, the system
prompt.
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT, LOG = int(sys.argv[1]), sys.argv[2]
REPLY = "mock-ok"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = json.dumps({"object": "list", "data": [{"id": "test-model", "object": "model"}]})
        self._send(200, "application/json", body.encode())

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"AUTH {self.headers.get('Authorization', '')}\n")
            f.write(raw.decode("utf-8", "replace").replace("\n", " ") + "\n")
        req = json.loads(raw or b"{}")
        now, model = int(time.time()), req.get("model", "test-model")
        usage = {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}
        if not req.get("stream"):
            body = {"id": "c1", "object": "chat.completion", "created": now, "model": model,
                    "choices": [{"index": 0, "finish_reason": "stop",
                                 "message": {"role": "assistant", "content": REPLY}}],
                    "usage": usage}
            self._send(200, "application/json", json.dumps(body).encode())
            return
        chunks = [{"role": "assistant", "content": ""}, {"content": REPLY}]
        events = [{"id": "c1", "object": "chat.completion.chunk", "created": now, "model": model,
                   "choices": [{"index": 0, "delta": d, "finish_reason": None}]} for d in chunks]
        events.append({"id": "c1", "object": "chat.completion.chunk", "created": now, "model": model,
                       "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                       "usage": usage})
        data = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
        self._send(200, "text/event-stream", data.encode())

    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
