"""Zone 2 (Local-First): One-time 6-digit pairing code for zero-config browser extension setup."""
from __future__ import annotations

import hmac
import re
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, Optional, Tuple

CODE_RE = re.compile(r"^[0-9]{6}$")


@dataclass
class _ActiveCode:
    code: str
    expires_at: float


class PairingManager:
    def __init__(self, ttl_seconds: int = 300) -> None:
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._active: Optional[_ActiveCode] = None
        self._failures: Deque[Tuple[float, str]] = deque()

    def create_code(self, ttl_seconds: Optional[int] = None) -> Dict[str, object]:
        ttl = ttl_seconds if ttl_seconds is not None else self.ttl_seconds
        now = time.time()
        code = f"{secrets.randbelow(1_000_000):06d}"
        with self._lock:
            self._active = _ActiveCode(code=code, expires_at=now + ttl)
        return {
            "code": code,
            "expires_at": now + ttl,
            "ttl_seconds": ttl,
        }

    def current_status(self) -> Optional[Dict[str, object]]:
        now = time.time()
        with self._lock:
            if self._active is None or self._active.expires_at <= now:
                self._active = None
                return None
            return {
                "code": self._active.code,
                "expires_at": self._active.expires_at,
                "remaining_seconds": max(0, int(self._active.expires_at - now)),
            }

    def exchange(self, submitted_code: str, client_ip: str = "") -> Tuple[bool, str]:
        """Atomically verify and consume a pairing code with rolling 60s brute-force protection."""
        now_mono = time.monotonic()
        now_wall = time.time()
        clean = (submitted_code or "").strip()

        with self._lock:
            while self._failures and self._failures[0][0] <= now_mono - 60:
                self._failures.popleft()
            ip_fails = sum(1 for _, host in self._failures if host == client_ip)
            if len(self._failures) >= 50 or ip_fails >= 10:
                return False, "尝试次数过多，请 1 分钟后再试"

            if not CODE_RE.fullmatch(clean):
                self._failures.append((now_mono, client_ip))
                return False, "配对码格式无效，请输入 6 位数字"

            if self._active is None or self._active.expires_at <= now_wall:
                self._active = None
                self._failures.append((now_mono, client_ip))
                return False, "配对码已过期，请在电脑控制台重新生成"

            if not hmac.compare_digest(self._active.code, clean):
                self._failures.append((now_mono, client_ip))
                return False, "配对码错误，请核对后重试"

            self._active = None
            return True, ""
