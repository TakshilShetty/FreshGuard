"""One command to run everything: MongoDB check, Streamlit, FastAPI backend, Caddy, and ESP32 AI Pipeline.

Usage:
    python start.py                    (auto-detects ESP32 on COM port, starts UI + API + Pipeline)
    python start.py --port COM5        (explicit port)
    python start.py --no-ingest        (start frontend & backend without serial hardware)

Endpoints:
    Dashboard:   http://localhost:5000  (or http://freshguard.local)
    Backend API: http://localhost:8000  (API Docs: http://localhost:8000/docs)
"""
from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from zeroconf import IPVersion, ServiceInfo, Zeroconf

from src.config import DEFAULT_SPECIMEN, MDNS_NAME, PORT
from src.sensor_reader import list_ports

NAME = MDNS_NAME
HERE = Path(__file__).parent


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k:
            os.environ.setdefault(k, v)


def wifi_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("10.255.255.255", 1))
                return s.getsockname()[0]
        except Exception:
            return "127.0.0.1"


def up(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def detect_esp32_port() -> str | None:
    ports = list_ports()
    if not ports:
        return None
    for p in ports:
        dev = p.split()[0]
        desc = p.lower()
        if "cp210" in desc or "ch340" in desc or "esp32" in desc or "usb-to-uart" in desc:
            return dev
    return ports[0].split()[0]


def main() -> None:
    _load_dotenv(HERE / ".env")
    default_proxy_port = int(os.environ.get("FRESHGUARD_PROXY_PORT", "8085"))

    ap = argparse.ArgumentParser(description="Start FreshGuard Full Stack (Frontend, Backend API, and Hardware Pipeline)")
    ap.add_argument("--port", help="ESP32 serial COM port (e.g. COM5)")
    ap.add_argument("--ports", help="Comma-separated ESP32 COM ports (e.g. COM5,COM6)")
    ap.add_argument("--specimen", default=DEFAULT_SPECIMEN, help=f"Specimen label (default: {DEFAULT_SPECIMEN})")
    ap.add_argument("--no-ingest", action="store_true", help="Do not start serial ingestion pipeline")
    ap.add_argument("--no-api", action="store_true", help="Do not start FastAPI backend server")
    ap.add_argument("--simulate", action="store_true", help="Also run built-in banana/tomato/egg transit simulator")
    ap.add_argument("--proxy-port", type=int, default=default_proxy_port, help=f"Unified Caddy proxy port (default: {default_proxy_port})")
    ap.add_argument("--tunnel", action="store_true", help="Expose unified proxy via Cloudflare Tunnel (cloudflared)")
    ap.add_argument("--tunnel-token", default="", help="Cloudflare Tunnel token (defaults to CLOUDFLARE_TUNNEL_TOKEN env)")
    a = ap.parse_args()

    if not up(27017):
        print("[!] MongoDB not detected on 27017 — starting with in-memory pipeline & demo fallback.")

    procs: list[subprocess.Popen] = []

    serial_ports_spec = ""
    if not a.no_ingest:
        if a.ports:
            serial_ports_spec = a.ports
        elif a.port:
            serial_ports_spec = a.port
        else:
            detected = detect_esp32_port()
            if detected:
                serial_ports_spec = detected
                print(f"[*] Auto-detected ESP32 on {detected} -> Unified FastAPI Ingestion Hub")
            else:
                print("[!] No ESP32 COM port found. Running without live USB serial.")

    api_env = dict(os.environ)
    if serial_ports_spec and not a.no_api:
        api_env["FRESHGUARD_SERIAL_PORTS"] = serial_ports_spec
    if a.simulate:
        api_env["FRESHGUARD_SIMULATE"] = "1"

    # 1. Start Streamlit Frontend (bound to 0.0.0.0 for LAN access)
    procs.append(
        subprocess.Popen(
            [
                sys.executable,
                "-m",
                "streamlit",
                "run",
                "app.py",
                "--server.port",
                str(PORT),
                "--server.address",
                "0.0.0.0",
                "--server.enableCORS",
                "false",
                "--server.enableXsrfProtection",
                "false",
                "--server.headless",
                "true",
            ],
            cwd=HERE,
        )
    )

    # 2. Start FastAPI Backend REST API Server (hosts unified serial/HTTP/WS hub)
    if not a.no_api:
        procs.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "src.server:app",
                    "--port",
                    "8000",
                    "--host",
                    "0.0.0.0",
                ],
                cwd=HERE,
                env=api_env,
            )
        )

    # 3. Start Caddy reverse proxy (unified port for LAN & Cloudflare Tunnel)
    caddy_proc: subprocess.Popen | None = None
    if shutil.which("caddy"):
        # Terminate any orphaned caddy instances to release proxy port
        try:
            subprocess.run(["taskkill", "/F", "/IM", "caddy.exe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.4)
        except Exception:
            pass

        caddy_config = f"""{{
    admin off
}}

:{a.proxy_port} {{
    encode gzip zstd
    handle /api/* {{
        reverse_proxy 127.0.0.1:8000
    }}
    handle /docs* {{
        reverse_proxy 127.0.0.1:8000
    }}
    handle /openapi.json {{
        reverse_proxy 127.0.0.1:8000
    }}
    handle /ws/* {{
        reverse_proxy 127.0.0.1:8000
    }}
    handle {{
        reverse_proxy 127.0.0.1:{PORT}
    }}
}}
"""
        caddyfile = Path(tempfile.gettempdir()) / "freshguard.Caddyfile"
        caddyfile.write_text(caddy_config, encoding="utf-8")
        try:
            caddy_proc = subprocess.Popen(["caddy", "run", "--config", str(caddyfile), "--adapter", "caddyfile"])
            procs.append(caddy_proc)
        except Exception:
            pass

    # 3b. Optional Cloudflare Tunnel (xqv91.shop named tunnel or instant trycloudflare URL)
    tunnel_proc: subprocess.Popen | None = None
    tunnel_tok = (a.tunnel_token or os.environ.get("CLOUDFLARE_TUNNEL_TOKEN", "")).strip()
    tunnel_cfg = HERE / "deploy" / "cloudflare" / "tunnel-config.yml"
    cf_bin = shutil.which("cloudflared")
    if not cf_bin:
        for cand in (
            HERE / "bin" / "cloudflared.exe",
            Path(r"C:\Program Files (x86)\cloudflared\cloudflared.exe"),
            Path(r"C:\Program Files\cloudflared\cloudflared.exe"),
        ):
            if cand.is_file():
                cf_bin = str(cand)
                break
    if a.tunnel or tunnel_tok:
        if cf_bin:
            if tunnel_tok:
                cf_cmd = [cf_bin, "tunnel", "--no-autoupdate", "run", "--token", tunnel_tok]
                print("[*] Starting named Cloudflare Tunnel via CLOUDFLARE_TUNNEL_TOKEN...")
            elif tunnel_cfg.is_file():
                cf_cmd = [cf_bin, "tunnel", "--no-autoupdate", "--config", str(tunnel_cfg), "run"]
                print(f"[*] Starting named Cloudflare Tunnel from {tunnel_cfg.name}...")
            else:
                cf_cmd = [cf_bin, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{a.proxy_port}"]
                print("[*] Starting unauthenticated Cloudflare Quick Tunnel (set CLOUDFLARE_TUNNEL_TOKEN for freshguard.xqv91.shop)...")
            tunnel_proc = subprocess.Popen(cf_cmd, cwd=HERE)
            procs.append(tunnel_proc)
        else:
            print("[!] --tunnel requested, but 'cloudflared' is not installed. Run: winget install --id Cloudflare.cloudflared -e")

    # 4. Fallback standalone serial process only if --no-api was requested
    if a.no_api and serial_ports_spec:
        ingest_script = HERE / "scripts" / "ingest.py"
        if not ingest_script.exists():
            ingest_script = HERE / "ingest.py"
        procs.append(
            subprocess.Popen(
                [sys.executable, str(ingest_script), "--ports", serial_ports_spec, "--specimen", a.specimen],
                cwd=HERE,
            )
        )

    # 5. mDNS Zeroconf registration
    ip = wifi_ip()
    zc = Zeroconf(ip_version=IPVersion.V4Only)
    try:
        zc.register_service(
            ServiceInfo(
                "_http._tcp.local.",
                f"{NAME}._http._tcp.local.",
                addresses=[socket.inet_aton(ip)],
                port=a.proxy_port,
                server=f"{NAME}.local.",
            )
        )
    except Exception:
        pass

    print("\n=======================================================")
    print(f" FreshGuard Server Running Successfully! [ONLINE]")
    print(f"=======================================================")
    print(f" Local Machine:       http://localhost:{PORT}")
    print(f" Unified Proxy (LAN): http://{ip}:{a.proxy_port}  (UI + /api/* + /ws/*)")
    print(f" mDNS Hostname:       http://{NAME}.local:{a.proxy_port}")
    if os.environ.get("FRESHGUARD_PUBLIC_URL"):
        print(f" Public URL:          {os.environ['FRESHGUARD_PUBLIC_URL']}")
    if not a.no_api:
        print(f" REST API (LAN):      http://{ip}:{a.proxy_port}/api/status  |  http://{ip}:8000/docs")
    print(f" Press Ctrl+C to terminate all services.\n")

    # Only treat core services as fatal if they terminate; caddy & cloudflared are optional
    core_procs = [p for p in procs if p not in (caddy_proc, tunnel_proc)]
    try:
        while all(p.poll() is None for p in core_procs):
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping FreshGuard services...")
    finally:
        zc.unregister_all_services()
        zc.close()
        for p in procs:
            p.terminate()


if __name__ == "__main__":
    main()
