# ContractGuard 一键关闭（本机服务：8501 网页 / 8000 API）
$ErrorActionPreference = "SilentlyContinue"
$root = Split-Path -Parent $PSScriptRoot

function Get-ListeningPids([int]$port) {
    $pids = @()
    try {
        $conns = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction Stop)
        foreach ($c in $conns) { $pids += [int]$c.OwningProcess }
    } catch {
        $lines = netstat -ano | Select-String -Pattern (":$port\s+.*LISTENING")
        foreach ($l in $lines) {
            $parts = ($l.ToString().Trim() -split "\s+")
            if ($parts.Length -ge 5) { $pids += [int]$parts[-1] }
        }
    }
    return @($pids | Select-Object -Unique)
}

$stopped = 0
foreach ($port in @(8501, 8000)) {
    foreach ($procId in (Get-ListeningPids $port)) {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $procId"
        $cmd = ""
        if ($proc -and $proc.CommandLine) { $cmd = $proc.CommandLine }
        if ($cmd -match "app[\\/]ui\.py|app[\\/]api\.py|app\.api:app") {
            & taskkill /PID $procId /T /F | Out-Null
            Write-Host "[ContractGuard] 已停止端口 $port 上的服务（PID $procId）。" -ForegroundColor Green
            $stopped++
        } else {
            Write-Host "[ContractGuard] 端口 $port 被其他程序占用（PID $procId），不是本项目启动的服务，已跳过。" -ForegroundColor Yellow
        }
    }
}

if ($stopped -eq 0) {
    Write-Host "[ContractGuard] 没有检测到本机正在运行的 ContractGuard 服务（端口 8501 / 8000 空闲）。"
} else {
    Start-Sleep -Milliseconds 500
    Write-Host "[ContractGuard] 本机服务已全部关闭。" -ForegroundColor Green
}
exit 0