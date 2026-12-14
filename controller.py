#!/usr/bin/env python3
"""2V-AF Stage 2 + 3 verification controller (stdlib only, drives Helm).
Runs in-cluster (Deployment 'failover-controller', namespace 'edge').
Usage:  python3 controller.py          # webhook on :9000  (POST /alert)
        python3 controller.py reset    # DR -> 0 replicas, edge -> primary, unfenced, lock cleared
"""
import json, os, subprocess, sys, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

PRIMARY_HEALTH = os.getenv("PRIMARY_HEALTH", "http://localhost:8081/health")
COOLDOWN_MIN   = float(os.getenv("COOLDOWN_MIN", "10"))
PROBES         = int(os.getenv("PROBES", "3"))
PROBE_TIMEOUT  = float(os.getenv("PROBE_TIMEOUT", "3"))
PROBE_INTERVAL = float(os.getenv("PROBE_INTERVAL", "5"))
LOCK_FILE      = os.getenv("LOCK_FILE", "last_failover.lock")
DR_REPLICAS    = os.getenv("DR_REPLICAS", "2")
CHARTS         = os.getenv("CHARTS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "charts"))
busy = threading.Lock()

def log(msg): print(time.strftime("%H:%M:%S"), msg, flush=True)

def sh(*args):
    r = subprocess.run(args, text=True, capture_output=True)
    if r.returncode:
        raise RuntimeError(f"{' '.join(args)}\n{r.stderr.strip()}")
    return r.stdout

# ---- Stage 2 ---------------------------------------------------------------
def is_in_cooldown():
    try:
        return time.time() - float(open(LOCK_FILE).read()) < COOLDOWN_MIN * 60
    except (FileNotFoundError, ValueError):
        return False

def check_primary_health():
    try:
        with urllib.request.urlopen(PRIMARY_HEALTH, timeout=PROBE_TIMEOUT) as r:
            return r.status == 200
    except Exception:
        return False

# ---- Stage 3 (helm) ----------------------------------------------------------
def helm_edge(upstream, fenced):
    sh("helm", "upgrade", "--install", "edge", f"{CHARTS}/edge-proxy", "-n", "edge",
       "--set", f"upstream={upstream}", "--set", f"fenced={str(fenced).lower()}",
       "--wait", "--timeout", "120s")

def helm_dr(replicas):
    sh("helm", "upgrade", "--install", "dr", f"{CHARTS}/demo-app", "-n", "dr",
       "--set", "site=dr", "--set", f"replicas={replicas}", "--wait", "--timeout", "180s")

def execute_safe_failover():
    log("STAGE 3.1 fence primary: helm upgrade edge --set fenced=true")
    helm_edge("primary", True)
    log(f"STAGE 3.2 provision DR: helm upgrade dr --set replicas={DR_REPLICAS} (stand-in for terraform apply)")
    helm_dr(DR_REPLICAS)
    log("STAGE 3.3 DR ready: helm upgrade edge --set upstream=dr")
    helm_edge("dr", False)
    open(LOCK_FILE, "w").write(str(time.time()))

def verify_and_failover(alert):
    if is_in_cooldown():
        return "ABORTED: cooldown active"
    failed = 0
    for i in range(PROBES):
        ok = check_primary_health()
        log(f"probe {i+1}/{PROBES}: {'200 OK' if ok else 'FAIL'}")
        failed += (not ok)
        if i < PROBES - 1:
            time.sleep(PROBE_INTERVAL)
    if failed < PROBES:
        return "ABORTED: primary responded, false positive alert"
    execute_safe_failover()
    return "SUCCESS: failover completed"

class Hook(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        alert = json.loads(self.rfile.read(n) or "{}")
        log(f"ALERT received: {json.dumps(alert)[:120]}")
        if not busy.acquire(blocking=False):
            result = "ABORTED: failover already in progress"
        else:
            try:     result = verify_and_failover(alert)
            except Exception as e: result = f"ERROR: {e}"
            finally: busy.release()
        log(result)
        b = json.dumps({"result": result}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers()
        self.wfile.write(b)
    def log_message(self, *a): pass

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "reset":
        helm_dr(0); helm_edge("primary", False)
        try: os.remove(LOCK_FILE)
        except FileNotFoundError: pass
        print("reset: dr=0 replicas, edge -> primary, lock cleared")
        sys.exit()
    log("2V-AF controller listening on :9000 (POST /alert)")
    HTTPServer(("", 9000), Hook).serve_forever()
