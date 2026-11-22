# AIMArk HTTP commands and verification guide

The deployed watermarking service, browser pages, and tester services were accessible over HTTP on **November 21, 2026**. Five API media round trips passed; the tester API passed **10 of 10 cases**, and the browser full tester passed **21 of 21 test groups** with no failures, errors, or skips. The independent HTTP verification recorded **49 passing checks across 58 requests**. These counts describe different checks and should not be added together.

Website root: [AIMArk Elastic Beanstalk deployment](http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com).

Use the job API for scripts and concurrent clients. Use the browser workflow when you need HTML upload and detection results. They use **different watermark formats**, so each output must be sent to its matching detector.

## Files and quick start

| File | Purpose |
| --- | --- |
| [README.html](README.html) | Searchable, printable human guide. Open locally in a browser; Print to PDF is available through the browser. |
| [README.md](README.md) | Same guide as portable Markdown for editors and agents. |
| [verification-report.html](verification-report.html) | Readable check results with links to the saved HTTP bodies. |
| [watermark.ps1](watermark.ps1) | Windows PowerShell client: submit, poll, download, and verify. |
| [watermark.sh](watermark.sh) | Bash client for Linux, macOS, and WSL: same workflow. |
| [agent-guide.json](agent-guide.json) | Endpoint inventory, workflow rules, limits, errors, and evidence for AI agents. |
| [system.openapi.json](system.openapi.json) | Importable system API contract, with the deployed server address. |
| [tester.openapi.json](tester.openapi.json) | Importable tester API contract, with the deployed server address. |
| `evidence/verification-results.json` | Request status, response headers, timestamps, hashes, and check results. |
| `evidence/responses/` | Actual saved HTML, JSON, and binary HTTP response bodies. |
| `evidence/samples/` | Small generated samples and marked copies used for live verification. |
| [verify_live.py](verify_live.py) | Reproduction utility for the verification, requiring Python, Pillow, and FFmpeg. |

Extract the ZIP before running commands. Start in the extracted `aimark-http-guide` directory. Ordinary commands below use `sample.png` as an example filename; substitute your own file or copy the included sample into the current directory. Each example writes its named output files in the current directory and may replace files with those names. The packaged client scripts instead require a new output directory.

### Windows PowerShell

Requires Windows PowerShell 5.1 or PowerShell 7 and `curl.exe`. Use **`curl.exe`**, because `curl` can be an alias for a different command in Windows PowerShell.

```powershell
$base = 'http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com'
$system = "$base/system"
$tester = "$base/tester"
Copy-Item -LiteralPath '.\evidence\samples\sample.png' -Destination '.\sample.png'
Invoke-RestMethod -Uri "$system/health"
```

Expected health response: `status = ok`.

Run a complete watermark workflow:

```powershell
.\watermark.ps1 -InputFile '.\sample.png' -Payload 'ECE30861 demo'
.\watermark.ps1 -InputFile 'C:\Media\photo with spaces.jpg' -Payload 'Team 7'
.\watermark.ps1 -InputFile 'C:\Media\clip.mp4' -OutputDirectory '.\new-video-results'
.\watermark.ps1 -InputFile '.\sample.png' -Payload '' -OutputDirectory '.\empty-text-results'
```

Omitting `-Payload` creates a marker whose recovered payload is JSON `null`. Passing `-Payload ''` requests an empty text payload. The script saves `watermarked.<extension>`, response JSON and headers, and `summary.json`; it prints the output directory. It retains the original file and stages a separate input copy.

If local policy blocks `.ps1` files, use the interactive PowerShell commands in the next section. The verification machine blocked script-file execution; no execution policy was changed. The PowerShell script passed syntax and argument-escaping checks, but its complete live execution was not verified on that machine.

### Linux macOS and WSL

Requires **Bash, curl, and Python 3**. The script uses Python's standard library to parse JSON; `jq` is not required. Invoke it with Bash, not `sh`.

```bash
BASE='http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com'
SYSTEM="$BASE/system"
TESTER="$BASE/tester"
cp evidence/samples/sample.png ./sample.png
curl --fail --silent --show-error --connect-timeout 10 --max-time 20 "$SYSTEM/health"
bash ./watermark.sh './sample.png' 'ECE30861 demo'
bash ./watermark.sh '/home/me/Media/photo with spaces.jpg' 'Team 7' './new-photo-results'
bash ./watermark.sh './clip.mp4'
bash ./watermark.sh './sample.png' '' './empty-text-results'
```

Positional arguments are `FILE [PAYLOAD] [OUTPUT_DIRECTORY]`. An omitted payload becomes `null`; `''` becomes empty text. To set a custom output directory with a null payload, use the PowerShell client or the manual workflow. `BASE_URL` sets a different website root; `POLL_TIMEOUT_SECONDS` sets the poll deadline, from 1 through 3600 seconds. The default is 120 seconds.

```bash
BASE_URL="$BASE" POLL_TIMEOUT_SECONDS=180 bash ./watermark.sh './recording.wav' 'Audio demo'
```

## Choose the correct workflow

| Detail | System job API | Browser HTML workflow |
| --- | --- | --- |
| Insert request | `POST /system/watermark-jobs` | `POST /insert_submit` |
| Multipart file field | `file` | `user-file` |
| Extra text | Optional `payload`, at most 64 Unicode characters | No payload field |
| Marker | Versioned metadata record | Fixed visual or audible marker |
| Detection request | `POST /system/detect` | `POST /detection` |
| Result | Job JSON and an individual binary download | HTML page and shared `/download` |
| Formats | PNG, JPEG, WAV, MP3, MP4 | PNG/JPEG, M4A/MP3/WAV, MP4/AVI/MOV, MPEG-2 extensions |
| File limit from backend | 100,000,000 bytes, decimal 100 MB | 524,288,000 bytes, 500 MiB |
| Concurrent clients | Individual job IDs | One shared current download per server process |

API extensions are `.png`, `.jpg`, `.jpeg`, `.wav`, `.mp3`, `.mp4`. Browser extensions are `.png`, `.jpg`, `.jpeg`, `.m4a`, `.mp3`, `.wav`, `.mp4`, `.avi`, `.mov`, `.mpg`, `.mpeg`, `.mpeg2`, `.mpeg-2`, `.m2v`. Actual media contents must match the format. Browser images and video must be at least 8 by 8 pixels.

Upload limits above come from the supplied backend, rather than a maximum-size live transfer test. The API allows 1,048,576 additional bytes for multipart overhead. The browser request cap is 501 MiB. Reverse proxies and processing deadlines can impose additional constraints.

## Manual API commands

These commands expose each HTTP step. For routine use, the packaged scripts add status checks, bounded polling, safe filename staging, and payload verification. Let curl generate the multipart boundary; do not manually set a multipart `Content-Type` header.

### Windows upload poll download and detect

Run the Windows initialization block first. The following uses the included PNG sample and an ASCII payload to keep interactive quoting simple.

```powershell
# A clean original should return detected=false.
curl.exe --fail --silent --show-error --max-time 30 --form 'file=@sample.png' "$system/detect"

# Submit once. HTTP 202 means accepted, not finished.
curl.exe --silent --show-error --connect-timeout 10 --max-time 120 --dump-header create.headers.txt --output create.json --write-out 'HTTP %{http_code}\n' --form 'file=@sample.png' --form-string 'payload=ECE30861 demo' "$system/watermark-jobs"
if ($LASTEXITCODE -ne 0) { throw 'Upload connection failed. Inspect create.json and create.headers.txt.' }
$created = Get-Content -LiteralPath '.\create.json' -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $created.id) { throw 'No job ID was returned. Inspect the HTTP status and create.json.' }

# Apply a two-minute polling deadline, including each request timeout.
$jobId = $created.id
$deadline = [DateTime]::UtcNow.AddSeconds(120)
do {
    $remaining = [int][Math]::Ceiling(($deadline - [DateTime]::UtcNow).TotalSeconds)
    if ($remaining -le 0) { throw 'Polling deadline reached; retain jobId and check later.' }
    $job = Invoke-RestMethod -Uri "$system/watermark-jobs/$jobId" -TimeoutSec ([Math]::Min(20, $remaining))
    $job | ConvertTo-Json -Depth 8
    if ($job.status -eq 'failed') { throw $job.error }
    if ($job.status -eq 'completed') { break }
    if ($job.status -notin @('queued', 'processing')) { throw 'Unexpected job status.' }
    Start-Sleep -Seconds 1
} while ($true)

# resultUrl is root-relative and ALREADY contains /system.
$resultUrl = [Uri]::new([Uri]"$base/", [string]$job.resultUrl).AbsoluteUri
curl.exe --fail --silent --show-error --max-time 120 --output 'api-marked.png' "$resultUrl"
if ($LASTEXITCODE -ne 0) { throw 'Download failed; do not use the output as a valid media file.' }
curl.exe --fail --silent --show-error --max-time 30 --form 'file=@api-marked.png' "$system/detect"
```

Expected final response:

```json
{"detected":true,"confidence":1.0,"mediaKind":"image","payload":"ECE30861 demo"}
```

The detector reports both positive and negative outcomes with HTTP 200. Read `detected`, not just the status code. `confidence` is binary for this implementation: 0.0 or 1.0. A metadata match does not establish authorship or whether arbitrary content was generated by AI.

### Unix upload poll download and detect

Run the Unix initialization block first. This complete example needs Python 3 for JSON parsing.

```bash
curl --fail --silent --show-error --max-time 30 --form 'file=@sample.png' "$SYSTEM/detect"

STATUS=$(curl --silent --show-error --connect-timeout 10 --max-time 120 --dump-header create.headers.txt --output create.json --write-out '%{http_code}' --form 'file=@sample.png' --form-string 'payload=ECE30861 demo' "$SYSTEM/watermark-jobs") || exit 1
[ "$STATUS" = 202 ] || { cat create.json; exit 1; }
JOB_ID=$(python3 -c 'import json; print(json.load(open("create.json"))["id"])') || exit 1

FINISHED=false
for ATTEMPT in {1..60}; do
    curl --fail --silent --show-error --max-time 20 --output job.json "$SYSTEM/watermark-jobs/$JOB_ID" || exit 1
    STATE=$(python3 -c 'import json; print(json.load(open("job.json"))["status"])') || exit 1
    printf '%s\n' "$STATE"
    case "$STATE" in
        completed) FINISHED=true; break ;;
        failed) cat job.json; exit 1 ;;
        queued|processing) sleep 2 ;;
        *) cat job.json; exit 1 ;;
    esac
done
[ "$FINISHED" = true ] || { printf 'Job still pending; retain JOB_ID and poll later.\n'; exit 1; }
RESULT_URL=$(python3 -c 'import json,sys,urllib.parse; print(urllib.parse.urljoin(sys.argv[1]+"/",json.load(open("job.json"))["resultUrl"]))' "$BASE") || exit 1
curl --fail --silent --show-error --max-time 120 --output api-marked.png "$RESULT_URL" || exit 1
curl --fail --silent --show-error --max-time 30 --form 'file=@api-marked.png' "$SYSTEM/detect"
```

The manual Unix loop has a maximum of 60 requests, each with a 20-second request timeout and two seconds between pending results. Its worst-case wall time can exceed two minutes. Use `watermark.sh` when a strict overall poll deadline is needed.

### More media and payload examples

The same API accepts audio and video. Download each result with its original extension and submit it to `/system/detect`.

```powershell
curl.exe --fail --silent --show-error --max-time 120 --form 'file=@voice.wav' --form-string 'payload=Interview 1' "$system/watermark-jobs"
curl.exe --fail --silent --show-error --max-time 120 --form 'file=@music.mp3' "$system/watermark-jobs"
curl.exe --fail --silent --show-error --max-time 120 --form 'file=@clip.mp4' --form-string 'payload=Demo video' "$system/watermark-jobs"
```

```bash
curl --fail --silent --show-error --max-time 120 --form 'file=@voice.wav' --form-string 'payload=Interview 1' "$SYSTEM/watermark-jobs"
curl --fail --silent --show-error --max-time 120 --form 'file=@music.mp3' "$SYSTEM/watermark-jobs"
curl --fail --silent --show-error --max-time 120 --form 'file=@clip.mp4' --form-string 'payload=Demo video' "$SYSTEM/watermark-jobs"
```

`--form-string` keeps leading `@`, `<`, and punctuation in payload text literal. Shell quotes group arguments and are removed by the shell. Use the packaged clients for filenames containing semicolons, embedded quotes, or other curl form syntax.

## Tester API commands

The tester API is an HTTP client of a system. Its setup creates a session on the target; its run executes one suite and returns a JSON report. The public target below was accepted during live verification. A future HTTP 403 means the target is absent from the tester's configured `POD_SYSTEM_URLS` allowlist.

### Windows tester workflow

```powershell
$setupBody = @{ target_url = $system } | ConvertTo-Json
$session = Invoke-RestMethod -Method Post -Uri "$tester/test/setup" -ContentType 'application/json' -Body $setupBody -TimeoutSec 20
$sessionId = $session.session_id
if (-not $sessionId) { throw 'Tester setup did not return a session ID.' }
$runBody = @{ session_id = $sessionId } | ConvertTo-Json

try {
    $report = Invoke-RestMethod -Method Post -Uri "$tester/test/run" -ContentType 'application/json' -Body $runBody -TimeoutSec 120
    $report.results | Format-Table test_id, outcome, message
} finally {
    # Retrieve the stored report even if the run request fails or times out.
    $queryId = [Uri]::EscapeDataString($sessionId)
    Invoke-RestMethod -Uri "$tester/test/report?session_id=$queryId" -TimeoutSec 20 | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath '.\tester-report.json' -Encoding UTF8
}
```

HTTP 409 from the final GET means the suite is still pending; wait briefly and repeat **GET report**, not POST run. A session supports only one run. For another run, create a new session.

### Unix tester workflow

JSON request files avoid shell-dependent escaping. Python writes the exact target URL and returned session ID.

```bash
python3 -c 'import json,sys; json.dump({"target_url":sys.argv[1]},open("tester-setup.json","w"))' "$SYSTEM"
curl --fail --silent --show-error --max-time 20 --header 'Content-Type: application/json' --data-binary @tester-setup.json --output tester-session.json "$TESTER/test/setup" || exit 1
SESSION_ID=$(python3 -c 'import json; print(json.load(open("tester-session.json"))["session_id"])') || exit 1
python3 -c 'import json,sys; json.dump({"session_id":sys.argv[1]},open("tester-run.json","w"))' "$SESSION_ID"

# Keep the HTTP status and response body even if the server aborts the run.
curl --silent --show-error --max-time 120 --header 'Content-Type: application/json' --data-binary @tester-run.json --dump-header tester-run.headers.txt --output tester-run-result.json --write-out 'HTTP %{http_code}\n' "$TESTER/test/run"
curl --silent --show-error --max-time 20 --get --data-urlencode "session_id=$SESSION_ID" --output tester-report.json --write-out 'HTTP %{http_code}\n' "$TESTER/test/report"
python3 -m json.tool tester-report.json
```

An HTTP 200 suite response may contain failed test cases. Inspect every `results[].outcome`: `pass`, `fail`, `error`, or `skip`. Coverage values of `null` mean unavailable measurement and are accompanied by `basis`; they do not mean zero coverage. During verification all ten cases were `pass`.

### Windows Command Prompt JSON example

The main Windows examples use PowerShell. In `cmd.exe`, set variables with `set` and place JSON in a file to avoid native quote escaping. This creates a tester session; save the returned ID for the run step.

```bat
set "BASE=http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com"
echo {"target_url":"%BASE%/system"}>tester-setup.json
curl.exe --fail --silent --show-error --max-time 20 -H "Content-Type: application/json" --data-binary @tester-setup.json "%BASE%/tester/test/setup"
```

## Optional system test sessions

Standalone watermark jobs do not require a session header. For a manually tracked system test, create a unique session and send its `X-Test-Session-Id` header on the upload, polls, download, and detection calls. Maintain the same context throughout. This header groups jobs; it is not authentication.

### Windows system session

```powershell
$systemSessionId = 'manual-' + [Guid]::NewGuid().ToString('N')
$body = @{ session_id = $systemSessionId; setup = @{} } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$system/test/setup" -ContentType 'application/json' -Body $body
curl.exe --fail --silent --show-error --max-time 20 --header "X-Test-Session-Id: $systemSessionId" "$system/health"
curl.exe --fail --silent --show-error --max-time 120 --header "X-Test-Session-Id: $systemSessionId" --form 'file=@sample.png' "$system/watermark-jobs"
Invoke-RestMethod -Uri "$system/test/report?session_id=$([Uri]::EscapeDataString($systemSessionId))" | ConvertTo-Json -Depth 10
```

### Unix system session

```bash
SYSTEM_SESSION_ID="manual-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
python3 -c 'import json,sys; json.dump({"session_id":sys.argv[1],"setup":{}},open("system-setup.json","w"))' "$SYSTEM_SESSION_ID"
curl --fail --silent --show-error --max-time 20 --header 'Content-Type: application/json' --data-binary @system-setup.json "$SYSTEM/test/setup"
curl --fail --silent --show-error --max-time 20 --header "X-Test-Session-Id: $SYSTEM_SESSION_ID" "$SYSTEM/health"
curl --fail --silent --show-error --max-time 120 --header "X-Test-Session-Id: $SYSTEM_SESSION_ID" --form 'file=@sample.png' "$SYSTEM/watermark-jobs"
curl --fail --silent --show-error --max-time 20 --get --data-urlencode "session_id=$SYSTEM_SESSION_ID" "$SYSTEM/test/report"
```

The last GET returns system code-coverage metadata, rather than the tester's case-results report. The current code counts are unavailable (`null`). IDs must be nonempty and at most 200 characters. Reusing a system setup ID returns HTTP 409. System and tester JSON bodies have a 16 KiB limit.

## HTML pages and browser workflows

| Browser address or request | Result verified over HTTP |
| --- | --- |
| `GET /` or `GET /insert` | 302 redirect to `/system` |
| `GET /system` | 200 watermark HTML form |
| `GET /detection` | 200 detection HTML form |
| `POST /insert_submit` | 200 HTML watermark result after a valid PNG upload |
| `GET /download` | 200 marked PNG attachment after that upload |
| `POST /detection` with original PNG | 303 redirect to `/detection/not-found` |
| `POST /detection` with browser-marked PNG | 303 redirect to `/detection/found` |
| `GET /detection/found` and `/detection/not-found` | 200 fixed result HTML pages |
| `GET /tester` | 200 tester HTML controls |
| `POST /tester/run` with `mode=full` | 303 redirect to the run's HTML status page |
| `GET /tester?run=ID` | 200 HTML test summary |
| `GET /tester/report/ID` | 200 JSON report attachment |
| `GET /assets/style.css` | 200 stylesheet |

Use **`/system` and `/tester` without trailing slashes** for HTML pages. `/system/` and `/tester/` returned HTTP 404 JSON from the API applications. API children such as `/system/health` remain valid.

### Windows save HTML watermark and detection results

```powershell
# Save a browser page without launching a browser.
curl.exe --fail --silent --show-error --location --max-time 20 --output watermark-form.html "$base/"

# Insert using the BROWSER file field, then immediately download its output.
curl.exe --fail --silent --show-error --max-time 120 --form 'user-file=@sample.png' --output browser-watermark-result.html "$base/insert_submit"
curl.exe --fail --silent --show-error --max-time 120 --output browser-marked.png "$base/download"

# Follow the detector's 303 to save the actual outcome HTML.
curl.exe --fail --silent --show-error --location --max-time 120 --form 'user-file=@browser-marked.png' --dump-header browser-detection.headers.txt --output browser-detection-result.html --write-out '%{url_effective}\n' "$base/detection"
```

### Unix save HTML watermark and detection results

```bash
curl --fail --silent --show-error --location --max-time 20 --output watermark-form.html "$BASE/"
curl --fail --silent --show-error --max-time 120 --form 'user-file=@sample.png' --output browser-watermark-result.html "$BASE/insert_submit"
curl --fail --silent --show-error --max-time 120 --output browser-marked.png "$BASE/download"
curl --fail --silent --show-error --location --max-time 120 --form 'user-file=@browser-marked.png' --dump-header browser-detection.headers.txt --output browser-detection-result.html --write-out '%{url_effective}\n' "$BASE/detection"
```

The final effective URL should end in `/detection/found`. Replacing `browser-marked.png` with `sample.png` should end in `/detection/not-found`. Do not add `--request POST` to these redirect-following commands: curl must switch to GET after the 303. Directly opening `/detection/found` always displays the fixed positive page; it is not evidence that any supplied file was checked.

The browser download is shared among clients in the same server process, and a new insertion clears/replaces it. Separate workers or Elastic Beanstalk instances may hold different state. Prefer the individual job API for automation. A saved HTML response can reference relative site assets; open the live URL for its fully styled presentation. The exported `README.html` itself is self-contained.

### Windows launch and export the HTML tester

```powershell
# mode=quick skips audio/video; mode=full checks all browser formats.
curl.exe --silent --show-error --max-time 20 --data 'mode=quick' --dump-header browser-run.headers.txt --output browser-run-redirect.html --write-out 'HTTP %{http_code}\n' "$base/tester/run"
$line = Get-Content -LiteralPath '.\browser-run.headers.txt' | Where-Object { $_ -match '^Location:' } | Select-Object -Last 1
if (-not $line) { throw 'No redirect returned; inspect browser-run-redirect.html and headers.' }
$location = ($line -replace '^Location:\s*', '').Trim()
$runId = [regex]::Match($location, '[?&]run=([0-9a-f]{32})').Groups[1].Value
if (-not $runId) { throw 'No valid browser run ID returned.' }
$browserRunUrl = [Uri]::new([Uri]"$base/", $location).AbsoluteUri
curl.exe --fail --silent --show-error --max-time 20 --output browser-tester-status.html "$browserRunUrl"
curl.exe --fail --silent --show-error --max-time 20 --output browser-tester-report.json "$base/tester/report/$runId"
```

### Unix launch and export the HTML tester

```bash
curl --silent --show-error --max-time 20 --data 'mode=quick' --dump-header browser-run.headers.txt --output browser-run-redirect.html --write-out 'HTTP %{http_code}\n' "$BASE/tester/run"
RUN_ID=$(python3 -c 'import pathlib,re; text=pathlib.Path("browser-run.headers.txt").read_text(); print(re.search(r"[?&]run=([0-9a-f]{32})",text).group(1))') || exit 1
curl --fail --silent --show-error --max-time 20 --output browser-tester-status.html "$BASE/tester?run=$RUN_ID"
curl --fail --silent --show-error --max-time 20 --output browser-tester-report.json "$BASE/tester/report/$RUN_ID"
python3 -m json.tool browser-tester-report.json
```

The first report may still have `status: running`. Repeat the two GET requests about every two seconds, with an overall client deadline of about 210 seconds. Stop on `passed`, `failed`, or `error`. A completed report contains `report.tests_run`, `report.failures`, `report.errors`, `report.skipped`, and `report.successful`. This browser tester checks installed server code in an isolated subprocess; the separate API tester also exercises its target over HTTP.

## API endpoint reference

All paths below are relative to the website root. GET responses are JSON except for the binary job result.

| Method | Path | Request | Successful response |
| --- | --- | --- | --- |
| GET | `/system/health` | None | 200 `status` |
| POST | `/system/watermark-jobs` | Multipart `file`, optional `payload` | 202 job JSON and `Location` header |
| GET | `/system/watermark-jobs/{jobId}` | ID from creation | 200 job state; completed includes `resultUrl` |
| GET | `/system/watermark-jobs/{jobId}/result` | Same job and session context | 200 binary attachment in original format |
| POST | `/system/detect` | Multipart `file` | 200 `detected`, `confidence`, `mediaKind`, `payload` |
| POST | `/system/test/setup` | JSON `session_id`, empty `setup` | 201 same session ID |
| GET | `/system/test/report` | Query `session_id` | 200 system coverage metadata |
| POST | `/tester/test/setup` | JSON `target_url` | 201 newly generated session ID |
| POST | `/tester/test/run` | JSON `session_id` | 200 report, even if individual cases fail |
| GET | `/tester/test/report` | Query `session_id` | 200 stored report after completion/abort |

Both services publish HTML API documentation and JSON schemas:

| Service | Swagger HTML | ReDoc HTML | OpenAPI JSON |
| --- | --- | --- | --- |
| System | [/system/docs](http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system/docs) | [/system/redoc](http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system/redoc) | [/system/openapi.json](http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system/openapi.json) |
| Tester | [/tester/docs](http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/tester/docs) | [/tester/redoc](http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/tester/redoc) | [/tester/openapi.json](http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/tester/openapi.json) |

All six returned HTTP 200; both `/docs/oauth2-redirect` pages also returned HTML 200. Interactive Swagger/ReDoc rendering depends on external CDN JavaScript. The browser automation tool blocked access to the live URL, so visual rendering and interactive controls were not verified in that browser. HTTP HTML retrieval, form submissions, redirects, and result bodies were verified independently.

Download a fresh schema snapshot:

```powershell
curl.exe --fail --silent --show-error --max-time 20 --output live-system.openapi.json "$system/openapi.json"
curl.exe --fail --silent --show-error --max-time 20 --output live-tester.openapi.json "$tester/openapi.json"
```

```bash
curl --fail --silent --show-error --max-time 20 --output live-system.openapi.json "$SYSTEM/openapi.json"
curl --fail --silent --show-error --max-time 20 --output live-tester.openapi.json "$TESTER/openapi.json"
```

The bundled importable system schema repairs three malformed nullable type entries in the live schema: literal JSON `null` in a `type` array becomes the JSON Schema string `"null"`. Both bundled schemas set absolute deployed server URLs. `x-export-metadata` records these changes and the original hashes. Raw live responses remain available under `evidence/responses/`.

## Errors timeouts and troubleshooting

| Observation | Meaning and next action |
| --- | --- |
| HTTP 202 on job creation | Accepted. Save the job ID and poll before downloading. |
| HTTP 400 | Missing/wrong field, invalid JSON/media, or payload longer than 64 characters. Read the error body. |
| HTTP 403 from tester setup | Target URL is outside `POD_SYSTEM_URLS`. An operator must configure the exact allowed system base. |
| HTTP 404 on `/system/` or `/tester/` | Remove the trailing slash to access the HTML page. |
| HTTP 404 on a job/session | Unknown ID or mismatched session header. Use the saved ID and original context. |
| HTTP 409 on result download | Job is pending or failed. Poll and inspect `status` and `error`. |
| HTTP 409 on tester report | Suite is not finished. Retry the GET after a short delay. |
| HTTP 409 on tester run | The session already started a suite. Retrieve its report; create a new session for another run. |
| HTTP 413 | Upload exceeds an application/proxy body limit. Reduce the file size. |
| HTTP 415 | The API does not accept this media format. Use PNG, JPEG, WAV, MP3, or MP4. |
| HTTP 500 on tester run | Suite aborted. GET its stored report using the same session ID. |
| curl exit 6 or HTTP 000 | DNS, network, or connection failure; no HTTP success occurred. |
| curl exit 28 | Request timed out. A remote job or tester run may continue; check its saved ID. |
| JSON/HTML saved as a media file | A failed response was saved. Inspect HTTP status and content type before using output. |
| Browser download differs or disappears | Shared per-process state or a different worker/instance. Switch to the job API. |
| Detector disagrees with another workflow | Match `/system/detect` to API output and `/detection` to browser output. |

For diagnosis, remove `--fail` and use `--include` to see a server error body:

```powershell
curl.exe --silent --show-error --include --max-time 20 "$system/watermark-jobs/unknown-id"
```

```bash
curl --silent --show-error --include --max-time 20 "$SYSTEM/watermark-jobs/unknown-id"
```

GET polls can be repeated with a deadline. Do not automatically retry job creation, tester setup, or tester run after a timeout: a request may already have created state. Keep any returned IDs and inspect reports first. A server's 200 response is not proof of a passing suite, and 202 is not proof that a job completed.

The provided HTTP endpoint worked. An HTTPS connection to the same hostname timed out during an eight-second connection attempt; TLS availability was not established. These examples therefore use the verified `http://` URL. Use non-sensitive media on this plaintext endpoint. The tested calls required no credentials. No AWS deployment or server configuration was changed.

## Verification scope and agent instructions

Live test requests used small synthetic samples. Direct API upload/download/detection checks covered PNG, JPEG, WAV, MP3, and MP4, including unmarked negatives, marked positives, and recovered payloads. Browser insertion/download/detection was independently checked with PNG. The browser full tester reported 21 passing groups covering its installed media/web suite; this is not equivalent to independently uploading all 14 formats through the public browser endpoints.

The verification did not establish maximum-size transfer behavior, load/concurrency behavior, multi-instance persistence, external-team interoperability, or visual browser rendering. The Bash client completed a live run under Git Bash with a Python command adapter; native Linux and macOS execution was not tested. Bash syntax and all embedded Python blocks were checked. The PowerShell script passed syntax and argument-escaping checks; local policy blocked `.ps1` execution. No backend changes were needed for the verified workflows.

For an AI agent:

1. Read `agent-guide.json`, then select the system API or browser protocol explicitly.
2. Use the absolute server in the corresponding OpenAPI file. Its paths are relative to `/system` or `/tester`; do not add that prefix twice.
3. For API watermarking, upload once, retain `id` and `Location`, poll to `completed`, resolve `resultUrl` against the website origin, download, and verify `detected` and `payload`.
4. Omit `X-Test-Session-Id` consistently for standalone jobs, or reuse the same prepared session on every operation.
5. Treat state-changing POST timeouts as uncertain. Bound polling, preserve error bodies, and inspect report outcomes.
6. Use the job API for concurrent tasks. Do not assume shared browser `/download` belongs to your task.
7. Keep response status, JSON booleans, null values, and numeric coverage distinct. Do not infer detection from a static HTML result URL.
8. Refer to saved evidence as a dated observation. Recheck health and required routes before a new run.

The saved main verification took place around **11:35 AM America/Indianapolis on November 21, 2026** (16:35 UTC). Request records preserve client UTC timestamps and server `Date` headers, which differ by several seconds. Request bodies contain only generated media and test labels. The full browser tester run ID and API session ID are retained in the evidence to make their results traceable.
