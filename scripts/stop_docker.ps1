param([switch]$QuitDesktop)
# ContractGuard Docker 一键关闭（停止并移除容器，数据卷保留）
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Test-Docker {
    try {
        docker info *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "[ContractGuard] 未找到 docker 命令，跳过容器关闭。"
} elseif (Test-Docker) {
    & docker compose down
    if ($LASTEXITCODE -eq 0) {
        Write-Host "[ContractGuard] 已停止并移除 ContractGuard 容器（data / uploads 数据卷保留）。" -ForegroundColor Green
    } else {
        Write-Host "[ContractGuard] docker compose down 返回错误，请查看上方输出。" -ForegroundColor Yellow
    }
} else {
    Write-Host "[ContractGuard] Docker 引擎未在运行，无需停止容器。"
}

if ($QuitDesktop) {
    $dd = Get-Process -Name "Docker Desktop" -ErrorAction SilentlyContinue
    if ($dd) {
        $dd | Stop-Process -Force -ErrorAction SilentlyContinue
        Write-Host "[ContractGuard] 已退出 Docker Desktop。" -ForegroundColor Green
    } else {
        Write-Host "[ContractGuard] Docker Desktop 未在运行。"
    }
} else {
    Write-Host "[ContractGuard] 提示：Docker Desktop 仍在后台运行；如需同时退出它释放内存，可运行：docker-stop.bat -QuitDesktop"
}
exit 0