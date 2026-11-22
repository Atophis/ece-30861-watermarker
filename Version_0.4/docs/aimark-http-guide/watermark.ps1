<#
.SYNOPSIS
Watermark one file through the deployed /system HTTP API and verify its result.
.EXAMPLE
.\watermark.ps1 -InputFile '.\photo with spaces.png' -Payload 'ECE30861 demo'
.EXAMPLE
.\watermark.ps1 '.\clip.mp4' -OutputDirectory '.\my-new-results'
.NOTES
Windows PowerShell 5.1 or PowerShell 7, plus curl.exe. The output directory
must not already exist. This uses the metadata API, not the browser marker.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$InputFile,
    [AllowEmptyString()]
    [string]$Payload,
    [string]$BaseUrl = 'http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com',
    [string]$OutputDirectory = (Join-Path (Get-Location) ('aimark-results-' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ') + '-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))),
    [ValidateRange(1, 3600)]
    [int]$PollTimeoutSeconds = 120
)

$ErrorActionPreference = 'Stop'
$hasPayload = $PSBoundParameters.ContainsKey('Payload')
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Write-JsonFile([string]$Path, $Value) {
    [IO.File]::WriteAllText($Path, ($Value | ConvertTo-Json -Depth 20), $utf8)
}

function ConvertTo-WindowsArgument([string]$Value) {
    # .NET Framework ProcessStartInfo has no ArgumentList. Quote according to
    # Windows CRT rules, preserving quotes/backslashes in arbitrary payloads.
    $escaped = [regex]::Replace($Value, '(\\*)"', '$1$1\"')
    $escaped = [regex]::Replace($escaped, '(\\+)$', '$1$1')
    return '"' + $escaped + '"'
}

function Resolve-ServiceUrl([string]$Reference) {
    $resolved = New-Object Uri([Uri]($script:systemUrl + '/'), $Reference)
    $allowed = [Uri]($script:systemUrl + '/')
    if ($resolved.Scheme -ne $allowed.Scheme -or $resolved.Authority -ne $allowed.Authority -or
        -not $resolved.AbsolutePath.StartsWith($allowed.AbsolutePath, [StringComparison]::Ordinal)) {
        throw "The API supplied a URL outside the configured system service: $Reference"
    }
    return $resolved.AbsoluteUri
}

function Invoke-ApiCurl {
    param([string]$Name, [string]$Method, [string]$Url,
          [int]$ExpectedStatus = 200, [string[]]$FormArguments = @(),
          [string]$Destination, [int]$Timeout = 120)
    if (-not $Destination) { $Destination = "$Name.json" }
    $arguments = @('--silent', '--show-error', '--connect-timeout', '10', '--max-time', "$Timeout",
                   '--request', $Method, '--dump-header', "$Name.headers.txt", '--output', $Destination,
                   '--write-out', '%{http_code}') + $FormArguments + @($Url)
    $startInfo = New-Object System.Diagnostics.ProcessStartInfo
    $startInfo.FileName = $script:curlExecutable
    $startInfo.Arguments = (($arguments | ForEach-Object { ConvertTo-WindowsArgument $_ }) -join ' ')
    $startInfo.WorkingDirectory = (Get-Location).Path
    $startInfo.UseShellExecute = $false
    $startInfo.CreateNoWindow = $true
    $startInfo.RedirectStandardOutput = $true
    $startInfo.RedirectStandardError = $true
    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $startInfo
    [void]$process.Start()
    $errorTask = $process.StandardError.ReadToEndAsync()
    $statusText = $process.StandardOutput.ReadToEnd()
    $process.WaitForExit()
    $curlExit = $process.ExitCode
    $errorText = $errorTask.Result
    $process.Dispose()
    if ($errorText) { Write-Host $errorText.TrimEnd() }
    if ($curlExit -ne 0) {
        throw "curl failed for $Name (exit $curlExit). Inspect $Name.headers.txt and $Destination."
    }
    if ("$statusText".Trim() -ne "$ExpectedStatus") {
        throw "$Name returned HTTP $statusText; expected $ExpectedStatus. Inspect $Destination."
    }
    if ($Destination.EndsWith('.json')) {
        return (Get-Content -LiteralPath $Destination -Raw -Encoding UTF8 | ConvertFrom-Json)
    }
}

$script:curlExecutable = (Get-Command curl.exe -CommandType Application -ErrorAction Stop).Source
$inputItem = Get-Item -LiteralPath $InputFile
if ($inputItem.PSIsContainer) { throw 'InputFile must name one regular media file.' }
$extension = $inputItem.Extension.ToLowerInvariant()
if ($extension -notin @('.png', '.jpg', '.jpeg', '.wav', '.mp3', '.mp4')) {
    throw 'Supported API extensions: .png, .jpg, .jpeg, .wav, .mp3, .mp4.'
}
if ($inputItem.Length -gt 100000000) { throw 'The API file cap is 100,000,000 bytes.' }
# Count Unicode code points rather than UTF-16 code units (for emoji support).
if ($hasPayload -and [regex]::Matches($Payload, '[\uD800-\uDBFF][\uDC00-\uDFFF]|[\s\S]').Count -gt 64) {
    throw 'Payload must contain at most 64 Unicode characters.'
}
$base = [Uri]$BaseUrl
if (-not $base.IsAbsoluteUri -or $base.Scheme -notin @('http', 'https') -or $base.Query -or $base.Fragment -or $base.UserInfo) {
    throw 'BaseUrl must be an absolute HTTP(S) website root without credentials, query, or fragment.'
}
$script:systemUrl = $BaseUrl.TrimEnd('/') + '/system'
$resultDirectory = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
if (Test-Path -LiteralPath $resultDirectory) { throw "Choose a new OutputDirectory: $resultDirectory already exists." }
New-Item -ItemType Directory -Path $resultDirectory | Out-Null
# An ASCII staging filename also handles original names containing spaces,
# Unicode, semicolons, or curl form syntax without changing the original.
$stagedName = 'input' + $extension
Copy-Item -LiteralPath $inputItem.FullName -Destination (Join-Path $resultDirectory $stagedName)

Push-Location -LiteralPath $resultDirectory
try {
    $original = Invoke-ApiCurl -Name 'original-detection' -Method POST -Url "$script:systemUrl/detect" -FormArguments @('--form', "file=@$stagedName")
    $form = @('--form', "file=@$stagedName")
    if ($hasPayload) { $form += @('--form-string', ('payload=' + $Payload)) }
    $created = Invoke-ApiCurl -Name 'create-job' -Method POST -Url "$script:systemUrl/watermark-jobs" -ExpectedStatus 202 -FormArguments $form
    if (-not $created.id) { throw 'The create-job response did not contain an id.' }
    $locationLine = Get-Content -LiteralPath 'create-job.headers.txt' | Where-Object { $_ -match '^Location:\s*(.+)$' } | Select-Object -Last 1
    if (-not $locationLine) { throw 'The 202 response did not contain a Location header.' }
    $jobUrl = Resolve-ServiceUrl (($locationLine -replace '^Location:\s*', '').Trim())
    $deadline = [DateTime]::UtcNow.AddSeconds($PollTimeoutSeconds)
    do {
        $remaining = [int][Math]::Ceiling(($deadline - [DateTime]::UtcNow).TotalSeconds)
        if ($remaining -le 0) { throw "Polling timed out. The remote job may still finish: $jobUrl" }
        $job = Invoke-ApiCurl -Name 'job' -Method GET -Url $jobUrl -Timeout ([Math]::Min(30, $remaining))
        Write-Host "Job $($created.id): $($job.status)"
        if ($job.status -eq 'failed') { throw "Remote job failed: $($job.error)" }
        if ($job.status -eq 'completed') { break }
        if ($job.status -notin @('queued', 'processing')) { throw "Unexpected job status: $($job.status)" }
        Start-Sleep -Seconds 1
    } while ($true)
    if (-not $job.resultUrl) { throw 'The completed job did not contain resultUrl.' }
    $resultUrl = Resolve-ServiceUrl $job.resultUrl
    $markedName = 'watermarked' + $extension
    Invoke-ApiCurl -Name 'download' -Method GET -Url $resultUrl -Destination $markedName
    $detected = Invoke-ApiCurl -Name 'detection' -Method POST -Url "$script:systemUrl/detect" -FormArguments @('--form', "file=@$markedName")
    if ($detected.detected -ne $true) { throw 'The downloaded copy did not pass API watermark detection.' }
    if ($hasPayload -and $detected.payload -cne $Payload) { throw 'The recovered payload did not match the submitted payload.' }
    if (-not $hasPayload -and $null -ne $detected.payload) { throw 'An omitted payload should be returned as null.' }
    $summary = [ordered]@{
        verified_at_utc = [DateTime]::UtcNow.ToString('o')
        system_url = $script:systemUrl
        job_id = $created.id
        job_url = $jobUrl
        input_file = $inputItem.FullName
        output_file = (Join-Path $resultDirectory $markedName)
        original_detection = $original
        result_detection = $detected
    }
    Write-JsonFile -Path 'summary.json' -Value $summary
    Write-Host "Verified result: $(Join-Path $resultDirectory $markedName)"
    Write-Host "Report: $(Join-Path $resultDirectory 'summary.json')"
    $summary | ConvertTo-Json -Depth 20
}
finally {
    Pop-Location
}
