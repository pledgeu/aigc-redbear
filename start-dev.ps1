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

$AiendHost = "127.0.0.1"
$AiendPort = 8000

$BackendHost = "127.0.0.1"
$BackendPort = 8001

$CanvasBackendHost = "127.0.0.1"
$CanvasBackendPort = 8002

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

$CeleryBeatScheduleFile = Join-Path `
    $RuntimeDirectory `
    "celerybeat-schedule"


# ==========================================================
# Common functions
# ==========================================================

function Quote-PowerShellString {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Value
    )

    return (
        "'" +
        $Value.Replace("'", "''") +
        "'"
    )
}


function Remove-StalePidFile {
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


function Test-TcpPort {
    param(
        [Parameter(Mandatory = $true)]
        [string]$HostName,

        [Parameter(Mandatory = $true)]
        [int]$Port
    )

    $client = (
        [System.Net.Sockets.TcpClient]::new()
    )

    try {
        $connectTask = $client.ConnectAsync(
            $HostName,
            $Port
        )

        if (-not $connectTask.Wait(1000)) {
            return $false
        }

        return $client.Connected
    }
    catch {
        return $false
    }
    finally {
        $client.Dispose()
    }
}


function Test-HealthEndpoint {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Url
    )

    try {
        $response = Invoke-RestMethod `
            -Uri $Url `
            -Method Get `
            -TimeoutSec 2

        return $response.status -eq "ok"
    }
    catch {
        return $false
    }
}


function Wait-HealthEndpoint {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ServiceName,

        [Parameter(Mandatory = $true)]
        [string]$Url,

        [int]$TimeoutSeconds = 30
    )

    $deadline = (
        Get-Date
    ).AddSeconds(
        $TimeoutSeconds
    )

    while ((Get-Date) -lt $deadline) {
        if (
            Test-HealthEndpoint `
                -Url $Url
        ) {
            Write-Host (
                "[OK] {0} is ready: {1}" -f
                $ServiceName,
                $Url
            ) -ForegroundColor Green

            return
        }

        Start-Sleep -Milliseconds 500
    }

    throw (
        "{0} startup timed out. " +
        "Check its log window."
    ) -f $ServiceName
}


function Start-DevWindow {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Title,

        [Parameter(Mandatory = $true)]
        [string]$Command
    )

    $titleLiteral = Quote-PowerShellString `
        -Value $Title

    $projectRootLiteral = Quote-PowerShellString `
        -Value $ProjectRoot

    $childCommand = (
        '$Host.UI.RawUI.WindowTitle = ' +
        $titleLiteral +
        '; Set-Location -LiteralPath ' +
        $projectRootLiteral +
        '; ' +
        $Command
    )

    $encodedCommand = (
        [Convert]::ToBase64String(
            [Text.Encoding]::Unicode.GetBytes(
                $childCommand
            )
        )
    )

    Start-Process `
        -FilePath "powershell.exe" `
        -WindowStyle Hidden `
        -ArgumentList @(
            "-NoExit",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            $encodedCommand
        ) `
        -WorkingDirectory $ProjectRoot
}


function Start-HttpService {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ServiceName,

        [Parameter(Mandatory = $true)]
        [string]$WindowTitle,

        [Parameter(Mandatory = $true)]
        [string]$HostName,

        [Parameter(Mandatory = $true)]
        [int]$Port,

        [Parameter(Mandatory = $true)]
        [string]$HealthUrl,

        [Parameter(Mandatory = $true)]
        [string]$Command
    )

    if (
        Test-TcpPort `
            -HostName $HostName `
            -Port $Port
    ) {
        if (
            -not (
                Test-HealthEndpoint `
                    -Url $HealthUrl
            )
        ) {
            throw (
                "Port {0} is occupied by " +
                "another application."
            ) -f $Port
        }

        Write-Host (
            "[OK] {0} is already running." -f
            $ServiceName
        ) -ForegroundColor Green

        return
    }

    Start-DevWindow `
        -Title $WindowTitle `
        -Command $Command

    Wait-HealthEndpoint `
        -ServiceName $ServiceName `
        -Url $HealthUrl `
        -TimeoutSeconds 30
}


function Test-CeleryCommandLine {
    param(
        [Parameter(Mandatory = $true)]
        [string]$CommandLine,

        [Parameter(Mandatory = $true)]
        [string]$ExpectedCommandMarker
    )

    if (
        [string]::IsNullOrWhiteSpace(
            $CommandLine
        )
    ) {
        return $false
    }

    $appPosition = $CommandLine.IndexOf(
        $CeleryAppReference,
        [StringComparison]::OrdinalIgnoreCase
    )

    if ($appPosition -lt 0) {
        return $false
    }

    $markerPosition = $CommandLine.IndexOf(
        $ExpectedCommandMarker,
        [StringComparison]::OrdinalIgnoreCase
    )

    return $markerPosition -ge 0
}


function Test-PidFileProcessRunning {
    param(
        [Parameter(Mandatory = $true)]
        [string]$PidFile,

        [Parameter(Mandatory = $true)]
        [string]$ExpectedCommandMarker
    )

    if (
        Test-Path `
            -LiteralPath $PidFile `
            -PathType Leaf
    ) {
        $pidText = (
            Get-Content `
                -LiteralPath $PidFile `
                -Raw `
                -ErrorAction SilentlyContinue
        )

        if ($null -ne $pidText) {
            $pidText = $pidText.Trim()
        }

        $processId = 0

        $validPid = [int]::TryParse(
            $pidText,
            [ref]$processId
        )

        if ($validPid) {
            $process = Get-CimInstance `
                -ClassName Win32_Process `
                -Filter (
                    "ProcessId = {0}" -f
                    $processId
                ) `
                -ErrorAction SilentlyContinue

            if (
                $null -ne $process `
                -and (
                    Test-CeleryCommandLine `
                        -CommandLine (
                            [string]$process.CommandLine
                        ) `
                        -ExpectedCommandMarker (
                            $ExpectedCommandMarker
                        )
                )
            ) {
                return $true
            }
        }

        Remove-StalePidFile `
            -PidFile $PidFile
    }

    # A process may still be running even if its PID file
    # was removed or damaged. Scan Python processes before
    # starting another instance.
    $pythonProcesses = Get-CimInstance `
        -ClassName Win32_Process `
        -Filter "Name = 'python.exe'" `
        -ErrorAction SilentlyContinue

    foreach ($process in $pythonProcesses) {
        if (
            Test-CeleryCommandLine `
                -CommandLine (
                    [string]$process.CommandLine
                ) `
                -ExpectedCommandMarker (
                    $ExpectedCommandMarker
                )
        ) {
            return $true
        }
    }

    return $false
}


function Wait-CeleryProcess {
    param(
        [Parameter(Mandatory = $true)]
        [string]$PidFile,

        [Parameter(Mandatory = $true)]
        [string]$ExpectedCommandMarker,

        [Parameter(Mandatory = $true)]
        [string]$ServiceName,

        [int]$TimeoutSeconds = 30
    )

    $deadline = (
        Get-Date
    ).AddSeconds(
        $TimeoutSeconds
    )

    while ((Get-Date) -lt $deadline) {
        if (
            Test-PidFileProcessRunning `
                -PidFile $PidFile `
                -ExpectedCommandMarker (
                    $ExpectedCommandMarker
                )
        ) {
            Write-Host (
                "[OK] {0} is running." -f
                $ServiceName
            ) -ForegroundColor Green

            return
        }

        Start-Sleep -Milliseconds 500
    }

    throw (
        "{0} startup timed out. " +
        "Check its log window."
    ) -f $ServiceName
}


function Start-CeleryProcess {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ServiceName,

        [Parameter(Mandatory = $true)]
        [string]$WindowTitle,

        [Parameter(Mandatory = $true)]
        [string]$PidFile,

        [Parameter(Mandatory = $true)]
        [string]$ExpectedCommandMarker,

        [Parameter(Mandatory = $true)]
        [string]$Command
    )

    Write-Host (
        "[CHECK] {0}" -f
        $ServiceName
    ) -ForegroundColor Yellow

    if (
        Test-PidFileProcessRunning `
            -PidFile $PidFile `
            -ExpectedCommandMarker (
                $ExpectedCommandMarker
            )
    ) {
        Write-Host (
            "[OK] {0} is already running." -f
            $ServiceName
        ) -ForegroundColor Green

        return
    }

    Start-DevWindow `
        -Title $WindowTitle `
        -Command $Command

    Wait-CeleryProcess `
        -PidFile $PidFile `
        -ExpectedCommandMarker (
            $ExpectedCommandMarker
        ) `
        -ServiceName $ServiceName `
        -TimeoutSeconds 30
}

function Test-CeleryBrokerConnection {
    param(
        [Parameter(Mandatory = $true)]
        [string]$PythonExecutable
    )

    Write-Host (
        "[CHECK] Celery Broker authentication"
    ) -ForegroundColor Yellow

    $probeCode = @"
import redis

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)

client = redis.Redis.from_url(
    settings.CELERY_BROKER_URL,
    socket_connect_timeout=3,
    socket_timeout=3,
    health_check_interval=30,
)

try:
    if client.ping() is not True:
        raise RuntimeError("Celery Broker PING did not return True")
finally:
    client.close()
"@

    $probeCode |
        & $PythonExecutable -

    if ($LASTEXITCODE -ne 0) {
        throw (
            "Celery Broker connection failed. " +
            "Check CELERY_BROKER_URL, " +
            "Redis username, password and database number."
        )
    }

    Write-Host (
        "[OK] Celery Broker authentication succeeded."
    ) -ForegroundColor Green
}


function Get-CeleryInspectOutput {
    param(
        [Parameter(Mandatory = $true)]
        [string]$InspectCommand,

        [int]$TimeoutSeconds = 3
    )

    # Celery inspect在暂时没有Worker响应时会写入stderr。
    # 这属于就绪轮询的正常结果，不能被全局Stop策略
    # 转换成终止脚本的PowerShell异常。
    $previousErrorActionPreference = (
        $ErrorActionPreference
    )

    try {
        $ErrorActionPreference = "Continue"

        $commandOutput = @(
            & $PythonExe `
                -m celery `
                -A $CeleryAppReference `
                inspect `
                $InspectCommand `
                --timeout=$TimeoutSeconds `
                2>&1
        )
    }
    finally {
        $ErrorActionPreference = (
            $previousErrorActionPreference
        )
    }

    return (
        $commandOutput |
            ForEach-Object {
                $_.ToString()
            } |
            Out-String
    )
}


function Test-CeleryWorkerPing {
    param(
        [Parameter(Mandatory = $true)]
        [string]$GenerationNodeName,

        [Parameter(Mandatory = $true)]
        [string]$MaintenanceNodeName
    )

    $pingOutput = Get-CeleryInspectOutput `
        -InspectCommand "ping" `
        -TimeoutSeconds 3

    if (
        [string]::IsNullOrWhiteSpace(
            $pingOutput
        )
    ) {
        return $false
    }

    $generationOnline = (
        $pingOutput.IndexOf(
            $GenerationNodeName,
            [StringComparison]::OrdinalIgnoreCase
        ) -ge 0
    )

    $maintenanceOnline = (
        $pingOutput.IndexOf(
            $MaintenanceNodeName,
            [StringComparison]::OrdinalIgnoreCase
        ) -ge 0
    )

    $pongCount = (
        [regex]::Matches(
            $pingOutput,
            "\bpong\b",
            [System.Text.RegularExpressions.RegexOptions]::IgnoreCase
        )
    ).Count

    return (
        $generationOnline `
        -and $maintenanceOnline `
        -and $pongCount -ge 2
    )
}


function Test-CeleryRegisteredTasks {
    param(
        [Parameter(Mandatory = $true)]
        [string]$GenerationNodeName,

        [Parameter(Mandatory = $true)]
        [string]$MaintenanceNodeName
    )

    $registeredOutput = Get-CeleryInspectOutput `
        -InspectCommand "registered" `
        -TimeoutSeconds 3

    if (
        [string]::IsNullOrWhiteSpace(
            $registeredOutput
        )
    ) {
        return $false
    }

    $generationOnline = (
        $registeredOutput.IndexOf(
            $GenerationNodeName,
            [StringComparison]::OrdinalIgnoreCase
        ) -ge 0
    )

    $maintenanceOnline = (
        $registeredOutput.IndexOf(
            $MaintenanceNodeName,
            [StringComparison]::OrdinalIgnoreCase
        ) -ge 0
    )

    $generationTaskRegistered = (
        $registeredOutput.IndexOf(
            "hidata.generation.execute",
            [StringComparison]::OrdinalIgnoreCase
        ) -ge 0
    )

    $recoveryTaskRegistered = (
        $registeredOutput.IndexOf(
            "hidata.generation.recover_dispatch",
            [StringComparison]::OrdinalIgnoreCase
        ) -ge 0
    )

    return (
        $generationOnline `
        -and $maintenanceOnline `
        -and $generationTaskRegistered `
        -and $recoveryTaskRegistered
    )
}


function Wait-CeleryWorkersReady {
    param(
        [int]$TimeoutSeconds = 45
    )

    $machineName = (
        [System.Environment]::MachineName
    )

    $generationNodeName = (
        "generation@{0}" -f
        $machineName
    )

    $maintenanceNodeName = (
        "maintenance@{0}" -f
        $machineName
    )

    Write-Host (
        "[CHECK] Celery Worker connectivity"
    ) -ForegroundColor Yellow

    $deadline = (
        Get-Date
    ).AddSeconds(
        $TimeoutSeconds
    )

    while ((Get-Date) -lt $deadline) {
        $workersResponding = (
            Test-CeleryWorkerPing `
                -GenerationNodeName $generationNodeName `
                -MaintenanceNodeName $maintenanceNodeName
        )

        if ($workersResponding) {
            Write-Host (
                "[OK] Celery Workers responded to ping."
            ) -ForegroundColor Green

            break
        }

        Start-Sleep -Milliseconds 1000
    }

    if (-not $workersResponding) {
        throw (
            "Celery Workers did not respond within {0} seconds. " +
            "A process may exist while still reconnecting to the Broker. " +
            "Check the Generation and Maintenance Worker windows."
        ) -f $TimeoutSeconds
    }

    Write-Host (
        "[CHECK] Celery task registration"
    ) -ForegroundColor Yellow

    $tasksRegistered = (
        Test-CeleryRegisteredTasks `
            -GenerationNodeName $generationNodeName `
            -MaintenanceNodeName $maintenanceNodeName
    )

    if (-not $tasksRegistered) {
        throw (
            "Celery task registration validation failed. " +
            "Required tasks: hidata.generation.execute and " +
            "hidata.generation.recover_dispatch."
        )
    }

    Write-Host (
        "[OK] Required Celery tasks are registered."
    ) -ForegroundColor Green
}


# ==========================================================
# Path validation
# ==========================================================

Write-Host ""
Write-Host "========================================" `
    -ForegroundColor Cyan
Write-Host " Local Development Launcher" `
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

$AiendMainFile = Join-Path `
    $ProjectRoot `
    "applications\hidata_aiend\src\main.py"

$BackendMainFile = Join-Path `
    $ProjectRoot `
    (
        "applications\hidata_backend\" +
        "hidata_common_backend\src\main.py"
    )

if (
    -not (
        Test-Path `
            -LiteralPath $AiendMainFile `
            -PathType Leaf
    )
) {
    throw (
        "AIEND entry file does not exist: {0}" -f
        $AiendMainFile
    )
}

if (
    -not (
        Test-Path `
            -LiteralPath $BackendMainFile `
            -PathType Leaf
    )
) {
    throw (
        "Backend entry file does not exist: {0}" -f
        $BackendMainFile
    )
}

New-Item `
    -ItemType Directory `
    -Path $RuntimeDirectory `
    -Force | Out-Null

Set-Location -LiteralPath $ProjectRoot

Write-Host (
    "Project: {0}" -f
    $ProjectRoot
)

Write-Host (
    "Python:  {0}" -f
    $PythonExe
)

Write-Host ""


# ==========================================================
# Dependency validation
# ==========================================================

Write-Host "[CHECK] Python dependencies" `
    -ForegroundColor Yellow

& $PythonExe `
    -c `
    (
        "import celery, django, fastapi, " +
        "redis, uvicorn; " +
        "print('Python dependencies: OK')"
    )

if ($LASTEXITCODE -ne 0) {
    throw (
        "Python dependency validation failed."
    )
}

Write-Host (
    "[OK] Python dependencies are available."
) -ForegroundColor Green

Write-Host ""

# ==========================================================
# Celery runtime configuration
# ==========================================================

Write-Host (
    "[CHECK] Celery runtime configuration"
) -ForegroundColor Yellow

$celeryConfigCode = @"
import json

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)

print(
    json.dumps(
        {
            "generation_queue": settings.CELERY_TASK_DEFAULT_QUEUE,
            "maintenance_queue": settings.CELERY_MAINTENANCE_QUEUE,
        }
    )
)
"@

$celeryConfigOutput = @(
    $celeryConfigCode |
        & $PythonExe -
)

if ($LASTEXITCODE -ne 0) {
    throw (
        "Unable to load Celery runtime configuration."
    )
}

$celeryConfigJson = (
    $celeryConfigOutput |
        Select-Object -Last 1
)

try {
    $celeryRuntimeConfig = (
        $celeryConfigJson |
            ConvertFrom-Json
    )
}
catch {
    throw (
        "Celery runtime configuration is not valid JSON."
    )
}

$CeleryGenerationQueue = (
    [string]$celeryRuntimeConfig.generation_queue
).Trim()

$CeleryMaintenanceQueue = (
    [string]$celeryRuntimeConfig.maintenance_queue
).Trim()

$validQueuePattern = "^[A-Za-z0-9._-]+$"

if (
    [string]::IsNullOrWhiteSpace(
        $CeleryGenerationQueue
    ) `
    -or $CeleryGenerationQueue -notmatch $validQueuePattern
) {
    throw (
        "CELERY_TASK_DEFAULT_QUEUE is empty or invalid."
    )
}

if (
    [string]::IsNullOrWhiteSpace(
        $CeleryMaintenanceQueue
    ) `
    -or $CeleryMaintenanceQueue -notmatch $validQueuePattern
) {
    throw (
        "CELERY_MAINTENANCE_QUEUE is empty or invalid."
    )
}

if (
    $CeleryGenerationQueue.Equals(
        $CeleryMaintenanceQueue,
        [StringComparison]::OrdinalIgnoreCase
    )
) {
    throw (
        "Generation and maintenance Celery queues must be different."
    )
}

Write-Host (
    "[OK] Generation queue: {0}" -f
    $CeleryGenerationQueue
) -ForegroundColor Green

Write-Host (
    "[OK] Maintenance queue: {0}" -f
    $CeleryMaintenanceQueue
) -ForegroundColor Green

Write-Host ""

# ==========================================================
# Check the broker configured for this installation.
# ==========================================================

Test-CeleryBrokerConnection `
    -PythonExecutable $PythonExe

Write-Host ""

# ==========================================================
# Command preparation
# ==========================================================

$pythonLiteral = Quote-PowerShellString `
    -Value $PythonExe

$aiendCommand = (
    "& {0} -u -m uvicorn " +
    "applications.hidata_aiend.src.main:app " +
    "--host {1} --port {2}"
) -f (
    $pythonLiteral,
    $AiendHost,
    $AiendPort
)

$backendCommand = (
    "& {0} -u -m uvicorn " +
    "applications.hidata_backend." +
    "hidata_common_backend.src.main:app " +
    "--host {1} --port {2}"
) -f (
    $pythonLiteral,
    $BackendHost,
    $BackendPort
)

$canvasBackendCommand = (
    "& {0} -u -m uvicorn " +
    "applications.hidata_backend." +
    "hidata_canvas_backend.src.main:app " +
    "--host {1} --port {2}"
) -f (
    $pythonLiteral,
    $CanvasBackendHost,
    $CanvasBackendPort
)

$generationPidArgument = (
    Quote-PowerShellString `
        -Value (
            "--pidfile={0}" -f
            $CeleryGenerationPidFile
        )
)

$maintenancePidArgument = (
    Quote-PowerShellString `
        -Value (
            "--pidfile={0}" -f
            $CeleryMaintenancePidFile
        )
)

$beatPidArgument = (
    Quote-PowerShellString `
        -Value (
            "--pidfile={0}" -f
            $CeleryBeatPidFile
        )
)

$beatScheduleArgument = (
    Quote-PowerShellString `
        -Value (
            "--schedule={0}" -f
            $CeleryBeatScheduleFile
        )
)

$celeryBaseCommand = (
    "& {0} -u -m celery -A {1}"
) -f (
    $pythonLiteral,
    $CeleryAppReference
)

$celeryGenerationCommand = (
    "{0} worker " +
    "--loglevel=INFO " +
    "--pool=solo " +
    "--concurrency=1 " +
    "--queues={1} " +
    "--hostname=generation@%h " +
    "{2}"
) -f (
    $celeryBaseCommand,
    $CeleryGenerationQueue,
    $generationPidArgument
)

$celeryMaintenanceCommand = (
    "{0} worker " +
    "--loglevel=INFO " +
    "--pool=solo " +
    "--concurrency=1 " +
    "--queues={1} " +
    "--hostname=maintenance@%h " +
    "{2}"
) -f (
    $celeryBaseCommand,
    $CeleryMaintenanceQueue,
    $maintenancePidArgument
)

$celeryBeatCommand = (
    "{0} beat " +
    "--loglevel=INFO " +
    "{1} {2}"
) -f (
    $celeryBaseCommand,
    $beatPidArgument,
    $beatScheduleArgument
)


# ==========================================================
# AIEND
# ==========================================================

Write-Host "[CHECK] AIEND" `
    -ForegroundColor Yellow

$aiendHealthUrl = (
    "http://{0}:{1}/health" -f
    $AiendHost,
    $AiendPort
)

Start-HttpService `
    -ServiceName "AIEND" `
    -WindowTitle "AIEND :8000" `
    -HostName $AiendHost `
    -Port $AiendPort `
    -HealthUrl $aiendHealthUrl `
    -Command $aiendCommand

Write-Host ""


# ==========================================================
# Common Backend
# ==========================================================

Write-Host "[CHECK] BACKEND" `
    -ForegroundColor Yellow

$backendHealthUrl = (
    "http://{0}:{1}/health" -f
    $BackendHost,
    $BackendPort
)

Start-HttpService `
    -ServiceName "BACKEND" `
    -WindowTitle "BACKEND :8001" `
    -HostName $BackendHost `
    -Port $BackendPort `
    -HealthUrl $backendHealthUrl `
    -Command $backendCommand

Write-Host ""


# ==========================================================
# Canvas Backend
# ==========================================================

Write-Host "[CHECK] Canvas Backend" `
    -ForegroundColor Yellow

$canvasBackendHealthUrl = (
    "http://{0}:{1}/health" -f
    $CanvasBackendHost,
    $CanvasBackendPort
)

Start-HttpService `
    -ServiceName "Canvas Backend" `
    -WindowTitle "Canvas Backend :8002" `
    -HostName $CanvasBackendHost `
    -Port $CanvasBackendPort `
    -HealthUrl $canvasBackendHealthUrl `
    -Command $canvasBackendCommand

Write-Host ""


# ==========================================================
# Celery processes
# ==========================================================

Start-CeleryProcess `
    -ServiceName "Celery Generation Worker" `
    -WindowTitle "Celery Generation Worker" `
    -PidFile $CeleryGenerationPidFile `
    -ExpectedCommandMarker (
        "--queues={0}" -f
        $CeleryGenerationQueue
    ) `
    -Command $celeryGenerationCommand

Write-Host ""

Start-CeleryProcess `
    -ServiceName "Celery Maintenance Worker" `
    -WindowTitle "Celery Maintenance Worker" `
    -PidFile $CeleryMaintenancePidFile `
    -ExpectedCommandMarker (
        "--queues={0}" -f
        $CeleryMaintenanceQueue
    ) `
    -Command $celeryMaintenanceCommand

Write-Host ""

Start-CeleryProcess `
    -ServiceName "Celery Beat" `
    -WindowTitle "Celery Beat" `
    -PidFile $CeleryBeatPidFile `
    -ExpectedCommandMarker (
        "--schedule={0}" -f
        $CeleryBeatScheduleFile
    ) `
    -Command $celeryBeatCommand

Write-Host ""

Wait-CeleryWorkersReady `
    -TimeoutSeconds 45

Write-Host ""

# ==========================================================
# Summary
# ==========================================================

Write-Host "========================================" `
    -ForegroundColor Cyan
Write-Host " development services are ready" `
    -ForegroundColor Cyan
Write-Host "========================================" `
    -ForegroundColor Cyan
Write-Host ""

Write-Host (
    "AIEND Swagger:      http://{0}:{1}/docs" -f
    $AiendHost,
    $AiendPort
)

Write-Host (
    "Backend Swagger:    http://{0}:{1}/docs" -f
    $BackendHost,
    $BackendPort
)

Write-Host "Generation Queue:    $CeleryGenerationQueue"
Write-Host "Maintenance Queue:   $CeleryMaintenanceQueue"
Write-Host "Celery Beat:         enabled"
Write-Host ""
Write-Host "The launcher window may now be closed."
