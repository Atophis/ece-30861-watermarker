#!/usr/bin/env bash
# Bash + curl + Python 3; works on macOS, Linux, and WSL.
# Usage: bash watermark.sh FILE [PAYLOAD] [OUTPUT_DIRECTORY]
# BASE_URL and POLL_TIMEOUT_SECONDS may be set in the environment.
# Omit PAYLOAD for a null payload; pass '' for an empty text payload.
# This uses the metadata API, not the browser's visible/audible marker.
set -euo pipefail

if (( $# < 1 || $# > 3 )); then
    printf 'Usage: bash %s FILE [PAYLOAD] [OUTPUT_DIRECTORY]\n' "$0" >&2
    exit 2
fi
command -v curl >/dev/null || { printf 'curl is required.\n' >&2; exit 2; }
command -v python3 >/dev/null || { printf 'Python 3 is required.\n' >&2; exit 2; }

input_file=$1
has_payload=false
payload=''
if (( $# >= 2 )); then has_payload=true; payload=$2; fi
base_url=${BASE_URL:-http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com}
poll_timeout=${POLL_TIMEOUT_SECONDS:-120}
system_url=${base_url%/}/system

# Validate before creating files. Stage under an ASCII name so curl's form
# parser never interprets punctuation from the original filename.
metadata=$(python3 - "$input_file" "$base_url" "$has_payload" "$payload" "$poll_timeout" <<'PY'
import json, pathlib, sys, urllib.parse
path = pathlib.Path(sys.argv[1]).expanduser().resolve(strict=True)
if not path.is_file(): raise SystemExit('FILE must name one regular media file.')
if path.suffix.lower() not in ('.png', '.jpg', '.jpeg', '.wav', '.mp3', '.mp4'):
    raise SystemExit('Supported API extensions: .png, .jpg, .jpeg, .wav, .mp3, .mp4.')
if path.stat().st_size > 100_000_000: raise SystemExit('The API file cap is 100,000,000 bytes.')
if sys.argv[3] == 'true' and len(sys.argv[4]) > 64: raise SystemExit('Payload must contain at most 64 Unicode characters.')
base = urllib.parse.urlsplit(sys.argv[2])
if base.scheme not in ('http', 'https') or not base.netloc or base.query or base.fragment or base.username or base.password:
    raise SystemExit('BASE_URL must be an absolute HTTP(S) website root without credentials, query, or fragment.')
try: timeout = int(sys.argv[5])
except ValueError: raise SystemExit('POLL_TIMEOUT_SECONDS must be an integer from 1 through 3600.')
if not 1 <= timeout <= 3600: raise SystemExit('POLL_TIMEOUT_SECONDS must be from 1 through 3600.')
print(json.dumps({'input': str(path), 'extension': path.suffix.lower()}))
PY
)
extension=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["extension"])' "$metadata")
if (( $# == 3 )); then
    output_directory=$3
else
    output_directory=$(python3 -c 'import datetime,uuid; print("aimark-results-"+datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"-"+uuid.uuid4().hex[:8])')
fi
output_directory=$(python3 - "$metadata" "$output_directory" <<'PY'
import json, pathlib, shutil, sys
data = json.loads(sys.argv[1])
out = pathlib.Path(sys.argv[2]).expanduser().resolve()
out.mkdir(parents=True, exist_ok=False)
shutil.copyfile(data['input'], out / ('input' + data['extension']))
print(out)
PY
)
cd "$output_directory"

api_call() {
    local name=$1 method=$2 url=$3 expected=$4 destination=$5 timeout=$6
    shift 6
    local status
    if ! status=$(curl --silent --show-error --connect-timeout 10 --max-time "$timeout" \
        --request "$method" --dump-header "$name.headers.txt" --output "$destination" \
        --write-out '%{http_code}' "$@" "$url"); then
        printf 'curl failed for %s. Inspect %s and %s.headers.txt.\n' "$name" "$destination" "$name" >&2
        return 1
    fi
    if [[ "$status" != "$expected" ]]; then
        printf '%s returned HTTP %s; expected %s. Inspect %s.\n' "$name" "$status" "$expected" "$destination" >&2
        return 1
    fi
}

resolve_url() {
    python3 - "$system_url" "$1" <<'PY'
import sys, urllib.parse
base = sys.argv[1].rstrip('/') + '/'
url = urllib.parse.urljoin(base, sys.argv[2])
a, b = urllib.parse.urlsplit(base), urllib.parse.urlsplit(url)
if (a.scheme, a.netloc) != (b.scheme, b.netloc) or not b.path.startswith(a.path):
    raise SystemExit('The API supplied a URL outside the configured system service.')
print(url)
PY
}

api_call original-detection POST "$system_url/detect" 200 original-detection.json 120 --form "file=@input$extension"
form=(--form "file=@input$extension")
if [[ "$has_payload" == true ]]; then form+=(--form-string "payload=$payload"); fi
api_call create-job POST "$system_url/watermark-jobs" 202 create-job.json 120 "${form[@]}"
job_url=$(python3 - <<'PY'
import json, pathlib
job = json.loads(pathlib.Path('create-job.json').read_text(encoding='utf-8'))
if not job.get('id'): raise SystemExit('The create-job response did not contain an id.')
locations = [line.split(':', 1)[1].strip() for line in pathlib.Path('create-job.headers.txt').read_text().splitlines() if line.lower().startswith('location:')]
if not locations: raise SystemExit('The 202 response did not contain a Location header.')
print(locations[-1])
PY
)
job_url=$(resolve_url "$job_url")
deadline=$((SECONDS + poll_timeout))
while true; do
    remaining=$((deadline - SECONDS))
    if (( remaining <= 0 )); then
        printf 'Polling timed out. The remote job may still finish: %s\n' "$job_url" >&2
        exit 1
    fi
    request_timeout=$remaining
    if (( request_timeout > 30 )); then request_timeout=30; fi
    api_call job GET "$job_url" 200 job.json "$request_timeout"
    status=$(python3 -c 'import json; print(json.load(open("job.json", encoding="utf-8"))["status"])')
    printf 'Job status: %s\n' "$status"
    case "$status" in
        completed) break ;;
        failed) python3 -c 'import json,sys; print(json.load(open("job.json", encoding="utf-8")).get("error", "Remote job failed"), file=sys.stderr)'; exit 1 ;;
        queued|processing) sleep 1 ;;
        *) printf 'Unexpected job status: %s\n' "$status" >&2; exit 1 ;;
    esac
done
result_url=$(python3 -c 'import json; print(json.load(open("job.json", encoding="utf-8"))["resultUrl"])')
result_url=$(resolve_url "$result_url")
api_call download GET "$result_url" 200 "watermarked$extension" 120
api_call detection POST "$system_url/detect" 200 detection.json 120 --form "file=@watermarked$extension"
python3 - "$metadata" "$system_url" "$job_url" "$has_payload" "$payload" "$extension" <<'PY'
import datetime, json, pathlib, sys
def read(name): return json.loads(pathlib.Path(name).read_text(encoding='utf-8'))
detection = read('detection.json')
if detection.get('detected') is not True: raise SystemExit('The downloaded copy did not pass API watermark detection.')
expected = sys.argv[5] if sys.argv[4] == 'true' else None
if detection.get('payload') != expected: raise SystemExit('The recovered payload did not match the submitted payload.')
summary = {'verified_at_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
           'system_url': sys.argv[2], 'job_id': read('create-job.json')['id'], 'job_url': sys.argv[3],
           'input_file': json.loads(sys.argv[1])['input'],
           'output_file': str(pathlib.Path('watermarked' + sys.argv[6]).resolve()),
           'original_detection': read('original-detection.json'), 'result_detection': detection}
pathlib.Path('summary.json').write_text(json.dumps(summary, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
print(json.dumps(summary, indent=2, ensure_ascii=False))
PY
printf 'Verified result: %s/watermarked%s\nReport: %s/summary.json\n' "$output_directory" "$extension" "$output_directory"
