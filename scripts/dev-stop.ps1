# MarkLens dev 통합 종료 (Windows)
#
# dev-start.ps1 이 기록한 PID 파일을 우선 사용하고, 없거나 부족하면
# 포트 8000/3000 리스너를 폴백으로 찾는다. uvicorn --reload 는 감시자+워커
# 2개 프로세스라 반드시 프로세스 트리째(taskkill /T) 종료한다.
#
# 사용: .\scripts\dev-stop.ps1

$ErrorActionPreference = "Continue"
$PidFile = Join-Path $PSScriptRoot ".dev-pids.json"
$killed = @()
# 개발 서버로 볼 수 있는 프로세스 이름. 이 밖의 프로세스는 종료하지 않는다(무관한 앱 보호).
$DevProcPattern = "^(python|node|cmd|npm)"

function Get-PortPids([int]$Port) {
    try {
        @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop |
            Select-Object -ExpandProperty OwningProcess -Unique)
    } catch { @() }
}

# ---- 1) PID 파일 기반 종료 ----
# PID 파일이 재부팅·비정상 종료로 남아 있으면 그 번호를 무관한 프로세스가 다시 받았을
# 수 있다. 그래서 이름이 개발 서버 계열이고 시작 시각이 기록(started)과 맞을 때만
# 트리째 종료하고, 아니면 건너뛴다. 건너뛴 실제 dev 서버는 아래 포트 기반 정리가 잡는다.
#
# dev-start.ps1 은 백엔드를 띄우고 /health 를 기다린 뒤(기본 최대 180초), node_modules 가
# 없으면 npm ci 를 거쳐 프론트를 띄우고 나서야 started 를 적는다. 그래서 우리 프로세스는
# started 보다 먼저, 10분 안쪽에 시작했어야 한다. started 는 초 단위로 잘려 적히므로
# 뒤쪽으로는 2초까지 허용한다.
$StartedFormat = "yyyy-MM-dd HH:mm:ss"
$MaxLeadMinutes = 10
$MaxLagSeconds = 2
if (Test-Path $PidFile) {
    $saved = Get-Content $PidFile -Raw | ConvertFrom-Json
    $started = $null
    if ($saved.started -is [datetime]) {
        $started = $saved.started
    } elseif ($saved.started) {
        try {
            $started = [datetime]::ParseExact([string]$saved.started, $StartedFormat,
                [System.Globalization.CultureInfo]::InvariantCulture)
        } catch { $started = $null }
    }
    foreach ($name in "backend", "frontend") {
        $procId = $saved.$name
        if (-not $procId) { continue }
        $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if ($null -eq $proc) { continue }
        if ($proc.ProcessName -notmatch $DevProcPattern) {
            Write-Host "[dev-stop] PID 파일의 $name PID $procId ($($proc.ProcessName)) 는 python/node 가 아니라 건너뜁니다."
            continue
        }
        # 권한 문제로 시작 시각을 못 읽으면 같은 프로세스인지 확인할 수 없으므로 건너뛴다.
        $procStart = $null
        try { $procStart = $proc.StartTime } catch { $procStart = $null }
        if ($null -eq $started -or $null -eq $procStart) {
            Write-Host "[dev-stop] PID 파일의 $name PID $procId ($($proc.ProcessName)) 는 시작 시각을 확인할 수 없어 건너뜁니다."
            continue
        }
        if ($procStart -gt $started.AddSeconds($MaxLagSeconds) -or
            $procStart -lt $started.AddMinutes(-$MaxLeadMinutes)) {
            Write-Host "[dev-stop] PID 파일의 $name PID $procId ($($proc.ProcessName)) 는 시작 시각 $($procStart.ToString($StartedFormat)) 이 기록($($started.ToString($StartedFormat)))과 맞지 않아 건너뜁니다."
            continue
        }
        taskkill /PID $procId /T /F 2>$null | Out-Null
        $killed += "$name (PID $procId)"
    }
    Remove-Item $PidFile -Force -Confirm:$false
}

# ---- 2) 포트 기반 폴백 (잔존 프로세스 정리) ----
foreach ($port in 8000, 3000) {
    foreach ($procId in (Get-PortPids $port)) {
        $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if ($null -eq $proc) { continue }
        # 안전장치: 개발 서버로 볼 수 있는 프로세스만 종료 (무관한 앱 보호)
        if ($proc.ProcessName -match $DevProcPattern) {
            taskkill /PID $procId /T /F 2>$null | Out-Null
            $killed += "포트 $port ($($proc.ProcessName), PID $procId)"
        } else {
            Write-Host "[dev-stop] 포트 $port 점유 PID $procId ($($proc.ProcessName)) 는 python/node 가 아니라 건너뜁니다."
        }
    }
}

if ($killed.Count -gt 0) {
    Write-Host "[dev-stop] 종료됨: $($killed -join ', ')"
} else {
    Write-Host "[dev-stop] 실행 중인 dev 프로세스가 없습니다."
}

# ---- 3) 포트 해제 확인 ----
Start-Sleep -Seconds 1
foreach ($port in 8000, 3000) {
    $left = Get-PortPids $port
    if ($left.Count -gt 0) {
        Write-Host "[주의] 포트 $port 가 아직 점유 중입니다 (PID: $($left -join ', '))."
    } else {
        Write-Host "[dev-stop] 포트 $port 해제 확인."
    }
}
