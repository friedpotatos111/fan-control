#!/usr/bin/env python3
"""Fan Control local hardware bridge. Standard library only, loopback only."""
from __future__ import annotations

import json
import mimetypes
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlencode, urlparse
from urllib.request import Request, urlopen

HOST = "127.0.0.1"
PORT = int(os.environ.get("FAN_CONTROL_PORT", "8765"))
ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
MIN_PERCENT = 50
MAX_PERCENT = 100
WATCHDOG_SECONDS = 60
last_client_seen = time.monotonic()
active_linux = {}
active_windows = {}
manual_linux = set()
manual_windows = set()
manual_mac = set()
manual_linux_since = {}
server_instance = None
lock = threading.RLock()


def read_number(path):
    try:
        return float(path.read_text().strip())
    except (OSError, ValueError):
        return None


def read_linux():
    fans, temperatures = [], []
    for hwmon in sorted(Path("/sys/class/hwmon").glob("hwmon*")):
        try:
            name = (hwmon / "name").read_text().strip() or hwmon.name
        except OSError:
            name = hwmon.name
        for path in sorted(hwmon.glob("temp*_input")):
            value = read_number(path)
            if value is not None:
                label_path = hwmon / path.name.replace("_input", "_label")
                try:
                    label = label_path.read_text().strip()
                except OSError:
                    label = name
                temperatures.append({"name": label or name, "celsius": round(value / 1000, 1)})
        for path in sorted(hwmon.glob("fan*_input")):
            rpm = read_number(path)
            if rpm is None:
                continue
            channel = re.match(r"fan(\d+)_input", path.name).group(1)
            pwm = hwmon / f"pwm{channel}"
            enable = hwmon / f"pwm{channel}_enable"
            current = read_number(pwm)
            max_path = hwmon / f"pwm{channel}_max"
            pwm_max = read_number(max_path) or 255
            controllable = pwm.exists() and enable.exists() and os.access(pwm, os.W_OK) and os.access(enable, os.W_OK)
            fan_id = f"linux:{hwmon.name}:{channel}"
            fans.append({"id": fan_id, "name": f"{name} · Fan {channel}", "rpm": int(rpm),
                         "temperature": None, "canControl": controllable,
                         "speed": round((current or 0) * 100 / pwm_max) if current is not None else None,
                         "mode": "manual" if read_number(enable) == 1 else "auto"})
            if controllable:
                tach = hwmon / f"fan{channel}_input"
                active_linux[fan_id] = (pwm, enable, pwm_max, tach)
    return fans, temperatures


def read_lhm():
    """Use LibreHardwareMonitor's optional loopback remote server (default port 8085)."""
    try:
        request = Request("http://127.0.0.1:8085/data.json", headers={"User-Agent": "FanControl/0.1"})
        with urlopen(request, timeout=1.5) as response:
            root = json.loads(response.read())
    except Exception:
        return [], [], ""
    fans, temperatures = [], []

    def visit(node, hardware=""):
        if not isinstance(node, dict):
            return
        name = str(node.get("Text", node.get("Name", "")))
        kind = str(node.get("Type", "")).lower()
        current_hardware = name if kind in ("hardware", "motherboard", "gpu", "cpu", "controller") else hardware
        value = node.get("RawValue", node.get("Value", node.get("value")))
        try:
            numeric = float(value)
        except (ValueError, TypeError):
            numeric = None
        if numeric is not None and "temperature" in kind:
            temperatures.append({"name": name or current_hardware, "celsius": round(numeric, 1)})
        if numeric is not None and ("fan" in kind or kind == "control"):
            sid = str(node.get("SensorId", node.get("id", "")))
            if sid:
                can_control = "control" in kind
                if can_control:
                    active_windows[sid] = sid
                fans.append({"id": f"lhm:{sid}", "sensorId": sid, "name": name or "Fan",
                             "rpm": int(numeric) if "fan" in kind else None,
                             "temperature": None, "canControl": can_control,
                             "speed": round(numeric) if can_control else None,
                             "mode": "manual" if sid in manual_windows else "auto"})
        for child in node.get("Children", node.get("children", [])):
            visit(child, current_hardware)

    visit(root)
    return fans, temperatures, "Libre Hardware Monitor · 127.0.0.1:8085"


def read_mac():
    executable = mac_cli()
    if not executable:
        return [], [], ""
    try:
        result = subprocess.run([executable, "status"], capture_output=True, text=True, timeout=3, check=True)
    except Exception:
        return [], [], ""
    fans, temperatures = [], []
    pattern = re.compile(r"Fan\s+(\d+):\s+(\d+)\s+rpm\s+\[min\s+(\d+),\s*max\s+(\d+)\]\s+target\s+(\d+).*?\((auto|manual)\)", re.I)
    for line in result.stdout.splitlines():
        match = pattern.search(line)
        if match:
            index, rpm, minimum, maximum, target, mode = match.groups()
            fans.append({"id": f"mac:{index}", "name": f"Mac Fan {int(index) + 1}", "rpm": int(rpm),
                         "minRpm": int(minimum), "maxRpm": int(maximum), "targetRpm": int(target),
                         "temperature": None, "canControl": int(maximum) > int(minimum),
                         "speed": round((int(target) - int(minimum)) * 100 / max(1, int(maximum) - int(minimum))),
                         "mode": mode.lower()})
        temp = re.search(r"(CPU|GPU):\s*([\d.]+)\s*°?C", line, re.I)
        if temp:
            temperatures.append({"name": temp.group(1).upper(), "celsius": float(temp.group(2))})
    return fans, temperatures, "Apple SMC CLI"


def mac_cli():
    return shutil.which("fan") or next(
        (path for path in ("/opt/homebrew/bin/fan", "/usr/local/bin/fan") if Path(path).is_file()), None
    )


def get_status():
    global active_linux, active_windows
    system = platform.system()
    if system == "Linux":
        active_linux = {}
        fans, temps = read_linux()
        return {"connected": True, "platform": "Linux", "backend": "Linux hwmon",
                "fans": fans, "temperatures": temps,
                "message": "" if fans else "El agente funciona, pero el kernel no expone ventiladores en hwmon.",
                "writable": os.geteuid() == 0 if hasattr(os, "geteuid") else False}
    if system == "Windows":
        active_windows = {}
        fans, temps, backend = read_lhm()
        return {"connected": bool(backend), "platform": "Windows", "backend": backend or "",
                "fans": fans, "temperatures": temps,
                "message": "" if backend else "Inicia Libre Hardware Monitor y activa Options → Remote Web Server.",
                "writable": bool(backend)}
    if system == "Darwin":
        fans, temps, backend = read_mac()
        return {"connected": bool(backend), "platform": "macOS", "backend": backend, "fans": fans,
                "temperatures": temps, "message": "" if backend else "Instala una utilidad Apple SMC compatible con tu Mac para leer y controlar ventiladores.",
                "writable": bool(backend)}
    return {"connected": False, "platform": system, "backend": "", "fans": [], "temperatures": [],
            "message": "Sistema no compatible.", "writable": False}


def control(fan_id, body):
    mode = body.get("mode", "custom")
    if mode == "auto":
        if fan_id.startswith("linux:") and fan_id in active_linux:
            _, enable, _, _ = active_linux[fan_id]
            if enable.exists():
                enable.write_text("2\n")
            manual_linux.discard(fan_id)
            manual_linux_since.pop(fan_id, None)
            return
        if fan_id.startswith("lhm:"):
            sid = fan_id[4:]
            lhm_request(sid, None)
            manual_windows.discard(sid)
            return
        if fan_id.startswith("mac:"):
            run_mac(["auto", "-f", fan_id[4:]])
            manual_mac.discard(fan_id)
            return
        raise ValueError("No se pudo devolver este ventilador al control automático.")
    percent = max(MIN_PERCENT, min(MAX_PERCENT, int(body.get("percent", 55))))
    if fan_id.startswith("linux:") and fan_id in active_linux:
        pwm, enable, pwm_max, _ = active_linux[fan_id]
        if not enable.exists():
            raise ValueError("El controlador no expone el modo manual necesario.")
        try:
            enable.write_text("1\n")
            pwm.write_text(f"{round(pwm_max * percent / 100)}\n")
        except OSError:
            try:
                enable.write_text("2\n")
            except OSError:
                pass
            raise
        manual_linux.add(fan_id)
        manual_linux_since[fan_id] = time.monotonic()
    elif fan_id.startswith("lhm:"):
        lhm_request(fan_id[4:], percent)
        manual_windows.add(fan_id[4:])
    elif fan_id.startswith("mac:"):
        fan = next((item for item in read_mac()[0] if item["id"] == fan_id), None)
        if not fan:
            raise ValueError("El ventilador Mac dejó de estar disponible.")
        target = round(fan["minRpm"] + (fan["maxRpm"] - fan["minRpm"]) * percent / 100)
        run_mac(["set", str(target), "-f", fan_id[4:]])
        manual_mac.add(fan_id)
    else:
        raise ValueError("No se detectó un control compatible para este ventilador.")


def lhm_request(sensor_id, value):
    params = {"action": "Set", "id": sensor_id, "value": "null" if value is None else str(value)}
    url = "http://127.0.0.1:8085/Sensor?" + urlencode(params)
    request = Request(url, data=b"", method="POST")
    with urlopen(request, timeout=2) as response:
        result = json.loads(response.read())
    if result.get("result") != "ok":
        raise ValueError(result.get("message", "Libre Hardware Monitor rechazó el cambio."))


def run_mac(args):
    executable = mac_cli()
    if not executable:
        raise ValueError("No se encontró el ejecutable `fan` en PATH.")
    subprocess.run(["sudo", "-n", executable, *args], check=True, capture_output=True, timeout=5)


def watchdog():
    while True:
        time.sleep(2)
        if platform.system() == "Linux" and manual_linux:
            fans, temperatures = read_linux()
            overheat = any(item["celsius"] >= 85 for item in temperatures)
            for fan_id in list(manual_linux):
                current = active_linux.get(fan_id)
                if not current:
                    continue
                _, enable, _, tach = current
                age = time.monotonic() - manual_linux_since.get(fan_id, time.monotonic())
                stalled = age >= 6 and read_number(tach) == 0
                if overheat or stalled:
                    try:
                        if enable.exists():
                            enable.write_text("2\n")
                        manual_linux.discard(fan_id)
                        manual_linux_since.pop(fan_id, None)
                        print(f"[fan-agent] Returned {fan_id} to automatic control (thermal/tach safety).")
                    except OSError as error:
                        print(f"[fan-agent] Emergency automatic control failed for {fan_id}: {error}")
        if time.monotonic() - last_client_seen > WATCHDOG_SECONDS:
            with lock:
                restore_manual_controls()
                if server_instance is not None:
                    server_instance.shutdown()
                return


def restore_manual_controls():
    for fan_id in list(manual_linux):
        try:
            if fan_id in active_linux:
                _, enable, _, _ = active_linux[fan_id]
                if enable.exists():
                    enable.write_text("2\n")
        except OSError as error:
            print(f"[fan-agent] No se pudo restaurar Linux en {fan_id}: {error}")
    for sid in list(manual_windows):
        try:
            lhm_request(sid, None)
        except Exception as error:
            print(f"[fan-agent] No se pudo restaurar Windows en {sid}: {error}")
    for fan_id in list(manual_mac):
        try:
            run_mac(["auto", "-f", fan_id[4:]])
        except Exception as error:
            print(f"[fan-agent] No se pudo restaurar Mac en {fan_id}: {error}")
    manual_linux.clear()
    manual_linux_since.clear()
    manual_windows.clear()
    manual_mac.clear()


class Handler(BaseHTTPRequestHandler):
    server_version = "FanControlAgent/0.1"

    def log_message(self, fmt, *args):
        print("[fan-agent] " + (fmt % args))

    def origin_ok(self):
        origin = self.headers.get("Origin", "")
        return re.fullmatch(r"http://(?:localhost|127\.0\.0\.1)(?::\d+)?", origin) is not None

    def send_json(self, status, data):
        encoded = json.dumps(data).encode()
        self.send_response(status)
        if self.headers.get("Origin") and self.origin_ok():
            self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
            self.send_header("Vary", "Origin")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_OPTIONS(self):
        if not self.origin_ok():
            return self.send_json(403, {"error": "Origen local requerido"})
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/status":
            global last_client_seen
            same_site = self.headers.get("Sec-Fetch-Site") == "same-origin"
            if self.origin_ok() or (not self.headers.get("Origin") and same_site):
                last_client_seen = time.monotonic()
            return self.send_json(200, get_status())
        if path in ("/", "/index.html", "/styles.css", "/app.js"):
            asset = ROOT / ("index.html" if path == "/" else path.lstrip("/"))
            try:
                encoded = asset.read_bytes()
            except OSError:
                return self.send_json(404, {"error": "No se encontró el archivo de la app"})
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(str(asset))[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)
            return
        return self.send_json(404, {"error": "Ruta no encontrada"})

    def do_POST(self):
        if not self.origin_ok():
            return self.send_json(403, {"error": "Origen local requerido"})
        if urlparse(self.path).path == "/api/release":
            with lock:
                restore_manual_controls()
            return self.send_json(200, {"ok": True})
        match = re.fullmatch(r"/api/fans/([^/]+)/control", urlparse(self.path).path)
        if not match:
            return self.send_json(404, {"error": "Ruta no encontrada"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size > 4096:
                raise ValueError("Solicitud demasiado grande")
            body = json.loads(self.rfile.read(size) or b"{}")
            with lock:
                control(unquote(match.group(1)), body)
            self.send_json(200, {"ok": True})
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            self.send_json(400, {"error": str(error)})


def main():
    global server_instance
    if platform.system() == "Linux" and hasattr(os, "geteuid") and os.geteuid() != 0:
        print("Aviso: el modo de monitorización funciona sin privilegios; para escribir PWM, inicia con permisos de administrador.")
    server_instance = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Fan Control agent escuchando solo en http://{HOST}:{PORT}")
    serving = threading.Thread(target=server_instance.serve_forever, daemon=True)
    serving.start()
    threading.Thread(target=watchdog, daemon=True).start()
    if os.environ.get("FAN_CONTROL_EMBEDDED") != "1":
        webbrowser.open(f"http://{HOST}:{PORT}", new=1)
    try:
        while serving.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        server_instance.shutdown()
    finally:
        with lock:
            for fan_id in list(manual_linux):
                try:
                    _, enable, _, _ = active_linux[fan_id]
                    if enable.exists():
                        enable.write_text("2\n")
                except OSError:
                    pass
            for sid in list(manual_windows):
                try:
                    lhm_request(sid, None)
                except Exception:
                    pass
            for fan_id in list(manual_mac):
                try:
                    run_mac(["auto", "-f", fan_id[4:]])
                except Exception:
                    pass
        server_instance.server_close()


if __name__ == "__main__":
    main()
