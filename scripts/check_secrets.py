"""Open-source release hygiene & secret scanner.

Run before every commit or GitHub release:
    python scripts/check_secrets.py
"""
from __future__ import annotations

import ipaddress
import re
import sys
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "data", "bin", "node_modules"}
TEXT_SUFFIXES = {
    ".py", ".js", ".cjs", ".mjs", ".json", ".html", ".css", ".md",
    ".yml", ".yaml", ".toml", ".txt", ".bat", ".sh", ".ps1", ".example", "",
}

IPV4_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")
SAFE_PUBLIC_DNS = {"8.8.8.8", "1.1.1.1", "223.5.5.5"}
# RFC 5737 documentation ranges & standard private/loopback/link-local/CGNAT/benchmarking ranges
ALLOWED_IP_NETS = [
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("255.255.255.255/32"),
]

FORBIDDEN_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("personal-windows-path", re.compile(r"[A-Za-z]:\\Users\\(?!<)[A-Za-z0-9._-]+", re.I)),
    ("personal-unix-path", re.compile(r"/(?:Users|home)/(?!<|appuser\b)[A-Za-z0-9._-]+/")),
    ("weak-default-secret", re.compile(r"change-me-(?:local-token|admin-password|wx-token)", re.I)),
    ("wechat-appid", re.compile(r"\bwx[0-9a-f]{16}\b")),
    ("private-tailnet-file", re.compile(r"admin-tailnet\.txt", re.I)),
    ("real-douyin-signed-cdn", re.compile(r"p\d+-sign\.douyinpic\.com/obj/tos-cn-o-\d+/[A-Za-z0-9_-]{16,}")),
    ("real-douyin-shortlink", re.compile(r"v\.douyin\.com/[A-Za-z0-9_-]{6,}(?<!mockShort)/")),
]


def is_allowed_ip(ip_str: str) -> bool:
    if ip_str in SAFE_PUBLIC_DNS:
        return True
    try:
        addr = ipaddress.IPv4Address(ip_str)
    except ValueError:
        return True  # e.g. version string like 537.36 or 130.0.0.0
    return any(addr in net for net in ALLOWED_IP_NETS)


def iter_repo_files(root: Path) -> List[Path]:
    files: List[Path] = []
    for path in sorted(root.rglob("*")):
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        if path.is_file():
            files.append(path)
    return files


def scan_repository(root: Path = ROOT) -> List[str]:
    findings: List[str] = []
    self_path = Path(__file__).resolve()

    for path in iter_repo_files(root):
        rel = path.relative_to(root).as_posix()

        # Check for accidental runtime/database artifacts outside data/
        if path.suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
            findings.append(f"[artifact] Unexpected database file tracked in repo tree: {rel}")
            continue
        if path.name in {".env", ".local-secrets.json"}:
            findings.append(f"[secret-file] Local secret file present in repo tree: {rel}")
            continue
        if path.stat().st_size > 2 * 1024 * 1024:
            findings.append(f"[large-file] File exceeds 2 MiB ({path.stat().st_size} bytes): {rel}")

        if path.resolve() == self_path:
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in {"Dockerfile", "LICENSE"}:
            continue

        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue

        for line_no, line in enumerate(text.splitlines(), start=1):
            for match in IPV4_RE.finditer(line):
                ip_val = match.group(1)
                prefix = line[max(0, match.start() - 16):match.start()]
                if re.search(r"(?:Chrome|Chromium|Edg|Safari|Firefox|Version)/$", prefix, re.I):
                    continue
                if not is_allowed_ip(ip_val):
                    findings.append(f"[public-ip] {rel}:{line_no} -> {ip_val}")

            for label, pattern in FORBIDDEN_PATTERNS:
                m = pattern.search(line)
                if m:
                    findings.append(f"[{label}] {rel}:{line_no} -> {m.group(0)}")

    return findings


def main() -> int:
    findings = scan_repository(ROOT)
    if findings:
        print(f"[FAILED] Found {len(findings)} security/hygiene issue(s):", file=sys.stderr)
        for item in findings:
            print("  - " + item, file=sys.stderr)
        return 1
    print("[OK] Secret & open-source hygiene scan passed with 0 issues.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
