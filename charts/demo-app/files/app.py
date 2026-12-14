import json, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SITE = os.environ.get("SITE", "?")
state = {"broken": False, "writes": 0}

class H(BaseHTTPRequestHandler):
    def _send(self, code, body):
        b = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/health":
            return self._send(500 if state["broken"] else 200,
                              {"site": SITE, "healthy": not state["broken"]})
        self._send(200, {"site": SITE, "pod": os.environ.get("HOSTNAME"), "writes": state["writes"]})

    def do_POST(self):
        if self.path == "/break":
            state["broken"] = True
            return self._send(200, {"site": SITE, "broken": True})
        if self.path == "/fix":
            state["broken"] = False
            return self._send(200, {"site": SITE, "broken": False})
        state["writes"] += 1
        self._send(200, {"site": SITE, "writes": state["writes"]})

    def log_message(self, *a):
        pass

ThreadingHTTPServer(("", 8080), H).serve_forever()
