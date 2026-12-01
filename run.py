"""TraceLayer launcher: starts the API and the dashboard together.

    python run.py                 # API + dashboard, opens the browser
    python run.py --no-browser
    python run.py --api-only

Works from any current directory. Stop with Ctrl+C (both servers are stopped).
Logs: storage/logs/api.log and storage/logs/dashboard.log
"""
from __future__ import annotations

import argparse
import importlib
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REQUIRED = ["fastapi", "uvicorn", "sqlalchemy", "pydantic", "multipart", "apscheduler", "pandas", "numpy", "sklearn",
            "joblib", "yaml", "chardet", "streamlit", "plotly", "requests"]


def _fail(msg: str) -> None:
    print(f"\n[TraceLayer] ERROR: {msg}\n", file=sys.stderr)
    sys.exit(1)


def _check_environment() -> None:
    if sys.version_info < (3, 11):
        _fail(f"Python 3.11+ is required (this is {sys.version.split()[0]}).")
    missing = []
    for mod in REQUIRED:
        try:
            importlib.import_module(mod)
        except Exception:  # noqa: BLE001
            missing.append(mod)
    if missing:
        _fail(f"Missing packages: {', '.join(missing)}\n  Install them with:  {sys.executable} -m pip install -r requirements.txt")


def _healthy(url: str) -> bool:
    try:
        with urllib.request.urlopen(url + "/health", timeout=2) as r:
            return r.status == 200 and b"tracelayer" in r.read()
    except Exception:  # noqa: BLE001
        return False


def _port_busy(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host if host not in ("0.0.0.0", "") else "127.0.0.1", port)) == 0


def _tail(path: Path, n: int = 25) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:])
    except OSError:
        return ""


def _start(cmd: list[str], log: Path, env: dict) -> subprocess.Popen:
    log.parent.mkdir(parents=True, exist_ok=True)
    fh = open(log, "w", encoding="utf-8")  # noqa: SIM115  (kept open for the child's lifetime)
    kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    return subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=fh, stderr=subprocess.STDOUT, **kw)


def _stop(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            try:
                proc.wait(8)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--api-only", action="store_true")
    args = ap.parse_args()

    _check_environment()
    sys.path.insert(0, str(ROOT))
    from app.core.config import get_settings  # loads .env from the project folder

    s = get_settings()
    host, port = s.api_host, s.api_port
    api_url = s.api_public_url.rstrip("/")
    dash_port = int(os.environ.get("TRACELAYER_DASHBOARD_PORT", "8501") or 8501)
    logs = s.storage_dir / "logs"
    env = {**os.environ, "TRACELAYER_API_URL": api_url, "PYTHONUNBUFFERED": "1"}

    def _as_interrupt(*_a):
        raise KeyboardInterrupt
    for sig in ("SIGTERM", "SIGHUP", "SIGBREAK"):      # closing the terminal/window stops both servers too
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), _as_interrupt)

    api = dash = None
    try:
        if _healthy(api_url):
            print(f"[TraceLayer] API already running at {api_url} - reusing it.")
        else:
            if _port_busy(host, port):
                _fail(f"Port {port} is used by another program. Free it or set TRACELAYER_API_PORT and TRACELAYER_API_URL in .env")
            print(f"[TraceLayer] starting API on {api_url} ...")
            api = _start([sys.executable, "-m", "uvicorn", "app.main:app", "--host", host, "--port", str(port)], logs / "api.log", env)
            for _ in range(240):
                if _healthy(api_url):
                    break
                if api.poll() is not None:
                    _fail(f"The API stopped during start-up. Last log lines:\n{_tail(logs / 'api.log')}")
                time.sleep(0.25)
            else:
                _fail(f"The API did not become healthy within 60 s. Last log lines:\n{_tail(logs / 'api.log')}")
            print(f"[TraceLayer] API ready      -> {api_url}/docs")

        dash_url = f"http://localhost:{dash_port}"
        if not args.api_only:
            if _port_busy("127.0.0.1", dash_port):
                _fail(f"Port {dash_port} is in use. Set TRACELAYER_DASHBOARD_PORT in .env")
            print("[TraceLayer] starting dashboard ...")
            dash = _start([sys.executable, "-m", "streamlit", "run", str(ROOT / "dashboard" / "app.py"), "--server.port", str(dash_port),
                           "--server.headless", "true", "--browser.gatherUsageStats", "false"], logs / "dashboard.log", env)
            for _ in range(240):
                if _port_busy("127.0.0.1", dash_port):
                    break
                if dash.poll() is not None:
                    _fail(f"The dashboard stopped during start-up. Last log lines:\n{_tail(logs / 'dashboard.log')}")
                time.sleep(0.25)
            print(f"[TraceLayer] dashboard ready -> {dash_url}")
            if not args.no_browser:
                webbrowser.open(dash_url)
        print("\n[TraceLayer] running. Press Ctrl+C to stop.\n")
        while True:
            time.sleep(1)
            for name, p, log in (("API", api, "api.log"), ("dashboard", dash, "dashboard.log")):
                if p is not None and p.poll() is not None:
                    _fail(f"The {name} exited unexpectedly (code {p.returncode}). Last log lines:\n{_tail(logs / log)}")
    except KeyboardInterrupt:
        print("\n[TraceLayer] stopping ...")
    finally:
        _stop(dash)
        _stop(api)
    return 0


if __name__ == "__main__":
    sys.exit(main())
