#!/usr/bin/env python3
"""GUI for DC Fabric Builder — zero dependencies beyond Python 3.6+."""

import http.server
import json
import os
import socket
import sys
import webbrowser

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
import dc_fabric_builder as engine
import deploy as deployer

# ── Arista Switch Model Database ──
# Each model: description, interface list with speed and typical role.
# "role" is a hint — spine_uplink/leaf_uplink/access/fabric — users can
# assign any IP to any interface regardless.
_R = range
ARISTA_MODELS = {
    "Custom": {
        "desc": "Enter interface names manually",
        "interfaces": [],
    },
    # ── Leaf switches ──
    "7050X3-48YC12": {
        "desc": "48x 25G SFP28 + 12x 100G QSFP28",
        "interfaces": [
            *[{"name": f"Ethernet{i}", "speed": "25G", "role": "access"} for i in _R(1, 49)],
            *[{"name": f"Ethernet{i}", "speed": "100G", "role": "uplink"} for i in _R(49, 61)],
        ],
    },
    "7050X3-48YC8": {
        "desc": "48x 25G SFP28 + 8x 100G QSFP28",
        "interfaces": [
            *[{"name": f"Ethernet{i}", "speed": "25G", "role": "access"} for i in _R(1, 49)],
            *[{"name": f"Ethernet{i}", "speed": "100G", "role": "uplink"} for i in _R(49, 57)],
        ],
    },
    "7050SX3-48YC12": {
        "desc": "48x 25G + 12x 100G (deep buffer)",
        "interfaces": [
            *[{"name": f"Ethernet{i}", "speed": "25G", "role": "access"} for i in _R(1, 49)],
            *[{"name": f"Ethernet{i}", "speed": "100G", "role": "uplink"} for i in _R(49, 61)],
        ],
    },
    "7280R3A-48C6": {
        "desc": "48x 10G SFP+ + 6x 100G QSFP28",
        "interfaces": [
            *[{"name": f"Ethernet{i}", "speed": "10G", "role": "access"} for i in _R(1, 49)],
            *[{"name": f"Ethernet{i}", "speed": "100G", "role": "uplink"} for i in _R(49, 55)],
        ],
    },
    "7020R-48C2": {
        "desc": "48x 1G RJ45 + 2x 100G QSFP28",
        "interfaces": [
            *[{"name": f"Ethernet{i}", "speed": "1G", "role": "access"} for i in _R(1, 49)],
            *[{"name": f"Ethernet{i}", "speed": "100G", "role": "uplink"} for i in _R(49, 51)],
        ],
    },
    "720XP-48ZC6": {
        "desc": "48x multi-gig + 6x 25G SFP28",
        "interfaces": [
            *[{"name": f"Ethernet{i}", "speed": "mGig", "role": "access"} for i in _R(1, 49)],
            *[{"name": f"Ethernet{i}", "speed": "25G", "role": "uplink"} for i in _R(49, 55)],
        ],
    },
    "7050X4-32C": {
        "desc": "32x 100G QSFP28-DD",
        "interfaces": [
            *[{"name": f"Ethernet{i}", "speed": "100G", "role": "fabric"} for i in _R(1, 33)],
        ],
    },
    # ── Spine switches ──
    "7050CX3-32S": {
        "desc": "32x 100G QSFP28 + 2x 10G SFP+",
        "interfaces": [
            *[{"name": f"Ethernet{i}", "speed": "100G", "role": "fabric"} for i in _R(1, 33)],
            *[{"name": f"Ethernet{i}", "speed": "10G", "role": "mgmt"} for i in _R(33, 35)],
        ],
    },
    "7060X5-64S": {
        "desc": "64x 400G QSFP-DD",
        "interfaces": [
            *[{"name": f"Ethernet{i}", "speed": "400G", "role": "fabric"} for i in _R(1, 65)],
        ],
    },
    "7060X4-32": {
        "desc": "32x 400G QSFP-DD",
        "interfaces": [
            *[{"name": f"Ethernet{i}", "speed": "400G", "role": "fabric"} for i in _R(1, 33)],
        ],
    },
    "7260CX3-64": {
        "desc": "64x 100G QSFP28",
        "interfaces": [
            *[{"name": f"Ethernet{i}", "speed": "100G", "role": "fabric"} for i in _R(1, 65)],
        ],
    },
    "7368X4": {
        "desc": "32x 400G OSFP (deep buffer spine)",
        "interfaces": [
            *[{"name": f"Ethernet{i}", "speed": "400G", "role": "fabric"} for i in _R(1, 33)],
        ],
    },
    "7500R3-36CQ": {
        "desc": "Chassis — 36-slot 100G line cards",
        "interfaces": [
            *[{"name": f"Ethernet{s}/{p}", "speed": "100G", "role": "fabric"}
              for s in _R(1, 7) for p in _R(1, 7)],
        ],
    },
    "7800R3A-36DM2": {
        "desc": "Chassis — 36-slot 400G line cards",
        "interfaces": [
            *[{"name": f"Ethernet{s}/{p}", "speed": "400G", "role": "fabric"}
              for s in _R(1, 7) for p in _R(1, 7)],
        ],
    },
}


class Handler(http.server.BaseHTTPRequestHandler):

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._serve_file("gui.html", "text/html")
        elif self.path == "/api/models":
            summary = {k: {"desc": v["desc"], "count": len(v["interfaces"])}
                       for k, v in ARISTA_MODELS.items()}
            self._json(200, summary)
        elif self.path.startswith("/api/models/"):
            model = self.path.split("/api/models/", 1)[1]
            if model in ARISTA_MODELS:
                self._json(200, ARISTA_MODELS[model])
            else:
                self._json(404, {"error": f"Unknown model: {model}"})
        else:
            self.send_error(404)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length))
        except Exception:
            self._json(400, {"error": "Invalid JSON"})
            return

        if self.path == "/api/generate":
            try:
                configs = engine.generate_all(body)
                self._json(200, configs)
            except Exception as e:
                self._json(500, {"error": str(e)})

        elif self.path == "/api/sections":
            try:
                sections = engine.generate_sections(body)
                self._json(200, sections)
            except Exception as e:
                self._json(500, {"error": str(e)})

        elif self.path == "/api/deploy":
            try:
                method = body.get("method", "")
                auth = body.get("auth", {})
                configs = body.get("configs", {})
                dry_run = body.get("dry_run", False)
                results = deployer.deploy_from_gui(method, auth, configs, dry_run)
                self._json(200, {"results": results})
            except Exception as e:
                self._json(500, {"error": str(e)})

        elif self.path == "/api/save":
            try:
                design = body.get("design", {})
                configs = body.get("configs", {})
                out_dir = os.path.join(
                    SCRIPT_DIR, "output", design.get("fabric_name", "unnamed"))
                engine.save_outputs(configs, design, out_dir)
                self._json(200, {"path": os.path.abspath(out_dir)})
            except Exception as e:
                self._json(500, {"error": str(e)})
        else:
            self.send_error(404)

    # ── helpers ──

    def _serve_file(self, name, ctype):
        path = os.path.join(SCRIPT_DIR, name)
        try:
            data = open(path, "rb").read()
        except FileNotFoundError:
            self.send_error(404, f"{name} not found")
            return
        self.send_response(200)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", len(data))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(data))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


def _find_port(start=8080):
    for p in range(start, start + 100):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    return start


def main():
    port = _find_port()
    srv = http.server.HTTPServer(("127.0.0.1", port), Handler)
    url = f"http://localhost:{port}"
    print(f"\n  DC Fabric Builder GUI")
    print(f"  → {url}")
    print(f"  Press Ctrl+C to stop\n")
    webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n  Stopped.")
        srv.server_close()


if __name__ == "__main__":
    main()
