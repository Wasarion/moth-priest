# MCP bridge for MO2: an MCP client (e.g. the Claude desktop app) talks MCP over stdin/stdout,
# this script forwards each message to the MO2 plugin on 127.0.0.1.
# When MO2 is closed it answers by itself so the desktop app keeps the tools listed.

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$connFile = Join-Path $here 'connection.json'
$toolsFile = Join-Path $here 'tools.json'
$utf8 = New-Object System.Text.UTF8Encoding($false)
$stdin = New-Object System.IO.StreamReader([Console]::OpenStandardInput(), $utf8)
$stdout = New-Object System.IO.StreamWriter([Console]::OpenStandardOutput(), $utf8)
$stdout.AutoFlush = $true
$stdout.NewLine = "`n"

Add-Type -AssemblyName System.Net.Http
$client = New-Object System.Net.Http.HttpClient
$client.Timeout = [System.Threading.Timeout]::InfiniteTimeSpan   # every request below sets its own time limit
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$helloSeconds = 15        # for the plugin to say that it is there
$callSeconds = 40 * 60    # for a tool to finish (an install, LOOT, a long check)

function Log([string]$text) { [Console]::Error.WriteLine("mo2-bridge: $text") }

function Read-Json([string]$path) { return [IO.File]::ReadAllText($path, $utf8) | ConvertFrom-Json }

function Token-File([string]$path) {
    # The plugin keeps the token in this user's LOCALAPPDATA\Moth Priest (or, where that folder does not exist,
    # next to this script). A connection.json that names a file anywhere else is not followed.
    if (-not $path) { throw 'connection.json names no token file (is the plugin older than this bridge?)' }
    $full = [IO.Path]::GetFullPath($path)
    $ok = $full -eq [IO.Path]::GetFullPath((Join-Path $here 'connection.secret.json'))
    if (-not $ok -and $env:LOCALAPPDATA) {
        $own = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'Moth Priest')).TrimEnd('\') + '\'
        $ok = $full.StartsWith($own, [StringComparison]::OrdinalIgnoreCase)
    }
    if (-not $ok) { throw 'connection.json names a token file outside the plugin''s own folders' }
    return $full
}

function Ask-MO2([int]$port, [string]$path, [string]$token, [bool]$sendToken, [string]$body, [int]$seconds) {
    # One request to the program on the port. Its answer counts only if it comes with the proof: a keyed hash of
    # a random number we send along, which takes the token to make. Another program that merely holds the port
    # can't make it, and its answer is thrown away before any of it is read.
    $nonceBytes = New-Object byte[] 16
    $rng.GetBytes($nonceBytes)
    $nonce = -join ($nonceBytes | ForEach-Object { $_.ToString('x2') })
    $req = New-Object System.Net.Http.HttpRequestMessage([System.Net.Http.HttpMethod]::Post, "http://127.0.0.1:$port$path")
    $cts = New-Object System.Threading.CancellationTokenSource
    $resp = $null
    try {
        [void]$req.Headers.TryAddWithoutValidation('X-MO2-Nonce', $nonce)
        if ($sendToken) { [void]$req.Headers.TryAddWithoutValidation('X-MO2-Token', $token) }
        $req.Content = New-Object System.Net.Http.StringContent($body, $utf8, 'application/json')
        $cts.CancelAfter([TimeSpan]::FromSeconds($seconds))
        try {
            # ResponseHeadersRead: the proof is in the headers, so it is checked before the body is taken in.
            $resp = $client.SendAsync($req, [System.Net.Http.HttpCompletionOption]::ResponseHeadersRead, $cts.Token).GetAwaiter().GetResult()
        } catch {
            if ($cts.IsCancellationRequested) { throw "no answer from port $port within $seconds seconds" }
            throw
        }
        $code = [int]$resp.StatusCode
        if ($path -eq '/hello' -and $code -eq 404) { throw 'the plugin in MO2 is older than this bridge: update the plugin and restart MO2' }
        if ($code -lt 200 -or $code -gt 299) { throw "MO2 plugin answered HTTP $code" }

        $proof = ''
        [System.Collections.Generic.IEnumerable[string]]$values = $null
        if ($resp.Headers.TryGetValues('X-MO2-Proof', [ref]$values)) { $proof = [string]($values | Select-Object -First 1) }
        $hmac = New-Object System.Security.Cryptography.HMACSHA256 -ArgumentList (,$utf8.GetBytes($token))
        $want = -join ($hmac.ComputeHash($utf8.GetBytes($nonce)) | ForEach-Object { $_.ToString('x2') })
        $hmac.Dispose()
        if ($proof -cne $want) { throw "the program that answered on port $port did not prove that it is Moth Priest" }

        if ($code -ne 200) { return '' }
        return $utf8.GetString($resp.Content.ReadAsByteArrayAsync().GetAwaiter().GetResult())
    } finally {
        if ($null -ne $resp) { $resp.Dispose() }
        $req.Dispose()
        $cts.Dispose()
    }
}

function Send-ToMO2([string]$line) {
    # connection.json (next to this script) says where the token file is. That file lies in a folder only this
    # user can write, and holds the port and the token. The plugin writes both files when MO2 starts and removes
    # them when MO2 closes; the token is new at every start.
    $conn = Read-Json $connFile
    $secret = Read-Json (Token-File ([string]$conn.token_file))
    $port = 0
    if (-not [int]::TryParse([string]$secret.port, [ref]$port) -or $port -lt 1 -or $port -gt 65535) {
        throw 'the token file holds no valid port'
    }
    $token = [string]$secret.token
    if (-not $token) { throw 'the token file holds no token' }

    # First: who is on the port? Nothing is sent - not the token, not a word of the AI's message - until the
    # program there has proved that it is the plugin. This also keeps a silent program on the port from making
    # us wait for as long as a tool may take.
    [void](Ask-MO2 $port '/hello' $token $false '' $helloSeconds)
    return Ask-MO2 $port '/mcp' $token $true $line $callSeconds
}

function Reply-Offline([string]$line, [string]$why) {
    try { $msg = $line | ConvertFrom-Json } catch { return '' }
    if ($null -eq $msg.PSObject.Properties['id'] -or $null -eq $msg.method) { return '' }
    $id = ConvertTo-Json -InputObject $msg.id -Compress
    switch ([string]$msg.method) {
        'initialize' {
            $ver = [string]$msg.params.protocolVersion
            if (-not $ver) { $ver = '2025-06-18' }
            $verJson = ConvertTo-Json -InputObject $ver -Compress
            return '{"jsonrpc":"2.0","id":' + $id + ',"result":{"protocolVersion":' + $verJson + ',"capabilities":{"tools":{"listChanged":false}},"serverInfo":{"name":"moth-priest","version":"bridge"},"instructions":"MO2 is not running right now; tools work once the user starts MO2."}}'
        }
        'ping' { return '{"jsonrpc":"2.0","id":' + $id + ',"result":{}}' }
        'tools/list' {
            $tools = '[]'
            if (Test-Path $toolsFile) { $tools = [IO.File]::ReadAllText($toolsFile, $utf8).Trim() }
            return '{"jsonrpc":"2.0","id":' + $id + ',"result":{"tools":' + $tools + '}}'
        }
        'tools/call' {
            $text = ConvertTo-Json -InputObject "MO2 is not reachable ($why). Start Mod Organizer 2 (with the Moth Priest plugin enabled) and try again." -Compress
            return '{"jsonrpc":"2.0","id":' + $id + ',"result":{"content":[{"type":"text","text":' + $text + '}],"isError":true}}'
        }
        default {
            return '{"jsonrpc":"2.0","id":' + $id + ',"error":{"code":-32601,"message":"MO2 is not running"}}'
        }
    }
}

Log 'started'
while ($null -ne ($line = $stdin.ReadLine())) {
    if ([string]::IsNullOrWhiteSpace($line)) { continue }
    try {
        $reply = Send-ToMO2 $line
    } catch {
        $why = $_.Exception.GetBaseException().Message
        Log "offline reply: $why"
        $reply = Reply-Offline $line $why
    }
    if ($reply) { $stdout.WriteLine($reply.Trim()) }
}
Log 'stdin closed, exiting'
