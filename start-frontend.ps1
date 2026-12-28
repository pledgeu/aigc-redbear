[CmdletBinding()]
param(
    [ValidateSet("production", "development", "integration", "staging")]
    [string]$Profile = "production",
    [ValidateSet("Start", "Stop")]
    [string]$Action = "Start"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$ProjectRoot = $PSScriptRoot
$RuntimeRoot = Join-Path $ProjectRoot ".runtime"
$RegistryPath = Join-Path $RuntimeRoot "frontend-$Profile.json"
$BasePort = if ($Profile -eq "development") { 5273 } else { 5173 }
$AppPorts = [ordered]@{
    common = $BasePort
    canvas = $BasePort + 1
    manage = $BasePort + 4
}
$Running = @()

if (Test-Path -LiteralPath $RegistryPath) {
    $Running = @(Get-Content -LiteralPath $RegistryPath -Raw | ConvertFrom-Json)
}
if ($Action -eq "Stop") {
    foreach ($entry in $Running) {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId = $($entry.pid)" -ErrorAction SilentlyContinue
        if ($process -and $process.CommandLine -like "*$($entry.root)*" -and
            $process.CommandLine -like "*--mode $Profile*") {
            Stop-Process -Id $entry.pid -ErrorAction Stop
        }
    }
    if (Test-Path -LiteralPath $RegistryPath) {
        Remove-Item -LiteralPath $RegistryPath
    }
    Write-Host "Stopped project frontend processes for $Profile."
    exit
}
foreach ($entry in $Running) {
    if (Get-Process -Id $entry.pid -ErrorAction SilentlyContinue) {
        throw "A registered $Profile process is still running. Stop this profile before restarting."
    }
}
$Node = (Get-Command node.exe -ErrorAction Stop).Source
$Listeners = @([System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners())
foreach ($name in $AppPorts.Keys) {
    $appRoot = Join-Path $ProjectRoot "applications/hidata_frontend/hidata_${name}_frontend"
    if (-not (Test-Path -LiteralPath (Join-Path $appRoot "node_modules/vite/bin/vite.js"))) {
        throw "Install frontend dependencies first: $appRoot"
    }
    if ($Listeners.Port -contains $AppPorts[$name]) {
        throw "Port $($AppPorts[$name]) is occupied; no existing service will be stopped."
    }
}
New-Item -ItemType Directory -Path $RuntimeRoot -Force | Out-Null
$MockValue = if ($Profile -eq "development") { "true" } else { "false" }
$Overrides = @{
    VITE_APP_ENV = $Profile
    VITE_MOCK_ENABLED = $MockValue
    VITE_GUEST_PREVIEW = $MockValue
    VITE_INTEGRATION_DEMO = $MockValue
    VITE_COMMON_APP_URL = "http://127.0.0.1:$BasePort"
    VITE_MAIN_APP_URL = "http://127.0.0.1:$BasePort"
    VITE_MAIN_APP_ORIGIN = "http://127.0.0.1:$BasePort"
    VITE_CANVAS_APP_URL = "http://127.0.0.1:$($AppPorts.canvas)"
    VITE_ADMIN_APP_URL = "http://127.0.0.1:$($AppPorts.manage)"
    VITE_MANAGE_APP_URL = "http://127.0.0.1:$($AppPorts.manage)"
}
$Previous = @{}
$Started = [System.Collections.Generic.List[object]]::new()
try {
    foreach ($key in $Overrides.Keys) {
        $Previous[$key] = [Environment]::GetEnvironmentVariable($key, "Process")
        [Environment]::SetEnvironmentVariable($key, $Overrides[$key], "Process")
    }
    foreach ($name in $AppPorts.Keys) {
        $appRoot = Join-Path $ProjectRoot "applications/hidata_frontend/hidata_${name}_frontend"
        $vitePath = Join-Path $appRoot "node_modules/vite/bin/vite.js"
        $port = $AppPorts[$name]
        $process = Start-Process -FilePath $Node -ArgumentList @(
            "`"$vitePath`"", "--mode", $Profile, "--host", "127.0.0.1", "--port", $port, "--strictPort"
        ) -WorkingDirectory $appRoot -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $RuntimeRoot "frontend-$Profile-$name.stdout.log") `
            -RedirectStandardError (Join-Path $RuntimeRoot "frontend-$Profile-$name.stderr.log")
        $Started.Add([pscustomobject]@{ name = $name; pid = $process.Id; port = $port; root = $appRoot })
    }
    $Started.ToArray() | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $RegistryPath -Encoding UTF8
    foreach ($entry in $Started) {
        $deadline = (Get-Date).AddSeconds(20)
        $ready = $false
        while ((Get-Date) -lt $deadline) {
            if (-not (Get-Process -Id $entry.pid -ErrorAction SilentlyContinue)) {
                throw "$($entry.name) exited. See .runtime/frontend-$Profile-$($entry.name).stderr.log"
            }
            try {
                $response = Invoke-WebRequest "http://127.0.0.1:$($entry.port)/" -UseBasicParsing -TimeoutSec 2
                if ($response.StatusCode -lt 400) { $ready = $true; break }
            } catch { Start-Sleep -Milliseconds 200 }
        }
        if (-not $ready) { throw "$($entry.name) did not become ready." }
        Write-Host "$($entry.name): http://127.0.0.1:$($entry.port)/ [$Profile, Mock=$MockValue]"
    }
} catch {
    foreach ($entry in $Started) { Stop-Process -Id $entry.pid -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $RegistryPath) { Remove-Item -LiteralPath $RegistryPath }
    throw
} finally {
    foreach ($key in $Previous.Keys) {
        [Environment]::SetEnvironmentVariable($key, $Previous[$key], "Process")
    }
}
