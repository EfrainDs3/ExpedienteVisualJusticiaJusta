param(
    [Parameter(Mandatory)][string]$Backup,
    [Parameter(Mandatory)][ValidatePattern('^expediente_restaurado_[a-z0-9_]{1,35}$')][string]$Database
)
$ErrorActionPreference = 'Stop'
$source = (Get-Item -LiteralPath $Backup -ErrorAction Stop).FullName
if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { throw 'Selecciona un archivo de respaldo.' }
$archive = '/tmp/restore-' + [guid]::NewGuid().ToString('N') + '.dump'
function Invoke-RestoreDocker {
    & docker compose @args
    if ($LASTEXITCODE -ne 0) { throw 'Se detuvo la restauración. No uses la base nueva hasta revisarla.' }
}
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    Invoke-RestoreDocker cp $source "db:$archive"
    Invoke-RestoreDocker exec -T db pg_restore --list $archive | Out-Null
    # CREATE DATABASE fails if the destination already exists.
    Invoke-RestoreDocker exec -T db createdb -U expediente_admin -T template0 $Database
    Get-Content -Raw -Encoding UTF8 -LiteralPath "$PSScriptRoot/restore_access.sql" |
        docker compose exec -T db psql -X -v ON_ERROR_STOP=1 -U expediente_admin -d $Database
    if ($LASTEXITCODE -ne 0) { throw 'No se verificaron los permisos de conexión.' }
    Invoke-RestoreDocker exec -T db pg_restore -U expediente_admin -d $Database --single-transaction --exit-on-error $archive
    Get-Content -Raw -Encoding UTF8 -LiteralPath "$PSScriptRoot/pdf_jobs.sql" |
        docker compose exec -T db psql -X -v ON_ERROR_STOP=1 -U expediente_admin -d $Database
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo preparar la cola de PDF.' }
    Invoke-RestoreDocker exec -T db psql -X -v ON_ERROR_STOP=1 -U expediente_admin -d $Database -c 'TRUNCATE public.pdf_jobs'
    Write-Output "Restauración completada en $Database. La aplicación sigue usando su base original."
} finally {
    try { Invoke-RestoreDocker exec -T db rm -f -- $archive } finally { Pop-Location }
}
