$ErrorActionPreference = "Stop"


# ==========================================================
# Local development configuration
# ==========================================================

$ProjectRoot = $PSScriptRoot
$PythonExe = if ($env:HIDATA_DEV_PYTHON) {
    $env:HIDATA_DEV_PYTHON
} else {
    Join-Path $ProjectRoot ".dev\venv\Scripts\python.exe"
}

$CeleryAppReference = (
    "applications.hidata_backend." +
    "hidata_common_backend.src.config." +
    "celery_app:celery_app"
)

$RuntimeDirectory = Join-Path `
    $ProjectRoot `
    ".runtime"

$CeleryGenerationPidFile = Join-Path `
    $RuntimeDirectory `
    "celery-generation.pid"

$CeleryMaintenancePidFile = Join-Path `
    $RuntimeDirectory `
    "celery-maintenance.pid"

$CeleryBeatPidFile = Join-Path `
    $RuntimeDirectory `
    "celery-beat.pid"

$WorkerShutdownTimeoutSeconds = 1900

$GenerationWorkerMarker = "--queues=generation"
$MaintenanceWorkerMarker = "--queues=maintenance"

$AiendMarker = (
    "applications.hidata_aiend." +
    "src.main:app"
)

$BackendMarker = (
    "applications.hidata_backend." +
    "hidata_common_backend.src.main:app"
)

$CanvasBackendMarker = (
    "applications.hidata_backend." +
    "hidata_canvas_backend.src.main:app"
)

# ==========================================================
# Common functions
# ==========================================================

function Remove-PidFile {
    param(
        [Parameter(Mandatory = $true)]
        [string]$PidFile
    )

    if (
        Test-Path `
            -LiteralPath $PidFile `
            -PathType Leaf
    ) {
        Remove-Item `
            -LiteralPath $PidFile `
            -Force `
            -ErrorAction SilentlyContinue
    }
}


function Test-CommandMarker {
    param(
        [AllowNull()]
        [string]$CommandLine,

        [Parameter(Mandatory = $true)]
        [string]$Marker
    )

    if (
        [string]::IsNullOrWhiteSpace(
            $CommandLine
        )
    ) {
        return $false
    }

    return (
        $CommandLine.IndexOf(
            $Marker,
            [StringComparison]::OrdinalIgnoreCase
        ) -ge 0
    )
}


function Get-PythonProcessesByMarker {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Marker
    )

    $processes = Get-CimInstance `
        -ClassName Win32_Process `
        -Filter "Name = 'python.exe'" `
        -ErrorAction SilentlyContinue

    return @(
        $processes |
            Where-Object {
                Test-CommandMarker `
                    -CommandLine (
                        [string]$_.CommandLine
                    ) `
                    -Marker $Marker
            }
    )
}


function Get-CeleryWorkerProcesses {
    $processes = Get-CimInstance `
        -ClassName Win32_Process `
        -Filter "Name = 'python.exe'" `
        -ErrorAction SilentlyContinue

    return @(
        $processes |
            Where-Object {
                $commandLine = (
                    [string]$_.CommandLine
                )

                $isCurrentApp = (
                    Test-CommandMarker `
                        -CommandLine $commandLine `
                        -Marker $CeleryAppReference
                )

                $isGeneration = (
                    Test-CommandMarker `
                        -CommandLine $commandLine `
                        -Marker $GenerationWorkerMarker
                )

                $isMaintenance = (
                    Test-CommandMarker `
                        -CommandLine $commandLine `
                        -Marker $MaintenanceWorkerMarker
                )

                (
                    $isCurrentApp `
                    -and (
                        $isGeneration `
                        -or $isMaintenance
                    )
                )
            }
    )
}


function Stop-ProcessesByMarker {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ServiceName,

        [Parameter(Mandatory = $true)]
        [string]$Marker
    )

    $processes = (
        Get-PythonProcessesByMarker `
            -Marker $Marker
    )

    if ($processes.Count -eq 0) {
        Write-Host (
            "[OK] {0} is not running." -f
            $ServiceName
        ) -ForegroundColor Green

        return
    }

    foreach ($process in $processes) {
        Write-Host (
            "[STOP] {0}, PID={1}" -f
            $ServiceName,
            $process.ProcessId
        ) -ForegroundColor Yellow

        Stop-Process `
            -Id $process.ProcessId `
            -ErrorAction SilentlyContinue
    }

    Start-Sleep -Milliseconds 500

    Write-Host (
        "[OK] {0} stopped." -f
        $ServiceName
    ) -ForegroundColor Green
}


function Stop-CeleryBeat {
    Write-Host "[CHECK] Celery Beat" `
        -ForegroundColor Yellow

    $beatProcesses = (
        Get-PythonProcessesByMarker `
            -Marker " beat "
    ) |
        Where-Object {
            Test-CommandMarker `
                -CommandLine (
                    [string]$_.CommandLine
                ) `
                -Marker $CeleryAppReference
        }

    foreach ($process in $beatProcesses) {
        Write-Host (
            "[STOP] Celery Beat, PID={0}" -f
            $process.ProcessId
        ) -ForegroundColor Yellow

        Stop-Process `
            -Id $process.ProcessId `
            -ErrorAction SilentlyContinue
    }

    Start-Sleep -Milliseconds 500

    Remove-PidFile `
        -PidFile $CeleryBeatPidFile

    if (
        Test-Path `
            -LiteralPath $RuntimeDirectory `
            -PathType Container
    ) {
        Get-ChildItem `
            -LiteralPath $RuntimeDirectory `
            -Filter "celerybeat-schedule*" `
            -File `
            -ErrorAction SilentlyContinue |
            Remove-Item `
                -Force `
                -ErrorAction SilentlyContinue
    }

    Write-Host "[OK] Celery Beat stopped." `
        -ForegroundColor Green
}


function Stop-CeleryWorkersGracefully {
    Write-Host "[CHECK] Celery Workers" `
        -ForegroundColor Yellow

    $workers = Get-CeleryWorkerProcesses

    if ($workers.Count -eq 0) {
        Remove-PidFile `
            -PidFile $CeleryGenerationPidFile

        Remove-PidFile `
            -PidFile $CeleryMaintenancePidFile

        Write-Host (
            "[OK] Celery Workers are not running."
        ) -ForegroundColor Green

        return
    }

    $machineName = (
        [System.Environment]::MachineName
    )

    $destination = (
        "generation@{0},maintenance@{0}" -f
        $machineName
    )

    Write-Host (
        "[STOP] Sending warm shutdown to: {0}" -f
        $destination
    ) -ForegroundColor Yellow

    & $PythonExe `
        -m celery `
        -A $CeleryAppReference `
        control shutdown `
        --destination=$destination `
        --timeout=10

    $deadline = (
        Get-Date
    ).AddSeconds(
        $WorkerShutdownTimeoutSeconds
    )

    while ((Get-Date) -lt $deadline) {
        $workers = Get-CeleryWorkerProcesses

        if ($workers.Count -eq 0) {
            Remove-PidFile `
                -PidFile $CeleryGenerationPidFile

            Remove-PidFile `
                -PidFile $CeleryMaintenancePidFile

            Write-Host (
                "[OK] Celery Workers stopped safely."
            ) -ForegroundColor Green

            return
        }

        Write-Host (
            "[WAIT] Waiting for {0} Celery Worker process(es)..." -f
            $workers.Count
        ) -ForegroundColor Yellow

        Start-Sleep -Seconds 2
    }

    throw (
        "Celery Workers did not stop within {0} seconds. " +
        "Backend and AIEND were left running " +
        "to protect active generation tasks."
    ) -f $WorkerShutdownTimeoutSeconds
}


function Close-ServiceWindows {
    $windowTitles = @(
        "AIEND :8000",
        "BACKEND :8001",
        "Canvas Backend :8002",
        "Celery Generation Worker",
        "Celery Maintenance Worker",
        "Celery Beat"
    )

    $powershellProcesses = Get-Process `
        -Name "powershell" `
        -ErrorAction SilentlyContinue

    foreach ($process in $powershellProcesses) {
        if (
            $windowTitles -contains
            $process.MainWindowTitle
        ) {
            $null = $process.CloseMainWindow()
        }
    }

    Start-Sleep -Milliseconds 500

    $powershellProcesses = Get-Process `
        -Name "powershell" `
        -ErrorAction SilentlyContinue

    foreach ($process in $powershellProcesses) {
        if (
            $windowTitles -contains
            $process.MainWindowTitle
        ) {
            Stop-Process `
                -Id $process.Id `
                -ErrorAction SilentlyContinue
        }
    }
}


# ==========================================================
# Validation
# ==========================================================

Write-Host ""
Write-Host "========================================" `
    -ForegroundColor Cyan
Write-Host " Safe Development Shutdown" `
    -ForegroundColor Cyan
Write-Host "========================================" `
    -ForegroundColor Cyan
Write-Host ""

if (
    -not (
        Test-Path `
            -LiteralPath $ProjectRoot `
            -PathType Container
    )
) {
    throw (
        "Project root does not exist: {0}" -f
        $ProjectRoot
    )
}

if (
    -not (
        Test-Path `
            -LiteralPath $PythonExe `
            -PathType Leaf
    )
) {
    throw (
        "Python executable does not exist: {0}" -f
        $PythonExe
    )
}

Set-Location -LiteralPath $ProjectRoot


# ==========================================================
# Safe shutdown sequence
# ==========================================================

# Stop scheduler first so it cannot create new maintenance jobs.
Stop-CeleryBeat

Write-Host ""

# Warm shutdown waits for active AI generation tasks.
Stop-CeleryWorkersGracefully

Write-Host ""

# Workers are now stopped, so dependent services can stop.
Stop-ProcessesByMarker `
    -ServiceName "Canvas Backend" `
    -Marker $CanvasBackendMarker

Write-Host ""

Stop-ProcessesByMarker `
    -ServiceName "BACKEND" `
    -Marker $BackendMarker

Write-Host ""

Stop-ProcessesByMarker `
    -ServiceName "AIEND" `
    -Marker $AiendMarker

Write-Host ""

Remove-PidFile `
    -PidFile $CeleryGenerationPidFile

Remove-PidFile `
    -PidFile $CeleryMaintenancePidFile

Remove-PidFile `
    -PidFile $CeleryBeatPidFile

Close-ServiceWindows


# ==========================================================
# Summary
# ==========================================================

Write-Host "========================================" `
    -ForegroundColor Cyan
Write-Host " services stopped safely" `
    -ForegroundColor Cyan
Write-Host "========================================" `
    -ForegroundColor Cyan
Write-Host ""
