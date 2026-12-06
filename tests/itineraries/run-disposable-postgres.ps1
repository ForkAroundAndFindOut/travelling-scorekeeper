param(
    [Parameter(Mandatory)][string]$PlatformRoot,
    [Parameter(Mandatory)][string]$PostgresBin,
    [Parameter(Mandatory)][string]$Python
)

$ErrorActionPreference = 'Stop'
$tempRoot = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath()).TrimEnd('\')
$cluster = Join-Path $tempRoot ('w6-postgres-' + [Guid]::NewGuid().ToString('N'))
$listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
$listener.Start()
$port = $listener.LocalEndpoint.Port
$listener.Stop()
$previousPath = $env:PYTHONPATH
$previousUrl = $env:W6_TEST_POSTGRES_URL
$started = $false
try {
    & (Join-Path $PostgresBin 'initdb.exe') -D $cluster -U postgres -A trust --no-locale --encoding=UTF8
    if ($LASTEXITCODE -ne 0) { throw 'Could not initialize the disposable PostgreSQL cluster.' }
    & (Join-Path $PostgresBin 'pg_ctl.exe') -D $cluster -l (Join-Path $cluster 'test.log') -o "-h 127.0.0.1 -p $port" -w start
    if ($LASTEXITCODE -ne 0) { throw 'Could not start the disposable PostgreSQL cluster.' }
    $started = $true
    $env:PYTHONPATH = (Resolve-Path -LiteralPath $PlatformRoot).Path
    $env:W6_TEST_POSTGRES_URL = "postgresql+psycopg://postgres@127.0.0.1:$port/postgres"
    & $Python -m pytest -q -p no:cacheprovider tests/itineraries/test_platform_postgres.py
    if ($LASTEXITCODE -ne 0) { throw 'W6 PostgreSQL test failed.' }
} finally {
    if ($started) {
        & (Join-Path $PostgresBin 'pg_ctl.exe') -D $cluster -m fast -w stop
        if ($LASTEXITCODE -eq 0) { $started = $false }
    }
    $env:PYTHONPATH = $previousPath
    $env:W6_TEST_POSTGRES_URL = $previousUrl
    $resolved = Resolve-Path -LiteralPath $cluster -ErrorAction SilentlyContinue
    if (!$started -and $resolved -and $resolved.Path -eq $cluster -and
        [System.IO.Path]::GetDirectoryName($resolved.Path) -eq $tempRoot -and
        [System.IO.Path]::GetFileName($resolved.Path) -match '^w6-postgres-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $resolved.Path -Recurse -Force
    }
}
