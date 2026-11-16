# claude-session.ps1: run claude; restart it when /utility:fresh or /utility:refresh asks (max 3 in a row).
# The restart executor writes <state>\<this pid>.argv (a JSON list) and stops claude.
# Untested on Windows (spike S17). Install with: util-relaunch install-wrapper --shell pwsh
$base = if ($env:XDG_STATE_HOME) { $env:XDG_STATE_HOME } else { Join-Path $HOME '.local/state' }
$state = Join-Path $base 'claude-utility/relaunch'
New-Item -ItemType Directory -Force -Path $state | Out-Null
$env:CLAUDE_UTILITY_WRAPPER = '1'
$env:CLAUDE_UTILITY_LAUNCHER_PID = "$PID"

# call the real binary, never the `claude` function that wraps this script
$exe = Get-Command claude -CommandType Application | Select-Object -First 1
& $exe @args
$rc = $LASTEXITCODE

$req = Join-Path $state "$PID.argv"
$n = 0
while ((Test-Path $req) -and $n -lt 3) {
    $n++
    $run = "$req.run"
    Move-Item -Force $req $run
    $list = [string[]]@(Get-Content -Raw -Encoding UTF8 $run | ConvertFrom-Json -NoEnumerate)
    Remove-Item -Force $run
    & $exe @list
    $rc = $LASTEXITCODE
}
exit $rc
