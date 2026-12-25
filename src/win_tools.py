from __future__ import annotations

import ctypes
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent.parent
PID_PATH = BASE_DIR / "data" / "server.pid"
PORT = 8765
RULE_NAME = "USMarketIntel-8765"
SHORTCUT_NAME = "美股AI情报后台服务.lnk"


def _is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _run_bytes(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True)


def cmd_firewall() -> int:
    if not _is_admin():
        print("[提示] 请右键点击本文件，选择「以管理员身份运行」后再试！")
        print("原因：放行 Windows 防火墙 TCP 8765 入站端口需要管理员权限。")
        return 1

    print("正在放行 Windows 防火墙 TCP 8765 端口（供同一 Wi-Fi 下的手机访问）...")
    _run_bytes(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={RULE_NAME}"])
    res = _run_bytes(
        [
            "netsh",
            "advfirewall",
            "firewall",
            "add",
            "rule",
            f"name={RULE_NAME}",
            "dir=in",
            "action=allow",
            "protocol=TCP",
            f"localport={PORT}",
            "profile=private,public",
        ]
    )
    if res.returncode != 0:
        err = (res.stderr or res.stdout or b"").decode("gbk", errors="replace").strip()
        print(f"[失败] 添加防火墙规则失败：{err}")
        return 1

    print("[成功] 已放行 TCP 8765 入站访问！")
    sys.path.insert(0, str(BASE_DIR))
    from src.config import detect_lan_ip

    lan_ip = detect_lan_ip()
    if lan_ip:
        print(f"手机连接同一 Wi-Fi 后打开：http://{lan_ip}:{PORT}")
    else:
        print("请确认已连接 Wi-Fi 后查看本机 IPv4 地址。")
    print("提示：在手机浏览器中打开后，点菜单「添加到主屏幕」即可像独立 App 一样全屏打开！")
    return 0


def cmd_stop() -> int:
    print(f"正在停止美股 AI 情报后台服务（端口 {PORT}）...")
    pids: set[int] = set()

    if PID_PATH.exists():
        try:
            old_pid = int(PID_PATH.read_text(encoding="utf-8").strip())
            if old_pid > 0:
                pids.add(old_pid)
        except Exception:
            pass

    res = _run_bytes(["netstat", "-ano"])
    text = (res.stdout or b"").decode("ascii", errors="replace")
    needle = f":{PORT} "
    for line in text.splitlines():
        if needle in line and "LISTENING" in line:
            parts = line.split()
            if parts and parts[-1].isdigit():
                pids.add(int(parts[-1]))

    killed = 0
    for pid in sorted(pids):
        kr = _run_bytes(["taskkill", "/PID", str(pid), "/F"])
        if kr.returncode == 0:
            killed += 1

    try:
        PID_PATH.unlink(missing_ok=True)
    except Exception:
        pass

    if killed:
        print(f"[完成] 已停止后台服务（共结束 {killed} 个进程）。")
    else:
        print("[提示] 当前没有正在运行的后台服务。")
    return 0


def _get_startup_dir() -> Path:
    ps = "[Environment]::GetFolderPath('Startup')"
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True,
    )
    out = (res.stdout or b"").decode("utf-8", errors="replace").strip()
    if out:
        return Path(out)
    # 兜底 GBK 解码
    out_gbk = (res.stdout or b"").decode("gbk", errors="replace").strip()
    return Path(out_gbk)


def cmd_autostart_on() -> int:
    print("正在配置开机自动启动（后台静默隐藏，无黑框）...")
    pyw = BASE_DIR / ".venv" / "Scripts" / "pythonw.exe"
    script = BASE_DIR / "src" / "silent_launch.py"
    if not pyw.exists():
        print(f"[失败] 未找到：{pyw}")
        return 1

    ps_script = (
        "$base = $env:USM_BASE; "
        "$startup = [Environment]::GetFolderPath('Startup'); "
        "$lnk = Join-Path $startup $env:USM_LNK; "
        "$ws = New-Object -ComObject WScript.Shell; "
        "$sc = $ws.CreateShortcut($lnk); "
        "$sc.TargetPath = Join-Path $base '.venv\\Scripts\\pythonw.exe'; "
        "$sc.Arguments = '\"' + (Join-Path $base 'src\\silent_launch.py') + '\"'; "
        "$sc.WorkingDirectory = $base; "
        "$sc.WindowStyle = 7; "
        "$sc.Description = $env:USM_DESC; "
        "$sc.Save(); "
        "Write-Output $lnk"
    )
    import os

    env = os.environ.copy()
    env["USM_BASE"] = str(BASE_DIR)
    env["USM_LNK"] = SHORTCUT_NAME
    env["USM_DESC"] = "美股 AI 情报系统后台静默服务（自动轮询与飞书推送）"
    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        env=env,
        capture_output=True,
    )
    if res.returncode != 0:
        err = (res.stderr or b"").decode("gbk", errors="replace").strip()
        print(f"[失败] 创建开机自启快捷方式失败：{err}")
        return 1

    lnk_path = _get_startup_dir() / SHORTCUT_NAME
    print(f"[成功] 已创建开机自启快捷方式：{lnk_path}")
    print(f"启动目标：{pyw} \"{script}\"")
    print("以后电脑开机登录时会自动在后台静默启动，不弹黑框、不占任务栏。")
    return 0


def cmd_autostart_off() -> int:
    lnk_path = _get_startup_dir() / SHORTCUT_NAME
    if lnk_path.exists():
        lnk_path.unlink(missing_ok=True)
        print("[成功] 已取消开机自动启动。")
    else:
        print("[提示] 当前未配置开机自动启动。")
    return 0


def cmd_fix_hosts() -> int:
    if not _is_admin():
        print("[提示] 请右键点击本文件，选择「以管理员身份运行」后再试！")
        print("原因：修改 C:\\Windows\\System32\\drivers\\etc\\hosts 并刷新 DNS 需要管理员权限。")
        return 1

    from datetime import datetime

    hosts_path = Path(r"C:\Windows\System32\drivers\etc\hosts")
    if not hosts_path.exists():
        print(f"[失败] 未找到 hosts 文件：{hosts_path}")
        return 1

    raw = hosts_path.read_bytes()
    encoding = "utf-8"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        encoding = "gbk"
        text = raw.decode("gbk", errors="replace")

    data_dir = BASE_DIR / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bak_path = data_dir / f"hosts.bak.{ts}"
    bak_path.write_bytes(raw)

    new_lines: list[str] = []
    disabled_count = 0
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            parts = stripped.split()
            if len(parts) >= 2 and parts[0] == "127.0.0.1" and any("github" in tok.lower() for tok in parts[1:]):
                new_lines.append(f"# [disabled-by-usm] {line}")
                disabled_count += 1
                continue
        new_lines.append(line)

    if disabled_count == 0:
        print("[提示] 未发现指向 127.0.0.1 的未注释 GitHub 记录，无需修改。")
        return 0

    newline = "\r\n" if b"\r\n" in raw else "\n"
    updated = newline.join(new_lines) + (newline if text.endswith(("\r\n", "\n")) else "")
    hosts_path.write_bytes(updated.encode(encoding))

    _run_bytes(["ipconfig", "/flushdns"])
    print(f"[成功] 已注释掉 {disabled_count} 条残留的 127.0.0.1 GitHub 加速记录，并已刷新 DNS 缓存！")
    print(f"原文件已备份至：{bak_path}")
    print("现在可以回到对话框告诉我「清好了」，我继续帮你上传 GitHub！")
    return 0


def main() -> None:
    if len(sys.argv) < 2:
        print("用法：python src/win_tools.py [firewall|stop|autostart-on|autostart-off|fix-hosts]")
        sys.exit(2)
    action = sys.argv[1].strip().lower()
    handlers = {
        "firewall": cmd_firewall,
        "stop": cmd_stop,
        "autostart-on": cmd_autostart_on,
        "autostart-off": cmd_autostart_off,
        "fix-hosts": cmd_fix_hosts,
    }
    fn = handlers.get(action)
    if fn is None:
        print(f"未知操作：{action}")
        sys.exit(2)
    sys.exit(fn())


if __name__ == "__main__":
    main()
