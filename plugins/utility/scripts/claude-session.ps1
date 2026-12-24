# claude-session.ps1: run claude; restart it when /utility:fresh or /utility:refresh asks (max 3 in a row).
# The restart executor writes <state>\<this pid>.argv (a JSON list) and stops claude.
# Untested on Windows (spike S17). Install with: util-relaunch install-wrapper --shell pwsh
$base = if ($env:XDG_STATE_HOME) { $env:XDG_STATE_HOME } else { Join-Path $HOME '.local/state' }
$state = Join-Path $base 'claude-utility/relaunch'
New-Item -ItemType Directory -Force -Path $state | Out-Null
$env:CLAUDE_UTILITY_WRAPPER = '1'
$env:CLAUDE_UTILITY_LAUNCHER_PID = "$PID"

# record the exact argv (JSON array) so the executor does not have to read the process list
$orig = Join-Path $state "$PID.orig"
Get-ChildItem -Path $state -Filter '*.orig' -ErrorAction SilentlyContinue | ForEach-Object {
    $p = [IO.Path]::GetFileNameWithoutExtension($_.Name)
    if ($p -match '^\d+$' -and -not (Get-Process -Id ([int]$p) -ErrorAction SilentlyContinue)) { Remove-Item -Force $_.FullName }
}
function Save-Orig($a) { try { ConvertTo-Json -InputObject ([string[]]@($a)) -Compress | Set-Content -Encoding UTF8 -Path $orig } catch {} }
Save-Orig $args

# call the real binary, never the `claude` function that wraps this script
$exe = Get-Command claude -CommandType Application | Select-Object -First 1
# a request left under this pid by an earlier launcher is not ours: never start it
$req = Join-Path $state "$PID.argv"
Remove-Item -Force -ErrorAction SilentlyContinue $req, "$req.run"

& $exe @args
$rc = $LASTEXITCODE

$n = 0
while ((Test-Path $req) -and $n -lt 3) {
    $n++
    $run = "$req.run"
    Move-Item -Force $req $run
    $list = [string[]]@(Get-Content -Raw -Encoding UTF8 $run | ConvertFrom-Json -NoEnumerate)
    Remove-Item -Force $run
    Save-Orig $list
    & $exe @list
    $rc = $LASTEXITCODE
}
Remove-Item -Force -ErrorAction SilentlyContinue $orig
exit $rc
