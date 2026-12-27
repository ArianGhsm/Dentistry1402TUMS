[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[0-9a-f]{40}$')]
    [string]$ReleaseSha,
    [switch]$DryRun,
    [string]$ServerConfig = "bot_runtime/.codex-local/iran-server.json",
    [string]$ConfirmTargetHost = "",
    [string]$ReportRoot = ""
)

$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$expectedRepository = 'ArianGhsm/Dentistry1402TUMS'
$runStartedAt = [DateTimeOffset]::Now
$runId = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [Guid]::NewGuid().ToString('N').Substring(0, 8)
$mode = if ($DryRun) { 'dry-run' } else { 'deploy' }
$productionMutation = $false
$deployPlanComplete = $false
$currentSha = ''
$targetHost = ''
$dataBackupPath = ''
$lifecycleStarted = $false
$lifecycleTerminalSent = $false
$temporaryRoot = ''
$lifecycleBaseId = "website-vps-$runId"

function Get-SharedOpsRoot {
    $common = (& git -C $projectRoot rev-parse --git-common-dir).Trim()
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($common)) {
        throw 'Unable to resolve Git common directory.'
    }
    if (-not [IO.Path]::IsPathRooted($common)) {
        $common = Join-Path $projectRoot $common
    }
    $common = [IO.Path]::GetFullPath($common)
    if ((Split-Path $common -Leaf) -eq '.git') {
        return (Split-Path $common -Parent)
    }
    return $projectRoot
}

function Resolve-SharedFile([string]$Path) {
    if ([IO.Path]::IsPathRooted($Path)) {
        return (Resolve-Path -LiteralPath $Path).Path
    }
    $local = Join-Path $projectRoot $Path
    if (Test-Path -LiteralPath $local -PathType Leaf) {
        return (Resolve-Path -LiteralPath $local).Path
    }
    $shared = Join-Path (Get-SharedOpsRoot) $Path
    return (Resolve-Path -LiteralPath $shared).Path
}

function Write-Utf8NoBom([string]$Path, [string]$Content) {
    $encoding = New-Object System.Text.UTF8Encoding($false)
    [IO.File]::WriteAllText($Path, $Content, $encoding)
}

function Write-ReleaseReport([string]$Status, [string]$FailureCode = '', [string]$FailureMessage = '') {
    $root = if ([string]::IsNullOrWhiteSpace($ReportRoot)) {
        Join-Path (Get-SharedOpsRoot) ".codex-local\release-runs\$ReleaseSha"
    } else {
        [IO.Path]::GetFullPath($ReportRoot)
    }
    $dir = Join-Path $root $runId
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $report = [ordered]@{
        schemaVersion = 4
        status = $Status
        mode = $mode
        releaseSha = $ReleaseSha
        target = 'vps:/srv/dentistry1402'
        targetHost = $targetHost
        startedAt = $runStartedAt.ToString('o')
        finishedAt = [DateTimeOffset]::Now.ToString('o')
        deployPlan = [ordered]@{
            complete = $deployPlanComplete
            currentSha = $currentSha
            targetSha = $ReleaseSha
            mutationRequired = (-not [string]::IsNullOrWhiteSpace($currentSha) -and $currentSha -ne $ReleaseSha)
            protectedPathViolations = @()
        }
        protectedRuntimeRoots = @('/srv/dentistry1402/shared/storage', '/srv/dentistry1402/shared/server-only')
        verifiedDataBackup = $dataBackupPath
        productionMutation = $productionMutation
        failureCode = $FailureCode
        failureMessage = $FailureMessage
    }
    $path = Join-Path $dir 'release-report.json'
    $temp = "$path.tmp"
    Write-Utf8NoBom -Path $temp -Content ($report | ConvertTo-Json -Depth 8)
    Move-Item -Force -LiteralPath $temp -Destination $path
    Write-Host "Release report: $path"
}

function Get-Sha256([string]$Path) {
    $stream = [IO.File]::OpenRead($Path)
    try {
        $sha = [Security.Cryptography.SHA256]::Create()
        try {
            return ([BitConverter]::ToString($sha.ComputeHash($stream))).Replace('-', '').ToLowerInvariant()
        } finally {
            $sha.Dispose()
        }
    } finally {
        $stream.Dispose()
    }
}

function Invoke-RemoteBash([string]$ScriptText) {
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($ScriptText))
    $remoteCommand = "printf '%s' '$encoded' | base64 -d | sudo bash"
    $output = if ($script:onServer) {
        @(& bash -c $remoteCommand 2>&1)
    } else {
        @(& ssh @script:sshOptions $script:target $remoteCommand 2>&1)
    }
    $code = $LASTEXITCODE
    if ($code -ne 0) {
        $tail = (@($output) | Select-Object -Last 20) -join "`n"
        throw "Remote command failed with exit code $code.`n$tail"
    }
    return @($output)
}

function Assert-CodeOnlyPublicHtml {
    $tracked = @(& git -C $projectRoot ls-files -- public_html 2>&1)
    if ($LASTEXITCODE -ne 0) { throw 'Unable to enumerate tracked public_html files.' }
    foreach ($raw in $tracked) {
        $relative = ([string]$raw).Replace('\\', '/').Trim()
        if ($relative -match '^public_html/(?:storage|server-only)(?:/|$)') {
            throw "Protected runtime path is tracked under public_html: $relative"
        }
        if ($relative -match '(?i)(?:^|/)(?:\.env(?:\..*)?|[^/]*\.(?:sqlite3?|db|key|pem))$') {
            throw "Secret/database-like file is tracked under public_html: $relative"
        }
    }
}

try {
    $origin = (& git -C $projectRoot remote get-url origin).Trim()
    if ($LASTEXITCODE -ne 0 -or $origin -notmatch '(?i)(?:github\.com[/:])ArianGhsm/Dentistry1402TUMS(?:\.git)?/?$') {
        throw "Repository lock failed; expected $expectedRepository."
    }

    & git -C $projectRoot fetch origin main --quiet
    if ($LASTEXITCODE -ne 0) { throw 'git fetch origin main failed.' }
    $headSha = (& git -C $projectRoot rev-parse HEAD).Trim()
    $originMainSha = (& git -C $projectRoot rev-parse origin/main).Trim()
    $dirty = (& git -C $projectRoot status --porcelain=v1 --untracked-files=all) -join "`n"
    if ($headSha -ne $ReleaseSha) { throw 'HEAD does not equal -ReleaseSha.' }
    if ($originMainSha -ne $ReleaseSha) { throw 'origin/main does not equal -ReleaseSha.' }
    if (-not [string]::IsNullOrWhiteSpace($dirty)) { throw 'Release workspace is not clean.' }
    Assert-CodeOnlyPublicHtml

    # Owner rule 2026-10-26: releases run on the Iran VPS itself (no laptop in the
    # path). -ServerConfig local runs every step locally with sudo instead of SSH.
    $script:onServer = $ServerConfig -eq 'local'
    if ($script:onServer) {
        $serverConfigPath = 'local'
        $targetHost = (& hostname).Trim()
        $script:target = 'local'
        $script:sshOptions = @()
        $scpOptions = @()
    } else {
    $serverConfigPath = Resolve-SharedFile -Path $ServerConfig
    $serverStateRoot = if ((Split-Path $serverConfigPath -Leaf) -eq 'iran-server.json' -and (Split-Path (Split-Path $serverConfigPath -Parent) -Leaf) -eq '.codex-local') {
        Split-Path (Split-Path $serverConfigPath -Parent) -Parent
    } else {
        $projectRoot
    }
    $server = Get-Content -Raw -Encoding UTF8 -LiteralPath $serverConfigPath | ConvertFrom-Json
    $targetHost = [string]$server.host
    if ([string]::IsNullOrWhiteSpace($targetHost)) { throw 'Iran VPS host is missing from server config.' }
    if (-not [string]::IsNullOrWhiteSpace($ConfirmTargetHost) -and $ConfirmTargetHost -ne $targetHost) {
        throw 'ConfirmTargetHost does not match the configured Iran VPS.'
    }

    $knownHosts = [string]$server.knownHostsFile
    if (-not [IO.Path]::IsPathRooted($knownHosts)) { $knownHosts = Join-Path $serverStateRoot $knownHosts }
    $knownHosts = [IO.Path]::GetFullPath($knownHosts)
    if (-not (Test-Path -LiteralPath $knownHosts -PathType Leaf)) { throw 'Pinned known_hosts file is missing.' }
    $identity = [Environment]::ExpandEnvironmentVariables([string]$server.identityFile)
    if (-not (Test-Path -LiteralPath $identity -PathType Leaf)) { throw 'SSH identity file is missing.' }
    $sshUser = if ($server.user) { [string]$server.user } else { [string]$server.bootstrapUser }
    if ($sshUser -notmatch '^[a-z_][a-z0-9_-]*$') { throw 'Configured SSH user is invalid.' }
    $script:target = "$sshUser@$targetHost"
    $script:sshOptions = @(
        '-i', $identity, '-p', [string]$server.port,
        '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
        '-o', 'ConnectTimeout=10', '-o', 'ConnectionAttempts=1',
        '-o', "UserKnownHostsFile=$knownHosts"
    )
    $scpOptions = @(
        '-q', '-i', $identity, '-P', [string]$server.port,
        '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
        '-o', 'ConnectTimeout=10', '-o', 'ConnectionAttempts=1',
        '-o', "UserKnownHostsFile=$knownHosts"
    )
    }

    $preflight = @'
set -Eeuo pipefail
root=/srv/dentistry1402
[[ "$(readlink -f "$root")" == /srv/dentistry1402 ]]
test -d "$root/releases"
test -d "$root/shared/storage"
test -d "$root/shared/server-only"
test -f "$root/current/.release-sha"
nginx -t >/dev/null
php-fpm8.3 -t >/dev/null
nginx -T 2>&1 | grep -F 'root /srv/dentistry1402/current/public_html;' >/dev/null
systemctl is-active --quiet nginx
systemctl is-active --quiet php8.3-fpm
# Since 2026-12-16 the Telegram bot can run on the US server (dentbot move);
# /var/lib/dent1402bot/active-host says where. The Bale bot was stopped at that
# cutover. Check the bot where it actually runs.
if [[ "$(cat /var/lib/dent1402bot/active-host 2>/dev/null || echo iran)" == us ]]; then
  # The script reaches bash on stdin; dentbot status runs ssh, which would
  # otherwise read (and swallow) the rest of this script.
  /srv/dent1402bot/ops/dentbot status </dev/null | grep '^US bot: active ' >/dev/null
else
  systemctl is-active --quiet integrated-dent-bot.service
  systemctl is-active --quiet integrated-dent-bale-bot.service
fi
python3 - "$root/shared/storage" <<'PY'
import json, pathlib, sys
for path in pathlib.Path(sys.argv[1]).rglob('*.json'):
    json.loads(path.read_text(encoding='utf-8'))
PY
cat "$root/current/.release-sha"
'@
    $preflightOutput = @(Invoke-RemoteBash -ScriptText $preflight)
    $currentSha = ([string]($preflightOutput | Select-Object -Last 1)).Trim()
    if ($currentSha -notmatch '^[0-9a-f]{40}$') { throw 'Active website release SHA is missing or invalid.' }
    $deployPlanComplete = $true

    $verification = @'
set -Eeuo pipefail
root=/srv/dentistry1402
sha='__SHA__'
test "$(cat "$root/current/.release-sha")" = "$sha"
test -d "$root/shared/storage"
test -d "$root/shared/server-only"
nginx -t >/dev/null
php-fpm8.3 -t >/dev/null
nginx -T 2>&1 | grep -F 'root /srv/dentistry1402/current/public_html;' >/dev/null
systemctl is-active --quiet nginx
systemctl is-active --quiet php8.3-fpm
# Since 2026-12-16 the Telegram bot can run on the US server (dentbot move);
# /var/lib/dent1402bot/active-host says where. The Bale bot was stopped at that
# cutover. Check the bot where it actually runs.
if [[ "$(cat /var/lib/dent1402bot/active-host 2>/dev/null || echo iran)" == us ]]; then
  # The script reaches bash on stdin; dentbot status runs ssh, which would
  # otherwise read (and swallow) the rest of this script.
  /srv/dent1402bot/ops/dentbot status </dev/null | grep '^US bot: active ' >/dev/null
else
  systemctl is-active --quiet integrated-dent-bot.service
  systemctl is-active --quiet integrated-dent-bale-bot.service
fi
systemctl is-active --quiet dentistry1402-bale-database-backup.timer
test -x /usr/local/lib/dentistry1402/send-bale-database-backup
# In verification-only mode, the previously activated SHA must include both units.
systemctl is-enabled --quiet dentistry1402-hamiad-reminders.timer
systemctl is-active --quiet dentistry1402-hamiad-reminders.timer
test -f /etc/systemd/system/dentistry1402-hamiad-reminders.service
test -f /etc/systemd/system/dentistry1402-hamiad-reminders.timer
for url in \
  'https://dentistry1402tums.ir/' \
  'https://dentistry1402tums.ir/chat/' \
  'https://dentistry1402tums.ir/api/auth_api.php?action=me'; do
  code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 15 "$url")"
  [[ "$code" =~ ^[23] ]]
done
for path in '/.env' '/storage/auth/users.json' '/server-only/.env' '/.git/config' '/backups/'; do
  code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 15 "https://dentistry1402tums.ir$path")"
  test "$code" = 403
done
python3 - "$root/shared/storage" <<'PY'
import json, pathlib, sys
for path in pathlib.Path(sys.argv[1]).rglob('*.json'):
    json.loads(path.read_text(encoding='utf-8'))
PY
set -a
source /etc/integrated-dent/dent-bot.env
# Telegram service loads the token from its separate private EnvironmentFile.
# The release smoke checks must use the same environment without copying secrets.
source /srv/telegram/accounts/dent1402bot/bot-token.env
set +a
cd /opt/integrated-dent/telegram/current
/opt/integrated-dent/telegram-venv/bin/python -m dent_bot.site_health | grep -q '"ready": true'
if [[ "$(cat /var/lib/dent1402bot/active-host 2>/dev/null || echo iran)" != us ]]; then
  /opt/integrated-dent/telegram-venv/bin/python -m dent_bot.health | grep -q '"ready": true'
  set -a
  source /etc/integrated-dent/bale-bot.env
  set +a
  cd /opt/integrated-dent/bale/current
  /usr/bin/python3 -m dent_bot.bale_health | grep -q '"ready": true'
fi
'@
    $verification = $verification.Replace('__SHA__', $ReleaseSha)

    if ($DryRun) {
        Write-Host "VPS dry-run passed. current=$currentSha target=$ReleaseSha mutationRequired=$($currentSha -ne $ReleaseSha)"
        Write-ReleaseReport -Status 'passed'
        return
    }

    if ($currentSha -eq $ReleaseSha) {
        [void](Invoke-RemoteBash -ScriptText $verification)
        Write-Host 'Exact SHA already active; verification-only release passed with zero production mutation.'
        Write-ReleaseReport -Status 'passed'
        return
    }

    . (Join-Path $projectRoot 'bot_runtime\scripts\deploy-lifecycle.ps1')
    Publish-DentDeployLifecycle -Service website -Status started -ReleaseId $ReleaseSha -EventBaseId $lifecycleBaseId -Summary 'Exact-SHA VPS website deployment started.' -ServerConfig $serverConfigPath
    $lifecycleStarted = $true

    $temporaryBase = if ($env:TEMP) { $env:TEMP } else { [IO.Path]::GetTempPath() }
    $temporaryRoot = Join-Path $temporaryBase ("dent-site-vps-" + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force -Path $temporaryRoot | Out-Null
    $bundle = Join-Path $temporaryRoot 'site-code.tar.gz'
    & tar -C $projectRoot -czf $bundle public_html
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $bundle -PathType Leaf)) { throw 'Site code bundle creation failed.' }
    $bundleHash = Get-Sha256 -Path $bundle
    $opsBundle = Join-Path $temporaryRoot 'bale-database-backup-ops.tar.gz'
    $opsFiles = @(
        'ops/site-vps/send-bale-database-backup.py',
        'ops/site-vps/dentistry1402-bale-database-backup.service',
        'ops/site-vps/dentistry1402-bale-database-backup.timer',
        'ops/site-vps/dentistry1402-hamiad-reminders.service',
        'ops/site-vps/dentistry1402-hamiad-reminders.timer'
    )
    & tar -C $projectRoot -czf $opsBundle @opsFiles
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $opsBundle -PathType Leaf)) { throw 'Bale database backup service bundle creation failed.' }
    $opsBundleHash = Get-Sha256 -Path $opsBundle
    $remotePrefix = "/tmp/dent-site-$runId"
    if ($script:onServer) {
        & sudo install -m 0600 -o root -g root $bundle "${remotePrefix}.tar.gz"
    } else {
        & scp @scpOptions $bundle "${script:target}:${remotePrefix}.tar.gz"
    }
    if ($LASTEXITCODE -ne 0) { throw 'Site code transfer failed.' }
    if ($script:onServer) {
        & sudo install -m 0600 -o root -g root $opsBundle "${remotePrefix}.ops.tar.gz"
    } else {
        & scp @scpOptions $opsBundle "${script:target}:${remotePrefix}.ops.tar.gz"
    }
    if ($LASTEXITCODE -ne 0) { throw 'Bale database backup service bundle transfer failed.' }

    $installerPath = Join-Path $temporaryRoot 'install.sh'
    $installer = @'
#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
root=/srv/dentistry1402
sha='__SHA__'
expected='__HASH__'
ops_expected='__OPS_HASH__'
prefix='__PREFIX__'
bundle="${prefix}.tar.gz"
ops_bundle="${prefix}.ops.tar.gz"
release="$root/releases/$sha"
incoming="$root/releases/.incoming-$sha-$$"
previous="$(readlink -f "$root/current")"
ops_stage=''
activated=0
backup=''
hamiad_units_touched=0
hamiad_prev_service=0
hamiad_prev_timer=0
hamiad_timer_was_enabled=0
hamiad_prev_dir=''

cleanup() {
  rm -rf -- "$incoming"
  if test -n "$ops_stage"; then rm -rf -- "$ops_stage"; fi
  rm -f -- "$bundle" "$ops_bundle" "${prefix}.install.sh"
}
rollback() {
  # Undo partial Hamiad unit changes before restoring the website pointer.
  # Service metadata is restored; mutable session/assignment state is untouched.
  if test "$hamiad_units_touched" = 1; then
    systemctl disable --now dentistry1402-hamiad-reminders.timer >/dev/null 2>&1 || true
    if test "$hamiad_prev_service" = 1; then
      cp -a "$hamiad_prev_dir/service" /etc/systemd/system/dentistry1402-hamiad-reminders.service
    else
      rm -f /etc/systemd/system/dentistry1402-hamiad-reminders.service
    fi
    if test "$hamiad_prev_timer" = 1; then
      cp -a "$hamiad_prev_dir/timer" /etc/systemd/system/dentistry1402-hamiad-reminders.timer
    else
      rm -f /etc/systemd/system/dentistry1402-hamiad-reminders.timer
    fi
    systemctl daemon-reload
    if test "$hamiad_timer_was_enabled" = 1; then
      systemctl enable --now dentistry1402-hamiad-reminders.timer
    fi
  fi
  test -n "$previous" && test -d "$previous"
  ln -sfn "$previous" "$root/current.next"
  mv -Tf "$root/current.next" "$root/current"
  systemctl reload php8.3-fpm
}
on_exit() {
  rc=$?
  if test "$rc" -ne 0 && test "$activated" = 1; then
    if rollback; then echo SITE_ROLLED_BACK; else echo SITE_ROLLBACK_FAILED; fi
  fi
  cleanup
  exit "$rc"
}
trap on_exit EXIT

[[ "$(readlink -f "$root")" == /srv/dentistry1402 ]]
test -d "$root/shared/storage"
test -d "$root/shared/server-only"
printf '%s  %s\n' "$expected" "$bundle" | sha256sum -c -
printf '%s  %s\n' "$ops_expected" "$ops_bundle" | sha256sum -c -
tar -tzf "$bundle" | awk 'BEGIN{ok=1} /^\//{ok=0} /(^|\/)\.\.($|\/)/{ok=0} !/^public_html\// && $0!="public_html"{ok=0} END{exit ok?0:1}'
tar -tzf "$ops_bundle" | awk '
  BEGIN { ok=1; count=0 }
  $0=="ops/site-vps/send-bale-database-backup.py" ||
  $0=="ops/site-vps/dentistry1402-bale-database-backup.service" ||
  $0=="ops/site-vps/dentistry1402-bale-database-backup.timer" ||
  $0=="ops/site-vps/dentistry1402-hamiad-reminders.service" ||
  $0=="ops/site-vps/dentistry1402-hamiad-reminders.timer" { count++; next }
  { ok=0 }
  END { exit ok && count==5 ? 0 : 1 }
'
nginx -t >/dev/null
php-fpm8.3 -t >/dev/null
nginx -T 2>&1 | grep -F 'root /srv/dentistry1402/current/public_html;' >/dev/null
python3 - "$root/shared/storage" <<'PY'
import json, pathlib, sys
for path in pathlib.Path(sys.argv[1]).rglob('*.json'):
    json.loads(path.read_text(encoding='utf-8'))
PY

# A code release should not mutate shared state by design, but new application
# code can still expose migration-on-read bugs. Keep a verified pre-switch data
# snapshot for manual recovery; never auto-restore it over concurrent writes.
storage_bytes="$(du -sb "$root/shared/storage" | awk '{print $1}')"
avail_bytes="$(df -B1 --output=avail /var/backups | tail -1 | tr -d ' ')"
required_bytes="$((storage_bytes * 2 + 209715200))"
test "$avail_bytes" -gt "$required_bytes"
backup="/var/backups/dent-site-data-$(date -u +%Y%m%dT%H%M%SZ)-${sha:0:12}"
install -d -o root -g root -m 0700 "$backup"
printf 'previous=%s\ntarget=%s\n' "$previous" "$sha" > "$backup/runtime-pointers.txt"
# Integration notifications create entries in a live directory while tar reads
# the backup. A directory mtime warning alone does not indicate that an
# archived FILE changed. Never ignore modified/missing files, read errors,
# partial archives, or warnings from any other storage directory.
# The bots' one-time request ids are rewritten about every three seconds and expire
# within minutes; they hold no site data, so the snapshot leaves them out.
tar_log="$backup/tar-warnings.log"
if tar -C "$root/shared" \
  --exclude='storage/integrations/bot_service_nonces.json*' \
  --exclude='storage/integrations/.generations/bot_service_nonces.json*' \
  -czf "$backup/storage.tar.gz" storage 2>"$tar_log"; then
  :
else
  tar_rc=$?
  benign='tar: storage/integrations: file changed as we read it
tar: storage/integrations/.generations: file changed as we read it'
  if test "$tar_rc" -ne 1 || test ! -s "$tar_log" ||
    test "$(wc -l < "$tar_log")" -ne "$(grep -Fxc "$benign" "$tar_log" || true)"; then
    cat "$tar_log" >&2
    exit "$tar_rc"
  fi
  # Tar completed with only the exact directory-metadata race seen on the
  # live notification spool. Validate the full archive before accepting it.
  tar -tzf "$backup/storage.tar.gz" >/dev/null
  echo "SITE_DATA_BACKUP_DIRECTORY_MTIME_RACE_VERIFIED=integrations"
fi
rm -f -- "$tar_log"
sha256sum "$backup/runtime-pointers.txt" "$backup/storage.tar.gz" > "$backup/SHA256SUMS"
(cd "$backup" && sha256sum -c SHA256SUMS >/dev/null)
chmod 0600 "$backup/runtime-pointers.txt" "$backup/storage.tar.gz" "$backup/SHA256SUMS"
echo "SITE_DATA_BACKUP=$backup"

# Keep the two newest verified canonical site-data backups. Validate every
# deletion candidate before removing anything, and never match forensic or
# manually named backup directories outside this exact timestamped namespace.
mapfile -t site_backups < <(find /var/backups -maxdepth 1 -mindepth 1 -type d \
  -name 'dent-site-data-????????T??????Z-????????????' -printf '%p\n' | sort -r)
if test "${#site_backups[@]}" -gt 2; then
  for candidate in "${site_backups[@]:2}"; do
    [[ "$candidate" =~ ^/var/backups/dent-site-data-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{12}$ ]]
    test -f "$candidate/runtime-pointers.txt"
    test -f "$candidate/storage.tar.gz"
    test -f "$candidate/SHA256SUMS"
    (cd "$candidate" && sha256sum -c SHA256SUMS >/dev/null)
  done
  for candidate in "${site_backups[@]:2}"; do
    rm -rf --one-file-system -- "$candidate"
  done
fi
echo "SITE_DATA_BACKUPS_RETAINED=$(find /var/backups -maxdepth 1 -mindepth 1 -type d -name 'dent-site-data-????????T??????Z-????????????' | wc -l)"

validate_release() {
  candidate="$1"
  test "$(cat "$candidate/.release-sha")" = "$sha"
  test -d "$candidate/public_html"
  test ! -e "$candidate/public_html/storage"
  test ! -e "$candidate/public_html/server-only"
  ! find "$candidate/public_html" -type l -print -quit | grep -q .
  ! find "$candidate/public_html" -type f \( -name '.env' -o -name '.env.*' -o -name '*.sqlite' -o -name '*.sqlite3' -o -name '*.db' -o -name '*.key' -o -name '*.pem' \) -print -quit | grep -q .
  while IFS= read -r -d '' file; do php -l "$file" >/dev/null; done < <(find "$candidate/public_html" -type f -name '*.php' -print0)
  if command -v node >/dev/null 2>&1; then
    while IFS= read -r -d '' file; do node --check "$file" >/dev/null; done < <(find "$candidate/public_html" -type f -name '*.js' -not -path '*/vendor/*' -print0)
  fi
}

if test -e "$release"; then
  validate_release "$release"
else
  install -d -o root -g dentweb -m 0750 "$incoming"
  tar -xzf "$bundle" -C "$incoming"
  printf '%s\n' "$sha" > "$incoming/.release-sha"
  validate_release "$incoming"
  chown -R root:dentweb "$incoming"
  find "$incoming" -type d -exec chmod 0750 {} +
  find "$incoming" -type f -exec chmod 0640 {} +
  mv "$incoming" "$release"
fi

ln -sfn "releases/$sha" "$root/current.next"
mv -Tf "$root/current.next" "$root/current"
activated=1
systemctl reload php8.3-fpm

for url in \
  'https://dentistry1402tums.ir/' \
  'https://dentistry1402tums.ir/chat/' \
  'https://dentistry1402tums.ir/api/auth_api.php?action=me'; do
  code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 15 "$url")"
  [[ "$code" =~ ^[23] ]]
done
for path in '/.env' '/storage/auth/users.json' '/server-only/.env' '/.git/config' '/backups/'; do
  code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 15 "https://dentistry1402tums.ir$path")"
  test "$code" = 403
done
python3 - "$root/shared/storage" <<'PY'
import json, pathlib, sys
for path in pathlib.Path(sys.argv[1]).rglob('*.json'):
    json.loads(path.read_text(encoding='utf-8'))
PY
# Since 2026-12-16 the Telegram bot can run on the US server (dentbot move);
# /var/lib/dent1402bot/active-host says where. The Bale bot was stopped at that
# cutover. Check the bot where it actually runs.
if [[ "$(cat /var/lib/dent1402bot/active-host 2>/dev/null || echo iran)" == us ]]; then
  # The script reaches bash on stdin; dentbot status runs ssh, which would
  # otherwise read (and swallow) the rest of this script.
  /srv/dent1402bot/ops/dentbot status </dev/null | grep '^US bot: active ' >/dev/null
else
  systemctl is-active --quiet integrated-dent-bot.service
  systemctl is-active --quiet integrated-dent-bale-bot.service
fi
set -a
source /etc/integrated-dent/dent-bot.env
# Telegram service loads the token from its separate private EnvironmentFile.
# The release smoke checks must use the same environment without copying secrets.
source /srv/telegram/accounts/dent1402bot/bot-token.env
set +a
cd /opt/integrated-dent/telegram/current
/opt/integrated-dent/telegram-venv/bin/python -m dent_bot.site_health | grep -q '"ready": true'
if [[ "$(cat /var/lib/dent1402bot/active-host 2>/dev/null || echo iran)" != us ]]; then
  /opt/integrated-dent/telegram-venv/bin/python -m dent_bot.health | grep -q '"ready": true'
  set -a
  source /etc/integrated-dent/bale-bot.env
  set +a
  cd /opt/integrated-dent/bale/current
  /usr/bin/python3 -m dent_bot.bale_health | grep -q '"ready": true'
fi

# Install only the exact, checksum-verified database sender bundle. Its timer
# runs after the existing runtime snapshot timer and writes only to Dentistry's
# private backup directory.
test -f /etc/integrated-dent/bale-bot.env
grep -Eq '^[[:space:]]*DENT_BALE_BOT_TOKEN=' /etc/integrated-dent/bale-bot.env
grep -Eq '^[[:space:]]*DENT_BALE_OWNER_ID=' /etc/integrated-dent/bale-bot.env
ops_stage="$(mktemp -d /var/tmp/dentistry1402-bale-ops.XXXXXX)"
tar -xzf "$ops_bundle" -C "$ops_stage"
test -f "$ops_stage/ops/site-vps/send-bale-database-backup.py"
test -f "$ops_stage/ops/site-vps/dentistry1402-bale-database-backup.service"
test -f "$ops_stage/ops/site-vps/dentistry1402-bale-database-backup.timer"
install -d -o root -g root -m 0700 /var/backups/dentistry1402-runtime/bale-database
install -o root -g root -m 0755 "$ops_stage/ops/site-vps/send-bale-database-backup.py" /usr/local/lib/dentistry1402/send-bale-database-backup
install -o root -g root -m 0644 "$ops_stage/ops/site-vps/dentistry1402-bale-database-backup.service" /etc/systemd/system/dentistry1402-bale-database-backup.service
install -o root -g root -m 0644 "$ops_stage/ops/site-vps/dentistry1402-bale-database-backup.timer" /etc/systemd/system/dentistry1402-bale-database-backup.timer
systemd-analyze verify /etc/systemd/system/dentistry1402-bale-database-backup.service /etc/systemd/system/dentistry1402-bale-database-backup.timer
systemctl daemon-reload
systemctl enable --now dentistry1402-bale-database-backup.timer
systemctl is-active --quiet dentistry1402-bale-database-backup.timer

# The owner-only current-term assignment watcher must be part of this exact
# SHA release, never an ad-hoc operator action after switching the website.
test -f "$ops_stage/ops/site-vps/dentistry1402-hamiad-reminders.service"
test -f "$ops_stage/ops/site-vps/dentistry1402-hamiad-reminders.timer"
hamiad_prev_dir="$ops_stage/hamiad-previous"
mkdir -p "$hamiad_prev_dir"
if test -f /etc/systemd/system/dentistry1402-hamiad-reminders.service; then
  cp -a /etc/systemd/system/dentistry1402-hamiad-reminders.service "$hamiad_prev_dir/service"
  hamiad_prev_service=1
fi
if test -f /etc/systemd/system/dentistry1402-hamiad-reminders.timer; then
  cp -a /etc/systemd/system/dentistry1402-hamiad-reminders.timer "$hamiad_prev_dir/timer"
  hamiad_prev_timer=1
fi
if systemctl is-enabled --quiet dentistry1402-hamiad-reminders.timer; then
  hamiad_timer_was_enabled=1
fi
hamiad_units_touched=1
install -o root -g root -m 0644 "$ops_stage/ops/site-vps/dentistry1402-hamiad-reminders.service" /etc/systemd/system/dentistry1402-hamiad-reminders.service
install -o root -g root -m 0644 "$ops_stage/ops/site-vps/dentistry1402-hamiad-reminders.timer" /etc/systemd/system/dentistry1402-hamiad-reminders.timer
systemd-analyze verify /etc/systemd/system/dentistry1402-hamiad-reminders.service /etc/systemd/system/dentistry1402-hamiad-reminders.timer
systemctl daemon-reload
systemctl enable --now dentistry1402-hamiad-reminders.timer
systemctl is-enabled --quiet dentistry1402-hamiad-reminders.timer
systemctl is-active --quiet dentistry1402-hamiad-reminders.timer
test "$(systemctl show dentistry1402-hamiad-reminders.timer -p FragmentPath --value)" = /etc/systemd/system/dentistry1402-hamiad-reminders.timer

echo SITE_VPS_DEPLOY_OK
'@
    $installer = $installer.Replace('__SHA__', $ReleaseSha).Replace('__HASH__', $bundleHash).Replace('__OPS_HASH__', $opsBundleHash).Replace('__PREFIX__', $remotePrefix)
    Write-Utf8NoBom -Path $installerPath -Content $installer
    if ($script:onServer) {
        & sudo install -m 0600 -o root -g root $installerPath "${remotePrefix}.install.sh"
    } else {
        & scp @scpOptions $installerPath "${script:target}:${remotePrefix}.install.sh"
    }
    if ($LASTEXITCODE -ne 0) { throw 'Site installer transfer failed.' }

    $remoteOutput = if ($script:onServer) {
        @(& sudo bash "${remotePrefix}.install.sh" 2>&1)
    } else {
        @(& ssh @script:sshOptions $script:target sudo bash "${remotePrefix}.install.sh" 2>&1)
    }
    $remoteCode = $LASTEXITCODE
    foreach ($line in $remoteOutput) { Write-Output $line }
    foreach ($line in $remoteOutput) {
        if ([string]$line -match '^SITE_DATA_BACKUP=(/var/backups/[A-Za-z0-9._-]+)$') {
            $dataBackupPath = $Matches[1]
        }
    }
    if ($remoteCode -ne 0) {
        $joined = $remoteOutput -join "`n"
        if ($joined -match 'SITE_ROLLED_BACK') {
            $productionMutation = $true
            Publish-DentDeployLifecycle -Service website -Status rolled_back -ReleaseId $ReleaseSha -EventBaseId $lifecycleBaseId -Summary 'VPS website deployment failed after activation and code was rolled back.' -ServerConfig $serverConfigPath
            $lifecycleTerminalSent = $true
        }
        if ($joined -match 'SITE_ROLLBACK_FAILED') {
            $productionMutation = $true
            throw 'VPS website deploy failed and automatic code rollback failed.'
        }
        throw "VPS website deploy failed with exit code $remoteCode."
    }

    if ([string]::IsNullOrWhiteSpace($dataBackupPath)) {
        throw 'Remote deploy completed without reporting its verified pre-switch data backup.'
    }
    $productionMutation = $true
    $currentSha = $ReleaseSha
    Publish-DentDeployLifecycle -Service website -Status succeeded -ReleaseId $ReleaseSha -EventBaseId $lifecycleBaseId -Summary 'Exact-SHA VPS website deployment and live verification passed.' -ServerConfig $serverConfigPath
    $lifecycleTerminalSent = $true
    Write-ReleaseReport -Status 'passed'
} catch {
    $message = $_.Exception.Message
    Write-Warning $message
    if (-not $DryRun -and $lifecycleStarted -and -not $lifecycleTerminalSent) {
        try {
            . (Join-Path $projectRoot 'bot_runtime\scripts\deploy-lifecycle.ps1')
            Publish-DentDeployLifecycle -Service website -Status failed -ReleaseId $ReleaseSha -EventBaseId $lifecycleBaseId -Summary 'VPS website deployment failed before successful completion.' -ServerConfig $serverConfigPath
        } catch {
            Write-Warning 'Lifecycle failure notification could not be delivered or queued.'
        }
    }
    try {
        Write-ReleaseReport -Status 'failed' -FailureCode 'VPS_RELEASE_FAILED' -FailureMessage $message
    } catch {
        Write-Warning 'Durable release report could not be written.'
    }
    throw
} finally {
    if (-not [string]::IsNullOrWhiteSpace($temporaryRoot) -and (Test-Path -LiteralPath $temporaryRoot)) {
        Remove-Item -Recurse -Force -LiteralPath $temporaryRoot -ErrorAction SilentlyContinue
    }
}
