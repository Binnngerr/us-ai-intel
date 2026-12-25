from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
LOG_PATH = DATA_DIR / "server.log"
PID_PATH = DATA_DIR / "server.pid"
HOST = "127.0.0.1"
PORT = 8765
MAX_LOG_BYTES = 2 * 1024 * 1024
KEEP_LOG_BYTES = 512 * 1024
BJT = timezone(timedelta(hours=8))

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _trim_log_if_needed() -> None:
    try:
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > MAX_LOG_BYTES:
            raw = LOG_PATH.read_bytes()
            tail = raw[-KEEP_LOG_BYTES:]
            # 尽量从下一行开始截断，避免半行乱码
            nl = tail.find(b"\n")
            if nl != -1 and nl + 1 < len(tail):
                tail = tail[nl + 1 :]
            LOG_PATH.write_bytes(tail)
    except Exception:
        pass


def _setup_logging() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _trim_log_if_needed()
    log_file = open(LOG_PATH, "a", encoding="utf-8", errors="replace", buffering=1)
    sys.stdout = log_file
    sys.stderr = log_file


def _find_pids_to_kill(my_pid: int) -> set[int]:
    pids: set[int] = set()
    # 1. 从 PID 文件读取
    if PID_PATH.exists():
        try:
            old_pid = int(PID_PATH.read_text(encoding="utf-8").strip())
            if old_pid > 0 and old_pid != my_pid:
                pids.add(old_pid)
        except Exception:
            pass
    # 2. 通过 netstat 检查监听 8765 端口的所有进程（用 bytes + replace 避免中文 Windows GBK 解码报错）
    try:
        res = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True,
            creationflags=_NO_WINDOW,
            timeout=10,
        )
        stdout_text = (res.stdout or b"").decode("ascii", errors="replace")
        needle = f":{PORT} "
        for line in stdout_text.splitlines():
            if needle in line and "LISTENING" in line:
                parts = line.split()
                if parts and parts[-1].isdigit():
                    pid = int(parts[-1])
                    if pid > 0 and pid != my_pid:
                        pids.add(pid)
    except Exception as exc:
        print(f"[{_now()}] 检查端口 {PORT} 失败: {exc}")
    return pids


def _kill_old_instances(my_pid: int) -> None:
    pids = _find_pids_to_kill(my_pid)
    if not pids:
        return
    for pid in sorted(pids):
        try:
            res = subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"],
                capture_output=True,
                creationflags=_NO_WINDOW,
                timeout=10,
            )
            if res.returncode == 0:
                print(f"[{_now()}] 已清理旧服务进程 PID={pid}")
        except Exception as exc:
            print(f"[{_now()}] 清理旧进程 PID={pid} 异常: {exc}")
    time.sleep(0.5)


def _now() -> str:
    return datetime.now(BJT).strftime("%Y-%m-%d %H:%M:%S")


def _cleanup_pid(my_pid: int) -> None:
    try:
        if PID_PATH.exists():
            cur = PID_PATH.read_text(encoding="utf-8").strip()
            if cur == str(my_pid):
                PID_PATH.unlink(missing_ok=True)
    except Exception:
        pass


def main() -> None:
    os.chdir(BASE_DIR)
    if str(BASE_DIR) not in sys.path:
        sys.path.insert(0, str(BASE_DIR))

    _setup_logging()
    from src.config import detect_lan_ip, get_server_host

    bind_host = get_server_host()
    lan_ip = detect_lan_ip()
    my_pid = os.getpid()
    lan_hint = f", 手机局域网 http://{lan_ip}:{PORT}" if lan_ip else ""
    print(f"\n[{_now()}] 后台静默服务启动中 (PID={my_pid}, 监听 {bind_host}:{PORT}, 本机 http://127.0.0.1:{PORT}{lan_hint})")
    _kill_old_instances(my_pid)
    PID_PATH.write_text(str(my_pid), encoding="utf-8")

    try:
        import uvicorn

        uvicorn.run(
            "src.server:app",
            host=bind_host,
            port=PORT,
            reload=False,
            use_colors=False,
            log_level="info",
        )
    except Exception as exc:
        print(f"[{_now()}] 服务异常退出: {exc}")
        raise
    finally:
        print(f"[{_now()}] 后台静默服务已退出 (PID={my_pid})")
        _cleanup_pid(my_pid)


if __name__ == "__main__":
    main()
