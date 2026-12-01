# Windows version of backup.sh. Run from the project root:  powershell -File scripts\backup.ps1
$ErrorActionPreference = "Stop"
$keep = if ($env:KEEP_DAYS) { [int]$env:KEEP_DAYS } else { 14 }
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
New-Item -ItemType Directory -Force backups | Out-Null
$db = "backups/db_$stamp.dump"; $up = "backups/uploads_$stamp.tar.gz"
cmd /c "docker compose exec -T db pg_dump -U pharma -d pharma --format=custom > $db"
cmd /c "docker compose exec -T backend tar -C /data -czf - uploads > $up"
if (-not ((Get-Item $db).Length -gt 0 -and (Get-Item $up).Length -gt 0)) { throw "Backup failed (empty file)" }
Get-ChildItem backups -File | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$keep) } | Remove-Item
Write-Host "Backup OK: $db, $up"
