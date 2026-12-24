"""Zone 2 (Local-First): Cross-platform LAN IP discovery & virtual NIC filtering.

Avoids Clash/Mihomo TUN, Tailscale/WireGuard VPN, WSL/Hyper-V/Docker bridges, and VMware/VirtualBox
so phones on the same Wi-Fi reliably open the QR code on the first scan.
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

CLASH_NET = ipaddress.ip_network("198.18.0.0/15")
CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")  # Tailscale / Carrier-Grade NAT
APIPA_NET = ipaddress.ip_network("169.254.0.0/16")
NET_192 = ipaddress.ip_network("192.168.0.0/16")
NET_10 = ipaddress.ip_network("10.0.0.0/8")
NET_172 = ipaddress.ip_network("172.16.0.0/12")

CLASH_NAME_RE = re.compile(r"clash|mihomo|flclash|sing-?box|nekoray|metacube|\bmeta\b", re.I)
VPN_NAME_RE = re.compile(
    r"tailscale|wireguard|\bwg\d*\b|zerotier|openvpn|wintun|utun\d*|tun\d+|tap\d+|ppp|vpn|nordlynx|warp",
    re.I,
)
DOCKER_WSL_NAME_RE = re.compile(
    r"vethernet|wsl|hyper-?v|docker|podman|\bbr-[0-9a-f]+|veth|cni\d*|flannel|virbr",
    re.I,
)
VM_NAME_RE = re.compile(r"vmware|vmnet|virtualbox|vbox|host-only|parallels", re.I)
PHYSICAL_WIFI_RE = re.compile(r"wi-?fi|wlan|wireless|无线|^wlp|^en0$", re.I)
PHYSICAL_ETH_RE = re.compile(r"ethernet|以太网|本地连接|^eth\d+$|^enp|^eno|^ens", re.I)


@dataclass
class NetworkCandidate:
    ip: str
    interface: str
    is_virtual: bool
    category: str          # "wifi" | "ethernet" | "lan" | "clash" | "vpn" | "wsl_docker" | "vm" | "docker_env" | "custom"
    label: str             # Human-readable Chinese label for dropdown
    priority: int          # Higher is better
    source: str = "local"  # "local" | "env" | "custom" | "route"

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def is_running_in_docker() -> bool:
    return os.getenv("DOCKER_CONTAINER", "").strip().lower() in {"1", "true", "yes"} or Path("/.dockerenv").exists()


def is_valid_ipv4(value: str) -> bool:
    try:
        addr = ipaddress.IPv4Address((value or "").strip())
    except ValueError:
        return False
    return not (addr.is_loopback or addr.is_unspecified or addr.is_multicast or addr in APIPA_NET)


def classify_interface(interface: str, ip: str, *, default_route_ip: str = "", in_docker: bool = False) -> Optional[NetworkCandidate]:
    """Classify a single (interface, ip) pair and assign selection priority."""
    ip_str = (ip or "").strip()
    if not is_valid_ipv4(ip_str):
        return None
    addr = ipaddress.IPv4Address(ip_str)
    name = (interface or "").strip() or "未知网卡"

    # 1. Virtual / proxy checks (strictly deprioritized)
    if addr in CLASH_NET or CLASH_NAME_RE.search(name):
        return NetworkCandidate(
            ip=ip_str, interface=name, is_virtual=True, category="clash",
            label=f"{ip_str} · {name} [虚拟网卡: Clash/代理]", priority=10,
        )
    if addr in CGNAT_NET or VPN_NAME_RE.search(name):
        return NetworkCandidate(
            ip=ip_str, interface=name, is_virtual=True, category="vpn",
            label=f"{ip_str} · {name} [虚拟网卡: VPN/Tailscale]", priority=15,
        )
    if DOCKER_WSL_NAME_RE.search(name):
        return NetworkCandidate(
            ip=ip_str, interface=name, is_virtual=True, category="wsl_docker",
            label=f"{ip_str} · {name} [虚拟网卡: WSL/Docker/Hyper-V]", priority=12,
        )
    if VM_NAME_RE.search(name):
        return NetworkCandidate(
            ip=ip_str, interface=name, is_virtual=True, category="vm",
            label=f"{ip_str} · {name} [虚拟网卡: VMware/VirtualBox]", priority=14,
        )
    if in_docker and addr in NET_172:
        return NetworkCandidate(
            ip=ip_str, interface=name, is_virtual=True, category="wsl_docker",
            label=f"{ip_str} · {name} [容器桥接网段]", priority=8,
        )

    # 2. Physical / LAN scoring
    score = 60
    category = "lan"
    tag = "局域网"
    if PHYSICAL_WIFI_RE.search(name):
        score += 30
        category = "wifi"
        tag = "Wi-Fi"
    elif PHYSICAL_ETH_RE.search(name):
        score += 28
        category = "ethernet"
        tag = "以太网"

    if addr in NET_192:
        score += 20
    elif addr in NET_10:
        score += 14
    elif addr in NET_172:
        score += 6
    elif not addr.is_private:
        score -= 10

    if default_route_ip and ip_str == default_route_ip:
        score += 15

    return NetworkCandidate(
        ip=ip_str, interface=name, is_virtual=False, category=category,
        label=f"{ip_str} · {name} [{tag}]", priority=score,
    )


def _probe_default_route_ip() -> str:
    """Ask OS routing table which source IPv4 reaches the LAN/internet (sends no packets)."""
    for target in ("223.5.5.5", "8.8.8.8", "192.168.1.1"):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect((target, 80))
            ip = sock.getsockname()[0]
            if is_valid_ipv4(ip):
                return ip
        except OSError:
            continue
        finally:
            sock.close()
    return ""


def parse_windows_ipconfig(output: str) -> List[Tuple[str, str]]:
    """Parse English or Chinese `ipconfig` output into (adapter_name, ipv4) tuples."""
    pairs: List[Tuple[str, str]] = []
    current_adapter = ""
    adapter_re = re.compile(r"^([^\s].*?):\s*$")
    ipv4_re = re.compile(r"IPv4[^:：]*[:：]\s*(\d{1,3}(?:\.\d{1,3}){3})", re.I)

    for raw_line in (output or "").splitlines():
        line = raw_line.rstrip()
        if not line:
            continue
        if not raw_line[0].isspace():
            m = adapter_re.match(line)
            if m:
                current_adapter = m.group(1).strip()
            continue
        if current_adapter:
            m_ip = ipv4_re.search(line)
            if m_ip:
                pairs.append((current_adapter, m_ip.group(1)))
    return pairs


def parse_unix_ip_addr(output: str) -> List[Tuple[str, str]]:
    """Parse `ip -o -4 addr show` output into (iface, ipv4) tuples."""
    pairs: List[Tuple[str, str]] = []
    pat = re.compile(r"^\d+:\s+([^\s:]+)\s+inet\s+(\d{1,3}(?:\.\d{1,3}){3})/")
    for line in (output or "").splitlines():
        m = pat.match(line.strip())
        if m:
            pairs.append((m.group(1), m.group(2)))
    return pairs


def parse_macos_ifconfig(output: str) -> List[Tuple[str, str]]:
    """Parse BSD/macOS `ifconfig` output into (iface, ipv4) tuples."""
    pairs: List[Tuple[str, str]] = []
    current = ""
    iface_re = re.compile(r"^([A-Za-z0-9_.-]+):\s+flags=")
    inet_re = re.compile(r"^\s+inet\s+(\d{1,3}(?:\.\d{1,3}){3})\b")
    for line in (output or "").splitlines():
        m = iface_re.match(line)
        if m:
            current = m.group(1)
            continue
        if current:
            m_ip = inet_re.match(line)
            if m_ip:
                pairs.append((current, m_ip.group(1)))
    return pairs


def _collect_os_interfaces() -> List[Tuple[str, str]]:
    if sys.platform == "win32":
        try:
            proc = subprocess.run(
                ["ipconfig"], capture_output=True, timeout=4, check=False,
            )
            raw = proc.stdout or b""
            for enc in ("utf-8", "gbk", "mbcs"):
                try:
                    text = raw.decode(enc)
                    parsed = parse_windows_ipconfig(text)
                    if parsed:
                        return parsed
                except (UnicodeDecodeError, LookupError):
                    continue
            return parse_windows_ipconfig(raw.decode("utf-8", errors="replace"))
        except (OSError, subprocess.SubprocessError):
            return []

    # Linux: ip -o -4 addr show
    try:
        proc = subprocess.run(
            ["ip", "-o", "-4", "addr", "show"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=4, check=False,
        )
        if proc.returncode == 0:
            parsed = parse_unix_ip_addr(proc.stdout)
            if parsed:
                return parsed
    except (OSError, subprocess.SubprocessError):
        pass

    # macOS / BSD fallback: ifconfig
    try:
        proc = subprocess.run(
            ["ifconfig"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=4, check=False,
        )
        if proc.returncode == 0:
            return parse_macos_ifconfig(proc.stdout)
    except (OSError, subprocess.SubprocessError):
        pass

    return []


def rank_candidates(
    raw_pairs: Iterable[Tuple[str, str]],
    *,
    default_route_ip: str = "",
    env_host_ip: str = "",
    env_candidates: Sequence[str] = (),
    custom_ip: str = "",
    in_docker: bool = False,
) -> List[NetworkCandidate]:
    """Deduplicate, classify, and rank all IPv4 candidates."""
    by_ip: Dict[str, NetworkCandidate] = {}

    if is_valid_ipv4(custom_ip):
        c_ip = custom_ip.strip()
        by_ip[c_ip] = NetworkCandidate(
            ip=c_ip, interface="手动指定", is_virtual=False, category="custom",
            label=f"{c_ip} · 手动指定局域网 IP", priority=200, source="custom",
        )

    if is_valid_ipv4(env_host_ip):
        e_ip = env_host_ip.strip()
        if e_ip not in by_ip:
            by_ip[e_ip] = NetworkCandidate(
                ip=e_ip, interface="宿主机注入 (HOST_LAN_IP)", is_virtual=False, category="docker_env",
                label=f"{e_ip} · 宿主机局域网 IP [推荐]", priority=180, source="env",
            )

    for raw_c in env_candidates:
        if "=" in raw_c:
            iface_name, ip_val = raw_c.split("=", 1)
        else:
            iface_name, ip_val = "宿主机网卡", raw_c
        cand = classify_interface(iface_name, ip_val, default_route_ip=default_route_ip, in_docker=False)
        if cand and cand.ip not in by_ip:
            cand.source = "env"
            cand.priority += 40
            by_ip[cand.ip] = cand

    for iface, ip in raw_pairs:
        cand = classify_interface(iface, ip, default_route_ip=default_route_ip, in_docker=in_docker)
        if cand is None:
            continue
        existing = by_ip.get(cand.ip)
        if existing is None or cand.priority > existing.priority:
            by_ip[cand.ip] = cand

    if default_route_ip and default_route_ip not in by_ip:
        cand = classify_interface("默认路由网卡", default_route_ip, default_route_ip=default_route_ip, in_docker=in_docker)
        if cand:
            cand.source = "route"
            by_ip[cand.ip] = cand

    return sorted(by_ip.values(), key=lambda c: (-c.priority, c.ip))


def discover_lan_network(
    *,
    port: int,
    env_host_ip: str = "",
    env_candidates: Sequence[str] = (),
    selected_ip: str = "",
    custom_ip: str = "",
    in_docker: Optional[bool] = None,
    raw_pairs: Optional[Iterable[Tuple[str, str]]] = None,
    default_route_ip: Optional[str] = None,
) -> Dict[str, object]:
    """Return active LAN IP, candidate list, and Docker confirmation state."""
    docker_mode = is_running_in_docker() if in_docker is None else in_docker
    route_ip = _probe_default_route_ip() if default_route_ip is None else default_route_ip
    pairs = _collect_os_interfaces() if raw_pairs is None else list(raw_pairs)

    candidates = rank_candidates(
        pairs,
        default_route_ip=route_ip,
        env_host_ip=env_host_ip,
        env_candidates=env_candidates,
        custom_ip=custom_ip,
        in_docker=docker_mode,
    )

    candidate_ips = {c.ip for c in candidates}
    active_ip = ""
    if is_valid_ipv4(custom_ip):
        active_ip = custom_ip.strip()
    elif is_valid_ipv4(selected_ip) and selected_ip.strip() in candidate_ips:
        active_ip = selected_ip.strip()
    elif candidates:
        active_ip = candidates[0].ip

    has_real_lan = any(not c.is_virtual for c in candidates)
    lan_ip_needs_confirm = bool(
        docker_mode and not is_valid_ipv4(env_host_ip) and not is_valid_ipv4(custom_ip) and not has_real_lan
    )

    return {
        "active_ip": active_ip,
        "port": port,
        "in_docker": docker_mode,
        "lan_ip_needs_confirm": lan_ip_needs_confirm,
        "has_real_lan": has_real_lan,
        "candidates": [c.to_dict() for c in candidates],
    }
