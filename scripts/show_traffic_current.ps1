# Prints what GET /api/v1/traffic/current answers right now, one line per
# checkpoint and direction, with the observed time in Singapore time (SGT).
# Read-only: it sends one GET and writes nothing.
#
# Use it to check the app's Home screen against the API at the same moment
# (Phase 9 guide, section 14, P9-O3): pull Home down to refresh, then run:
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\show_traffic_current.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\show_traffic_current.ps1 -Port 8001
#
# Port 8000 is the real API, 8001 the demonstration API, 8011 a test-mode API.

param(
    [int]$Port = 8000
)

$ErrorActionPreference = 'Stop'
$url = "http://127.0.0.1:$Port/api/v1/traffic/current"
$sgt = [TimeSpan]::FromHours(8)

try {
    $health = Invoke-RestMethod "http://127.0.0.1:$Port/api/v1/health"
    "API on port {0}: database_mode={1} demo_mode={2}" -f $Port, $health.database_mode, $health.demo_mode
} catch {
    "No API answers on port $Port ($($_.Exception.Message))"
    exit 1
}

$answer = Invoke-RestMethod $url
"Read at {0} SGT; data_source={1}" -f ([DateTimeOffset]::UtcNow.ToOffset($sgt).ToString('d MMM yyyy, HH:mm:ss')), $answer.data_source
foreach ($checkpoint in $answer.checkpoints) {
    foreach ($d in $checkpoint.directions) {
        $observed = 'none'
        if ($d.observed_to) {
            $observed = ([DateTimeOffset]::Parse($d.observed_to)).ToOffset($sgt).ToString('d MMM yyyy, HH:mm') + ' SGT'
        }
        $total = 'none'
        if ($d.counts) { $total = $d.counts.total }
        $level = 'none'
        if ($d.congestion_level) {
            $level = $d.congestion_level
            if ($d.level_is_provisional) { $level += ' (provisional)' }
        } elseif ($d.level_unavailable_reason) {
            $level = 'none (' + $d.level_unavailable_reason + ')'
        }
        $paired = ''
        if ($d.paired_estimate) {
            $pairedLevel = $d.paired_estimate.congestion_level
            if (-not $pairedLevel) { $pairedLevel = 'none' }
            $paired = ' paired=' + $pairedLevel
        }
        "{0} {1}: status={2} level={3} vehicles={4} observed={5}{6}" -f $checkpoint.checkpoint_code, $d.direction, $d.status, $level, $total, $observed, $paired
    }
}
