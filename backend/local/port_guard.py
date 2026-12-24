"""Zone 2 (Local-First): Cleanly replace stale local backend.main instances holding the target port."""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple


def is_port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((host, port)) == 0


def find_listening_pids_windows(port: int) -> List[int]:
    try:
        out = subprocess.check_output(
            ["netstat", "-ano", "-p", "tcp"],
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=5,
        )
    except Exception:
        return []

    pids: List[int] = []
    pat = re.compile(rf"^\s*TCP\s+\S+:{port}\s+\S+\s+LISTENING\s+(\d+)\s*$", re.IGNORECASE)
    for line in out.splitlines():
        m = pat.match(line)
        if m:
            pid = int(m.group(1))
            if pid > 0 and pid != os.getpid() and pid not in pids:
                pids.append(pid)
    return pids


def inspect_windows_process(pid: int) -> Optional[Dict[str, object]]:
    ps_cmd = (
        f"$p = Get-CimInstance Win32_Process -Filter 'ProcessId={pid}'; "
        "if ($p) { [pscustomobject]@{pid=$p.ProcessId; ppid=$p.ParentProcessId; "
        "name=$p.Name; exe=$p.ExecutablePath; cmd=$p.CommandLine} | ConvertTo-Json -Compress }"
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=6,
        ).strip()
        if not out:
            return None
        return json.loads(out)
    except Exception:
        return None


def _is_our_backend_process(info: Optional[Dict[str, object]], project_root: Path) -> bool:
    if not info:
        return False
    cmd = str(info.get("cmd") or "")
    exe = str(info.get("exe") or "")
    if "backend.main" not in cmd:
        return False
    root_norm = str(project_root.resolve()).lower()
    if root_norm in exe.lower() or root_norm in cmd.lower():
        return True
    # Windows Store Python venv launches child python3.x.exe whose parent is <project>/.venv/Scripts/python.exe
    ppid = info.get("ppid")
    if isinstance(ppid, int) and ppid > 0:
        parent = inspect_windows_process(ppid)
        if parent:
            p_exe = str(parent.get("exe") or "").lower()
            p_cmd = str(parent.get("cmd") or "").lower()
            if root_norm in p_exe or root_norm in p_cmd:
                return True
    return False


def ensure_port_ready(port: int, project_root: Path) -> Tuple[bool, str]:
    """Return (ok, message). Automatically restarts stale instances of THIS project on Windows."""
    if not is_port_in_use(port):
        return True, f"port {port} is free"

    if sys.platform != "win32":
        return False, f"端口 {port} 已被占用，请先关闭旧进程或在 .env 修改 PORT。"

    pids = find_listening_pids_windows(port)
    if not pids:
        return False, f"端口 {port} 已被占用，请关闭占用程序或在 .env 修改 PORT 后重试。"

    kill_targets: List[int] = []
    foreign_pids: List[str] = []
    for pid in pids:
        info = inspect_windows_process(pid)
        if _is_our_backend_process(info, project_root):
            kill_targets.append(pid)
            ppid = info.get("ppid") if info else None
            if isinstance(ppid, int) and ppid > 0:
                parent = inspect_windows_process(ppid)
                if parent and "backend.main" in str(parent.get("cmd") or "") and ppid not in kill_targets:
                    kill_targets.append(ppid)
        else:
            name = str((info or {}).get("name") or "unknown")
            foreign_pids.append(f"{name}(PID {pid})")

    if foreign_pids and not kill_targets:
        return (
            False,
            f"端口 {port} 已被其他程序占用: {', '.join(foreign_pids)}。请关闭该程序或在 .env 中修改 PORT。",
        )

    for pid in kill_targets:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if not is_port_in_use(port):
            return True, f"已自动停止旧版后端进程 ({', '.join(map(str, kill_targets))}) 并释放端口 {port}"
        time.sleep(0.2)

    return False, f"旧进程停止后端口 {port} 仍未释放，请手动关闭旧的黑色启动窗口后重试。"


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: python -m backend.local.port_guard <port>", file=sys.stderr)
        return 2
    try:
        port = int(sys.argv[1])
    except ValueError:
        print(f"[错误] 无效端口号: {sys.argv[1]}", file=sys.stderr)
        return 2
    project_root = Path(__file__).resolve().parents[2]
    ok, msg = ensure_port_ready(port, project_root)
    if ok:
        if "已自动停止" in msg:
            print(f"[提示] {msg}")
        return 0
    print(f"[错误] {msg}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
