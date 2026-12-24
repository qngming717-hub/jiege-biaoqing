# Windows PowerShell 5.1+ 兼容：自动探测宿主机真实局域网 IP（避开 Clash/WSL/VPN 虚拟网卡），
# 注入 HOST_LAN_IP 与 HOST_LAN_CANDIDATES 后启动 Docker Compose。
$ErrorActionPreference = "Stop"

Push-Location -LiteralPath $PSScriptRoot
try {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Write-Host "[错误] 未检测到 Docker。请先安装并启动 Docker Desktop，或直接双击 start.bat 使用本地 Python 运行。" -ForegroundColor Red
        exit 1
    }

    if (-not (Test-Path -LiteralPath "data")) {
        New-Item -ItemType Directory -Path "data" | Out-Null
    }

    $virtualPattern = 'vEthernet|WSL|Hyper-V|Docker|VMware|VMnet|VirtualBox|VBox|Clash|Mihomo|FlClash|Meta|Tailscale|WireGuard|ZeroTier|OpenVPN|Wintun|TAP|TUN|Loopback'
    $candidates = @()

    try {
        $ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop | Where-Object {
            $_.IPAddress -notmatch '^(127\.|169\.254\.|0\.|198\.1[89]\.|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.)'
        }
        foreach ($row in $ips) {
            $alias = [string]$row.InterfaceAlias
            $ip = [string]$row.IPAddress
            $isVirtual = $alias -match $virtualPattern
            $score = 50
            if ($isVirtual) { $score = 10 }
            else {
                if ($alias -match 'Wi-?Fi|WLAN|无线') { $score += 30 }
                elseif ($alias -match 'Ethernet|以太网') { $score += 25 }
                if ($ip -match '^192\.168\.') { $score += 20 }
                elseif ($ip -match '^10\.') { $score += 12 }
            }
            $candidates += [PSCustomObject]@{
                Alias = $alias
                IP = $ip
                IsVirtual = $isVirtual
                Score = $score
            }
        }
    } catch {
        Write-Host "[提示] 无法通过 Get-NetIPAddress 自动探测网卡，可在控制台手动输入局域网 IP。" -ForegroundColor Yellow
    }

    $sorted = $candidates | Sort-Object -Property @{Expression = "Score"; Descending = $true}, @{Expression = "IP"; Descending = $false}
    $preferred = $sorted | Where-Object { -not $_.IsVirtual } | Select-Object -First 1
    if ($preferred) {
        $env:HOST_LAN_IP = $preferred.IP
        Write-Host ("[局域网] 已识别首选宿主机 IP: {0} ({1})" -f $preferred.IP, $preferred.Alias) -ForegroundColor Green
    } else {
        Write-Host "[提示] 未自动识别到非虚拟局域网 IP，启动后请在控制台右侧手动填入电脑 IP。" -ForegroundColor Yellow
    }

    $candList = @()
    foreach ($c in $sorted) {
        $cleanAlias = ($c.Alias -replace '[,=]', ' ').Trim()
        $candList += ("{0}={1}" -f $cleanAlias, $c.IP)
    }
    if ($candList.Count -gt 0) {
        $env:HOST_LAN_CANDIDATES = ($candList -join ",")
    }

    $port = ""
    if ($env:PORT) {
        $port = $env:PORT.Trim()
    } elseif (Test-Path -LiteralPath ".env") {
        foreach ($line in Get-Content -LiteralPath ".env" -Encoding UTF8) {
            if ($line -match '^\s*PORT\s*=\s*(\d+)\s*$') {
                $port = $Matches[1]
            }
        }
    }
    if (-not $port) {
        $port = "8765"
    }

    Write-Host "[Docker] 正在构建并启动容器 douyin-to-wechat-sticker-local ..." -ForegroundColor Cyan
    docker compose up -d --build
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }

    Write-Host ""
    Write-Host ("启动完成！请在电脑浏览器打开: http://127.0.0.1:{0}/console" -f $port) -ForegroundColor Green
} finally {
    Pop-Location
}
