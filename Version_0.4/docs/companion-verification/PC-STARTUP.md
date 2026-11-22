# Start the tester on your PC

The local tester now runs **15 cases** against either hosted system. Start the tester on your PC, leave that terminal open, and run verification commands from a second terminal. The AIMArk and companion systems remain hosted at their existing URLs; these commands do not redeploy either service.

Use `text-v1` for AIMArk and `companion-survey-v1` for the companion's observed interface. The companion's attached optional-text YAML differs from its live implementation, so its original strict profile remains available separately.

## The five added shared tests

| Test ID | Expected behavior |
| --- | --- |
| `empty-upload` | Both upload routes reject an empty PNG with HTTP 400 and a project error. |
| `corrupt-image` | Both routes reject a truncated PNG with HTTP 400. |
| `multiple-files` | Both routes reject two file parts with HTTP 400. |
| `mismatched-image-format` | Both routes reject valid JPEG contents named as PNG with HTTP 400. |
| `repeatable-download` | Two GET requests for one completed PNG job return identical decodable bytes and the expected profile-specific watermark. |

These are shared implementations used by both profiles, appended after the original ten cases. Each profile supplies its own valid upload fields and detector assertions. A completed suite can return HTTP 200 with failed cases; inspect the report or CLI exit code.

## Windows PowerShell setup

Open PowerShell and enter the backend directory:

```powershell
Set-Location 'C:\Users\PNF40\.vscode\ece-30861\Version_0.4'
```

If `.venv\Scripts\python.exe` already exists and its dependencies are installed, skip to starting the tester. Otherwise use a working Python 3.10 or newer interpreter to create an isolated environment. With the standard Python launcher:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

On the inspected PC, the `python` and `py` aliases were unavailable during verification. This installed application runtime was available and can instead create the environment:

```powershell
$pythonExe = 'C:\Program Files\WindowsApps\OpenAI.CodexPrimaryRuntime.v26-1119-907-0_26.1119.907.0_x64__3k8sg7r9htsxt\dependencies\python\python.exe'
& $pythonExe -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

That fallback path is specific to the installed application version on this PC. On another PC, use its working Python interpreter. Calling the virtual environment's Python directly avoids activation scripts and requires no PowerShell execution-policy change.

## Windows start the tester

In the first PowerShell terminal, from `Version_0.4`:

```powershell
$aimark = 'http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system'
$companion = 'https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system/'
$env:POD_SYSTEM_URLS = "$aimark,$companion"
$env:OWN_SYSTEM_URLS = $aimark
.\.venv\Scripts\python.exe -m uvicorn tester_service.api:app --host 127.0.0.1 --port 8001
```

The terminal remains occupied while the tester runs. Open [local API documentation](http://127.0.0.1:8001/docs), or use the second terminal below. Press **Ctrl+C** in the server terminal to stop it.

There is also a foreground launcher:

```powershell
.\scripts\start-tester.ps1
.\scripts\start-tester.ps1 -Port 8011
```

If policy blocks `.ps1` execution, use the direct Python startup block above. The launcher does not change execution policy. If you choose a different port, use that port in the verification commands too.

## Windows test both hosted systems

Open a second PowerShell terminal:

```powershell
Set-Location 'C:\Users\PNF40\.vscode\ece-30861\Version_0.4'
$tester = 'http://127.0.0.1:8001'
$aimark = 'http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system'
$companion = 'https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system/'

.\.venv\Scripts\python.exe -m tester_service.verify --tester-url $tester --target $aimark --profile text-v1 --output '.\aimark-15-tests.json'
.\.venv\Scripts\python.exe -m tester_service.verify --tester-url $tester --target $companion --profile companion-survey-v1 --output '.\companion-15-tests.json'
```

To run the exact optional-text profile against the companion as a strict contract comparison:

```powershell
.\.venv\Scripts\python.exe -m tester_service.verify --tester-url $tester --target $companion --profile text-v1 --output '.\companion-strict-15-tests.json'
```

Display an exported report's case results:

```powershell
$saved = Get-Content -LiteralPath '.\companion-15-tests.json' -Raw -Encoding UTF8 | ConvertFrom-Json
$saved.report.results | Format-Table test_id, outcome, message -Wrap
$saved.counts
```

The CLI returns 0 when all cases pass, 1 when cases fail, error, or skip, and 2 for setup, communication, or invalid-report errors. Read `$LASTEXITCODE` immediately after the CLI command. Every invocation creates a fresh test session; output files are replaced when their names already exist.

## Unix setup and startup

On Linux, macOS, or WSL, first enter your copy of the `Version_0.4` directory. In WSL on this PC, the Windows checkout is normally available through `/mnt/c`:

```bash
# WSL path; Linux/macOS users should substitute their checkout path.
cd /mnt/c/Users/PNF40/.vscode/ece-30861/Version_0.4
python3 -m venv .venv-unix
./.venv-unix/bin/python -m pip install -r requirements.txt
```

The Unix examples use `.venv-unix`, keeping it separate from Windows `.venv`. A Windows-created environment has `Scripts/python.exe` and should not be reused as a native Linux/macOS environment. Pass the Unix interpreter explicitly through the launcher's `PYTHON` setting.

Start the tester in the first terminal:

```bash
AIMARK='http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system'
COMPANION='https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system/'
export POD_SYSTEM_URLS="$AIMARK,$COMPANION"
export OWN_SYSTEM_URLS="$AIMARK"
./.venv-unix/bin/python -m uvicorn tester_service.api:app --host 127.0.0.1 --port 8001
```

Or use the Bash launcher, with no executable-bit change required:

```bash
PYTHON="$PWD/.venv-unix/bin/python" bash ./scripts/start-tester.sh
PYTHON="$PWD/.venv-unix/bin/python" PORT=8011 bash ./scripts/start-tester.sh
```

The process stays in the foreground; stop it with **Ctrl+C**. For a separate Unix environment, use its full interpreter path:

```bash
PYTHON='/home/me/venvs/aimark/bin/python' bash ./scripts/start-tester.sh
```

In a second terminal, from your `Version_0.4` checkout:

```bash
TESTER='http://127.0.0.1:8001'
AIMARK='http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system'
COMPANION='https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system/'
./.venv-unix/bin/python -m tester_service.verify --tester-url "$TESTER" --target "$AIMARK" --profile text-v1 --output aimark-15-tests.json
./.venv-unix/bin/python -m tester_service.verify --tester-url "$TESTER" --target "$COMPANION" --profile companion-survey-v1 --output companion-15-tests.json
```

Optional strict comparison and report formatting:

```bash
./.venv-unix/bin/python -m tester_service.verify --tester-url "$TESTER" --target "$COMPANION" --profile text-v1 --output companion-strict-15-tests.json
printf 'CLI exit code: %s\n' "$?"
./.venv-unix/bin/python -m json.tool companion-15-tests.json
```

## Also run your AIMArk system locally

You have the AIMArk backend source, so you can also run its system API locally in a third terminal. The companion's backend source was not supplied; its tests use the remote Lightsail URL.

PowerShell:

```powershell
Set-Location 'C:\Users\PNF40\.vscode\ece-30861\Version_0.4'
.\.venv\Scripts\python.exe -m uvicorn system_service.api:app --host 127.0.0.1 --port 8000
```

Unix, from `Version_0.4`:

```bash
./.venv-unix/bin/python -m uvicorn system_service.api:app --host 127.0.0.1 --port 8000
```

This standalone system's base is `http://127.0.0.1:8000`, without `/system`. Add that base to `POD_SYSTEM_URLS` in the tester's server terminal and restart the tester before selecting it. To run the combined browser and API application instead, use `.venv` Python with `main.py`; its system base includes `/system`.

## Reports and current deployment

See [expanded live results](verification.html) and the [full service guide](README.html). The five shared checks are implemented in `tester_service/shared_cases.py`; both profiles append the same five case IDs. The launcher scripts preserve explicitly supplied allowlist settings, so an existing `POD_SYSTEM_URLS` value must include every target you intend to test.

These commands run the updated code locally. The AWS-hosted tester still requires deployment of the updated source and configuration before it serves the expanded suite. No inspection session is needed to run these terminal commands.
