from __future__ import annotations

import argparse
import ctypes
import os
import re
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import List, Set

BASE_DIR = Path(__file__).resolve().parent.parent
CN_DIR = BASE_DIR / "A股每日情报系统"
VENV_PY = BASE_DIR / ".venv" / "Scripts" / "python.exe"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)

PORTS = (8765, 8766)


def _msgbox(title: str, text: str, icon: int = 0x40) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(0, text, title, icon)
    except Exception:
        pass


def _find_listening_pids(ports: tuple[int, ...]) -> Set[int]:
    pids: Set[int] = set()
    try:
        out = subprocess.check_output(
            ["netstat", "-ano", "-p", "TCP"],
            creationflags=CREATE_NO_WINDOW,
            text=True,
            errors="ignore",
        )
    except Exception:
        return pids

    port_strs = {f":{p}" for p in ports}
    for line in out.splitlines():
        if "LISTENING" not in line.upper():
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        local_addr = parts[1]
        pid_str = parts[-1]
        if any(local_addr.endswith(ps) for ps in port_strs) and pid_str.isdigit():
            pid = int(pid_str)
            if pid > 0 and pid != os.getpid():
                pids.add(pid)
    return pids


def stop_services(ports: tuple[int, ...] = PORTS) -> List[int]:
    pids = sorted(_find_listening_pids(ports))
    for pid in pids:
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                creationflags=CREATE_NO_WINDOW,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
            )
        except Exception:
            pass
    if pids:
        time.sleep(0.6)
    return pids


def _is_port_open(port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def _spawn_server(cwd: Path, port: int, log_path: Path) -> None:
    py = str(VENV_PY if VENV_PY.exists() else Path(sys.executable))
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    with open(log_path, "ab") as log_f:
        header = f"\n=== Silent Start {time.strftime('%Y-%m-%d %H:%M:%S')} (port {port}) ===\n".encode("utf-8")
        log_f.write(header)
        log_f.flush()
        subprocess.Popen(
            [py, "main.py", "serve", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_f,
            stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
            close_fds=True,
        )


def start_services(open_browser: bool = True, quiet: bool = False) -> int:
    # 先清理可能已占用的旧服务（含旧黑框窗口）
    stop_services(PORTS)

    us_log = BASE_DIR / "data" / "server_8765.log"
    cn_log = CN_DIR / "data" / "server_8766.log"

    _spawn_server(BASE_DIR, 8765, us_log)
    if CN_DIR.exists():
        _spawn_server(CN_DIR, 8766, cn_log)

    # 等待端口就绪（最长 12 秒）
    deadline = time.time() + 12.0
    us_ready = False
    cn_ready = not CN_DIR.exists()
    while time.time() < deadline:
        if not us_ready:
            us_ready = _is_port_open(8765)
        if not cn_ready:
            cn_ready = _is_port_open(8766)
        if us_ready and cn_ready:
            break
        time.sleep(0.35)

    if open_browser:
        if us_ready:
            webbrowser.open("http://127.0.0.1:8765")
        if CN_DIR.exists() and cn_ready:
            time.sleep(0.35)
            webbrowser.open("http://127.0.0.1:8766")

    if not (us_ready and cn_ready):
        if not quiet:
            failed = []
            if not us_ready:
                failed.append(f"美股系统 (8765)，日志：{us_log}")
            if CN_DIR.exists() and not cn_ready:
                failed.append(f"A股系统 (8766)，日志：{cn_log}")
            _msgbox(
                "情报系统后台启动异常",
                "以下服务未能在 12 秒内就绪：\n" + "\n".join(failed),
                icon=0x30,
            )
        return 1
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Silent background launcher for 8765 & 8766")
    parser.add_argument("action", choices=["start", "stop"], default="start", nargs="?")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    if args.action == "stop":
        killed = stop_services(PORTS)
        if not args.quiet:
            if killed:
                _msgbox(
                    "情报系统后台服务已停止",
                    "已关闭后台运行的全部服务：\n"
                    "• 美股双轨系统 (http://127.0.0.1:8765)\n"
                    "• A股情报系统 (http://127.0.0.1:8766)\n\n"
                    "需要时双击「无黑框后台启动.vbs」即可重新启动。",
                    icon=0x40,
                )
            else:
                _msgbox(
                    "情报系统后台服务",
                    "当前没有正在运行的美股(8765)或A股(8766)后台服务。",
                    icon=0x40,
                )
        return

    rc = start_services(open_browser=not args.no_browser, quiet=args.quiet)
    sys.exit(rc)


if __name__ == "__main__":
    main()
