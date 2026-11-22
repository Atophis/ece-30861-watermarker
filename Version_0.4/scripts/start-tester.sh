#!/usr/bin/env bash
# Start the HTTP tester in this terminal; Ctrl+C stops it.
# Examples, from any working directory:
#   bash /path/to/Version_0.4/scripts/start-tester.sh
#   PORT=8010 BIND_ADDRESS=127.0.0.1 bash scripts/start-tester.sh
#   PYTHON=/path/to/python3 bash scripts/start-tester.sh
#   POD_SYSTEM_URLS=https://team.example/system bash scripts/start-tester.sh
# PYTHON is one executable name/path, without additional flags.
# Existing POD_SYSTEM_URLS and OWN_SYSTEM_URLS values, including empty, are kept.
# Install requirements.txt first; this launcher does not install packages.
set -euo pipefail
script_directory=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
backend_root=$(CDPATH= cd -- "$script_directory/.." && pwd)
port=${PORT:-8001}
bind_address=${BIND_ADDRESS:-127.0.0.1}
if [[ ! $port =~ ^[0-9]{1,5}$ ]] || (( 10#$port < 1 || 10#$port > 65535 )); then
    printf 'PORT must be an integer from 1 through 65535.\n' >&2
    exit 2
fi
if [[ ${PYTHON+x} ]]; then
    python_command=$PYTHON
elif [[ -x "$backend_root/.venv/bin/python" ]]; then
    python_command=$backend_root/.venv/bin/python
elif [[ -x "$backend_root/.venv/Scripts/python.exe" ]]; then
    # Git Bash can use the backend's Windows virtual environment.
    python_command=$backend_root/.venv/Scripts/python.exe
else
    python_command=python3
fi
if [[ -z $python_command ]] || ! command -v "$python_command" >/dev/null 2>&1; then
    printf 'Python was not found: %s. Install Python 3.10+ or set PYTHON to its executable path.\n' "$python_command" >&2
    exit 2
fi

# Package imports only: no application import or database creation.
if ! "$python_command" -B - "$backend_root" <<'PY'
import importlib
from pathlib import Path
import shlex
import sys
if sys.version_info < (3, 10):
    print('Python 3.10 or newer is required: ' + sys.executable, file=sys.stderr)
    raise SystemExit(2)
modules = ('flask', 'fastapi', 'uvicorn', 'httpx', 'python_multipart', 'yaml',
           'a2wsgi', 'mutagen', 'PIL', 'numpy', 'imageio_ffmpeg', 'reedsolo')
failures = []
for module in modules:
    try:
        importlib.import_module(module)
    except Exception as exc:
        failures.append(module + ': ' + type(exc).__name__ + ': ' + str(exc))
if failures:
    print('Missing or unusable dependencies for ' + sys.executable + ':', file=sys.stderr)
    for failure in failures:
        print('  ' + failure, file=sys.stderr)
    requirements = Path(sys.argv[1]) / 'requirements.txt'
    command = [sys.executable, '-m', 'pip', 'install', '-r', str(requirements)]
    print('Install with this interpreter before launching:', file=sys.stderr)
    print('  ' + ' '.join(shlex.quote(part) for part in command), file=sys.stderr)
    raise SystemExit(2)
PY
then
    printf 'Dependency preflight failed. Install dependencies, then launch again.\n' >&2
    exit 2
fi

aimark_system=http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com/system
companion_system=https://watermarking-photos.yawvjzrj1m7q6.us-east-2.cs.amazonlightsail.com/system
if [[ ! ${POD_SYSTEM_URLS+x} ]]; then
    export POD_SYSTEM_URLS=$aimark_system,$companion_system
else
    export POD_SYSTEM_URLS
fi
if [[ ! ${OWN_SYSTEM_URLS+x} ]]; then
    export OWN_SYSTEM_URLS=$aimark_system
else
    export OWN_SYSTEM_URLS
fi
display_address=$bind_address
if [[ $display_address == 0.0.0.0 ]]; then display_address=127.0.0.1; fi
if [[ $display_address == :: ]]; then display_address=::1; fi
if [[ $display_address == *:* ]]; then display_address="[$display_address]"; fi
cd -- "$backend_root"
printf 'Starting tester with %s\nAPI docs: http://%s:%s/docs\n' "$python_command" "$display_address" "$port"
printf 'Keep this terminal open. Press Ctrl+C to stop the tester.\n'
exec "$python_command" -m uvicorn tester_service.api:app --host "$bind_address" --port "$port"
