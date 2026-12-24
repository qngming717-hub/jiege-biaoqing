from __future__ import annotations

from backend.local.network import (
    discover_lan_network,
    parse_macos_ifconfig,
    parse_unix_ip_addr,
    parse_windows_ipconfig,
)


def test_filters_clash_vpn_wsl_vmware_and_prefers_real_wifi():
    raw_pairs = [
        ("Meta", "198.18.0.1"),
        ("Tailscale", "100.88.12.34"),
        ("vEthernet (WSL (Hyper-V firewall))", "172.24.160.1"),
        ("VMware Network Adapter VMnet8", "192.168.145.1"),
        ("Ethernet adapter DockerNAT", "10.0.75.1"),
        ("Wireless LAN adapter Wi-Fi", "192.168.31.88"),
        ("Loopback Pseudo-Interface 1", "127.0.0.1"),
        ("APIPA Adapter", "169.254.12.34"),
    ]
    net = discover_lan_network(
        port=8765,
        raw_pairs=raw_pairs,
        default_route_ip="192.168.31.88",
        in_docker=False,
    )
    assert net["active_ip"] == "192.168.31.88"
    assert net["has_real_lan"] is True
    assert net["lan_ip_needs_confirm"] is False

    by_ip = {c["ip"]: c for c in net["candidates"]}
    assert "127.0.0.1" not in by_ip
    assert "169.254.12.34" not in by_ip
    assert by_ip["192.168.31.88"]["is_virtual"] is False
    assert by_ip["198.18.0.1"]["is_virtual"] is True
    assert by_ip["100.88.12.34"]["is_virtual"] is True
    assert by_ip["172.24.160.1"]["is_virtual"] is True
    assert by_ip["192.168.145.1"]["is_virtual"] is True
    assert net["candidates"][0]["ip"] == "192.168.31.88"


def test_docker_bridge_triggers_confirm_until_host_lan_ip_or_custom_ip():
    bridge_only = [("eth0", "172.18.0.2")]
    unconfigured = discover_lan_network(
        port=8765,
        raw_pairs=bridge_only,
        default_route_ip="172.18.0.2",
        in_docker=True,
    )
    assert unconfigured["in_docker"] is True
    assert unconfigured["lan_ip_needs_confirm"] is True
    assert unconfigured["has_real_lan"] is False

    injected = discover_lan_network(
        port=8765,
        raw_pairs=bridge_only,
        default_route_ip="172.18.0.2",
        env_host_ip="192.168.1.50",
        env_candidates=("WLAN=192.168.1.50", "Clash=198.18.0.1"),
        in_docker=True,
    )
    assert injected["active_ip"] == "192.168.1.50"
    assert injected["lan_ip_needs_confirm"] is False

    custom = discover_lan_network(
        port=8765,
        raw_pairs=bridge_only,
        default_route_ip="172.18.0.2",
        env_host_ip="192.168.1.50",
        custom_ip="10.0.0.99",
        in_docker=True,
    )
    assert custom["active_ip"] == "10.0.0.99"
    assert custom["lan_ip_needs_confirm"] is False


def test_parses_windows_chinese_english_and_unix_interfaces():
    win_cn = """
Windows IP 配置

无线局域网适配器 WLAN:

   连接特定的 DNS 后缀 . . . . . . . :
   IPv4 地址 . . . . . . . . . . . . : 192.168.50.12(首选)

以太网适配器 vEthernet (WSL):

   IPv4 地址 . . . . . . . . . . . . : 172.22.0.1
"""
    assert parse_windows_ipconfig(win_cn) == [
        ("无线局域网适配器 WLAN", "192.168.50.12"),
        ("以太网适配器 vEthernet (WSL)", "172.22.0.1"),
    ]

    linux_out = (
        "1: lo    inet 127.0.0.1/8 scope host lo\n"
        "2: wlp3s0    inet 192.168.2.44/24 brd 192.168.2.255 scope global dynamic wlp3s0\n"
        "3: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0\n"
    )
    assert parse_unix_ip_addr(linux_out) == [
        ("lo", "127.0.0.1"),
        ("wlp3s0", "192.168.2.44"),
        ("docker0", "172.17.0.1"),
    ]

    mac_out = "en0: flags=8863<UP>\n\tinet 192.168.10.22 netmask 0xffffff00\nutun3: flags=8051<UP>\n\tinet 198.18.0.1 --> 198.18.0.1\n"
    assert parse_macos_ifconfig(mac_out) == [("en0", "192.168.10.22"), ("utun3", "198.18.0.1")]
