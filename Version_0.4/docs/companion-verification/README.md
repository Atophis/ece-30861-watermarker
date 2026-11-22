# Testing AIMArk and the companion service

The tester supports both configured system URLs, with separate sessions and stored reports. Both profiles now have fifteen cases: the previous ten plus five shared upload/download checks. The optional-text profile remains the default. An explicit companion profile tests the survey and audio protocol observed on the Lightsail service.

Start with [PC setup and startup commands](PC-STARTUP.html) for Windows PowerShell and Unix installation, foreground launch, and verification commands for both URLs.

The attached `project(6).yaml` describes optional text payloads, but the live companion rejects custom text with HTTP 400 and `Custom text payload is not supported.` Images/video instead take `ai_status` and repeated `ai_tools`; audio takes only a file. Selecting the companion profile is an explicit compatibility choice, not a claim that the companion satisfies the attached YAML.

## Verified results on November 21 2026

| System | Profile | Passed | Failed | Errors | Skipped |
| --- | --- | --- | --- | --- | --- |
| AIMArk Elastic Beanstalk | Expanded `text-v1` | 15 | 0 | 0 | 0 |
| Companion Lightsail | Expanded strict `text-v1` | 7 | 8 | 0 | 0 |
| Companion Lightsail | Expanded `companion-survey-v1` | 13 | 2 | 0 | 0 |

All five companion media round trips passed under its explicit profile: PNG, JPEG, WAV, MP3, and MP4. Known image/video survey vectors matched exactly; marked audio decoded and was detected. Independent jobs, health, unsupported-file errors, and unknown-job errors also passed.

Local validation passed 74 regression tests, including two independently hosted targets, profile persistence, legacy database migration, shared malformed-upload/download checks, multipart encoding, and opt-in MIME handling. The full browser/media suite passed all 21 groups. The CLI's ten checks are included in the full regression count and should not be added again.

Two companion checks fail. Sending `ai_status` twice returns HTTP 202 rather than the expected HTTP 400 for an ambiguous single-valued field. Sending two files also returns HTTP 202 on job creation; the strict-profile run additionally observed HTTP 200 from detection with two files. Both failures remain visible. No changes were made to the companion server.

An initial compatibility run used a generated 128-pixel MP4 and observed the companion's internal watermark verification fail. The final run uses the same bundled MP4 fixture as the original suite and passes. Both reports are retained. The companion serves WAV as `audio/x-wav`; only its compatibility profile accepts that alias, while still decoding the file as WAV and checking detection. The original text profile retains its exact `audio/wav` requirement.

## System and tester addresses

| Role | Base URL |
| --- | --- |
| AIMArk system | `http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system` |
| Companion system | `https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system` |
| Local standalone tester | `http://127.0.0.1:8001` |
| Combined AIMArk tester | `http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/tester` |

Target system bases may end with `/`; the tester normalizes that trailing slash. Pass the full service base, including `/system`, not a `/test/setup` URL. The tester base includes `/tester` only when using the combined deployment. Job links returned without `/system` are resolved within the selected target service by the tester client.

Both public systems and the existing local development addresses are approved by default in the updated code. Only AIMArk and local development systems are labeled as our own systems. An explicit `POD_SYSTEM_URLS` setting replaces the defaults and must include both systems if both should be available. `OWN_SYSTEM_URLS` affects self-test coverage labeling; it does not authorize targets.

## Start the updated tester on Windows

Open PowerShell in `Version_0.4`. Use the same Python environment that has `requirements.txt` installed. Python 3.10 or newer is required. For an existing virtual environment, substitute `.\.venv\Scripts\python.exe` for `python`.

```powershell
$aimark = 'http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system'
$companion = 'https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system/'
$env:POD_SYSTEM_URLS = "$aimark,$companion"
$env:OWN_SYSTEM_URLS = $aimark
python -m uvicorn tester_service.api:app --host 127.0.0.1 --port 8001
```

In a second PowerShell terminal, again start in `Version_0.4`:

```powershell
$aimark = 'http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system'
$companion = 'https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system/'
$tester = 'http://127.0.0.1:8001'

# Expanded suite on AIMArk: all fifteen passed at the verification date.
python -m tester_service.verify --tester-url $tester --target $aimark --profile text-v1 --output '.\aimark-report.json'

# Same original suite on the companion: retains specification mismatches.
python -m tester_service.verify --tester-url $tester --target $companion --profile text-v1 --output '.\companion-strict-report.json'

# Explicit compatibility profile for the companion's actual interface.
python -m tester_service.verify --tester-url $tester --target $companion --profile companion-survey-v1 --output '.\companion-report.json'
$LASTEXITCODE
```

Each command starts a new session and writes a JSON export. Exit code 0 means every case passed; 1 means at least one case failed, errored, or was skipped; 2 means setup, communication, validation, or report retrieval failed. The output file is replaced if it already exists.

## Start the updated tester on Linux macOS or WSL

Run from `Version_0.4` with its dependencies installed. Use your virtual environment's `python` if preferred.

```bash
AIMARK='http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system'
COMPANION='https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system/'
export POD_SYSTEM_URLS="$AIMARK,$COMPANION"
export OWN_SYSTEM_URLS="$AIMARK"
python3 -m uvicorn tester_service.api:app --host 127.0.0.1 --port 8001
```

In a second terminal, from `Version_0.4`:

```bash
AIMARK='http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system'
COMPANION='https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system/'
TESTER='http://127.0.0.1:8001'
python3 -m tester_service.verify --tester-url "$TESTER" --target "$AIMARK" --profile text-v1 --output aimark-report.json
python3 -m tester_service.verify --tester-url "$TESTER" --target "$COMPANION" --profile text-v1 --output companion-strict-report.json
python3 -m tester_service.verify --tester-url "$TESTER" --target "$COMPANION" --profile companion-survey-v1 --output companion-report.json
printf 'Last command exit code: %s\n' "$?"
```

## Use the three HTTP tester endpoints directly

The setup body now accepts an optional `profile`. Omitting it always selects `text-v1`; the tester does not guess a profile from an error or change it during a run. The selected profile is stored with the session and appears in new reports.

```json
{
  "target_url": "https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system/",
  "profile": "companion-survey-v1"
}
```

PowerShell example:

```powershell
$tester = 'http://127.0.0.1:8001'
$body = @{
    target_url = 'https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system/'
    profile = 'companion-survey-v1'
} | ConvertTo-Json
$session = Invoke-RestMethod -Method Post -Uri "$tester/test/setup" -ContentType 'application/json' -Body $body -TimeoutSec 20
$runBody = @{ session_id = $session.session_id } | ConvertTo-Json
$report = Invoke-RestMethod -Method Post -Uri "$tester/test/run" -ContentType 'application/json' -Body $runBody -TimeoutSec 160
$report.results | Format-Table test_id, outcome, message
Invoke-RestMethod -Uri "$tester/test/report?session_id=$($session.session_id)" | ConvertTo-Json -Depth 20
```

Unix example using a JSON request file:

```bash
TESTER='http://127.0.0.1:8001'
cat > companion-setup.json <<'JSON'
{"target_url":"https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system/","profile":"companion-survey-v1"}
JSON
curl --fail --silent --show-error --max-time 20 -H 'Content-Type: application/json' --data-binary @companion-setup.json --output companion-session.json "$TESTER/test/setup"
SESSION_ID=$(python3 -c 'import json; print(json.load(open("companion-session.json"))["session_id"])')
python3 -c 'import json,sys; json.dump({"session_id":sys.argv[1]},open("companion-run.json","w"))' "$SESSION_ID"
curl --silent --show-error --max-time 160 -H 'Content-Type: application/json' --data-binary @companion-run.json --output companion-run-result.json --write-out 'HTTP %{http_code}\n' "$TESTER/test/run"
curl --silent --show-error --max-time 20 --get --data-urlencode "session_id=$SESSION_ID" --output companion-final-report.json --write-out 'HTTP %{http_code}\n' "$TESTER/test/report"
python3 -m json.tool companion-final-report.json
```

The CLI is preferable for unattended use: after a run timeout or HTTP 500, it retrieves the stored report and polls HTTP 409 within a deadline. It does not repeat the run POST. Each session can run only once; create a new setup for a new run. HTTP 200 reports can contain failures, so inspect every outcome. Coverage values of `null` remain unavailable measurements, not zero.

## Time budgets and Elastic Beanstalk deployment

The original text suite keeps a 45-second target-call budget and a five-second individual-call timeout. The companion profile uses a 120-second suite budget and up to 20 seconds per target call, bounded by the remaining suite budget. Setup retains its ten-second target-call budget. The CLI defaults to a 160-second request timeout and up to 180 additional seconds of report polling.

The updated source includes `.platform/nginx/conf.d/tester_timeouts.conf`, setting nginx upstream read/send timeouts to 180 seconds. Elastic Beanstalk loads `.conf` extensions from this directory into the nginx HTTP block. See [AWS reverse proxy configuration](https://docs.aws.amazon.com/elasticbeanstalk/latest/dg/platforms-linux-extend.proxy.html). Load-balancer idle timeouts or more specific proxy settings can still interrupt the run response; preserve the session ID and retrieve its report.

The already deployed AIMArk tester returned HTTP 403 when asked to prepare the companion. These local changes have **not** been deployed to AWS. To enable the public tester, deploy the updated application and configure these environment properties on the tester host:

```text
POD_SYSTEM_URLS=http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system,https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system
OWN_SYSTEM_URLS=http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system
```

Include the complete application, new tester modules, updated `tester.openapi.yaml`, `.platform`, and existing `testing/fixtures` in the deployment. Uploading only this documentation folder is insufficient. An old tester may ignore the new profile field; use the updated service and check the returned report's `profile`. Existing stored sessions migrate to `text-v1`; previously finalized reports remain unchanged.

## Evidence and contract exports

| File | Meaning |
| --- | --- |
| [aimark-expanded.json](aimark-expanded.json) | Current fifteen-case suite against AIMArk, 15 pass. |
| [companion-expanded-strict.json](companion-expanded-strict.json) | Current strict suite against the companion, 7 pass and 8 fail. |
| [companion-expanded.json](companion-expanded.json) | Current companion profile, 13 pass and 2 fail. |
| [aimark-baseline.json](aimark-baseline.json) | Historical ten-case suite against AIMArk, 10 pass. |
| [companion-baseline.json](companion-baseline.json) | The same unchanged suite against the companion, 4 pass and 6 fail. |
| [companion-profile.json](companion-profile.json) | Earlier ten-case companion profile, 9 pass and 1 fail. |
| [companion-profile-initial.json](companion-profile-initial.json) | Earlier profile observation with generated-video and MIME differences retained. |
| [companion-probes.json](companion-probes.json) | Actual response bodies explaining custom-text rejection and short-audio failures. |
| [companion-provided.openapi.yaml](companion-provided.openapi.yaml) | Verbatim copy of the supplied YAML, kept as reference data. |
| [companion-provided.openapi.json](companion-provided.openapi.json) | Importable normalized copy with the deployed service base. |
| [contracts.json](contracts.json) | Machine-readable supplied-versus-observed comparison and source hashes. |
| [local-test-results.json](local-test-results.json) | Current local regression run, 74 tests passed. |
| [local-browser-regression.json](local-browser-regression.json) | Full legacy browser/media regression run, 21 groups passed. |
| [cli-test-results.json](cli-test-results.json) | Latest CLI profile and recovery checks, 10 passed. |

The supplied YAML contains duplicate `components` sections. Its normalized JSON merges them recursively so `responses.Error` is retained, and replaces three literal-null schema types with the JSON Schema string `"null"`. Export metadata records each change. The supplied file itself was not edited. Its optional-text semantics remain intact in the normalized export; it is not a fabricated description of the companion's survey protocol.

The same fifteen test IDs are used in both profiles for comparison. The last five share their implementation in `tester_service/shared_cases.py`: empty files, truncated images, multiple files, mismatched image contents/extensions, and repeatable downloads. Their valid insertion fields and watermark assertions are profile-specific. Images/video in the companion profile use independent fixed 14-byte hex vectors. Audio checks decoded media, detection, confidence, and job isolation without asserting an undocumented text-payload mapping. Rich ten-second nonsilent audio is used because the companion failed verification on the original quarter-second silent samples.

The previous AIMArk browser full tester's 21 groups are local code regression checks, rather than a portable external-system API. The companion does not expose the same Flask browser result routes or OpenAPI documentation URL. This comparison exercises the shared system/test API, not the companion's private regression runner. No maximum-size upload, load test, or multi-instance durability test was performed. No browser inspection session was opened for this task.
