"""A stand-in for LiteLLM's OpenAI-compatible API, for offline image tests.

    python3 mock_litellm.py PORT LOGFILE [TOOL=JSON_ARGS ...]

Answers every POST .../chat/completions with the reply "mock-ok" (as SSE when
the request asks to stream). With TOOL=JSON_ARGS arguments (e.g.
'grep={"pattern":"x"}'), a request that offers tools is first answered with
those tool calls, one per turn in order (the k-th once k tool results have come
back); after the last one, "mock-ok". It appends each request body to LOGFILE as one
JSON line (preceded by an "AUTH <Authorization header>" line), so a test can
check what opencode sent: the key, the variant's reasoning_effort, the system
prompt.
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT, LOG = int(sys.argv[1]), sys.argv[2]
CALLS = [(a.split("=", 1)[0], a.split("=", 1)[1]) for a in sys.argv[3:]]
REPLY = "mock-ok"


def next_call(req):
    """The tool call to answer with, or None for the plain reply."""
    if not req.get("tools"):
        return None
    done = sum(1 for m in req.get("messages", []) if m.get("role") == "tool")
    return CALLS[done] if done < len(CALLS) else None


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
        call = next_call(req)
        if call:
            name, args = call
            tc = {"index": 0, "id": f"call_{name}_{len(req.get('messages', []))}", "type": "function",
                  "function": {"name": name, "arguments": args}}
            if not req.get("stream"):
                tc.pop("index")
                body = {"id": "c1", "object": "chat.completion", "created": now, "model": model,
                        "choices": [{"index": 0, "finish_reason": "tool_calls",
                                     "message": {"role": "assistant", "content": None,
                                                 "tool_calls": [tc]}}],
                        "usage": usage}
                self._send(200, "application/json", json.dumps(body).encode())
                return
            deltas, finish = [{"role": "assistant", "tool_calls": [tc]}], "tool_calls"
        else:
            deltas, finish = [{"role": "assistant", "content": ""}, {"content": REPLY}], "stop"
        if not req.get("stream"):
            body = {"id": "c1", "object": "chat.completion", "created": now, "model": model,
                    "choices": [{"index": 0, "finish_reason": "stop",
                                 "message": {"role": "assistant", "content": REPLY}}],
                    "usage": usage}
            self._send(200, "application/json", json.dumps(body).encode())
            return
        events = [{"id": "c1", "object": "chat.completion.chunk", "created": now, "model": model,
                   "choices": [{"index": 0, "delta": d, "finish_reason": None}]} for d in deltas]
        events.append({"id": "c1", "object": "chat.completion.chunk", "created": now, "model": model,
                       "choices": [{"index": 0, "delta": {}, "finish_reason": finish}],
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
