"""Reproduce the AIMArk HTTP checks; creates only small synthetic media/jobs.

Uses Python 3 + Pillow for sample creation. FFmpeg is used only for MP3/MP4
generation. Network calls are bounded, and raw responses are retained locally.
This verification utility is separate from the simpler end-user client scripts.
"""
import argparse
import hashlib
import json
import mimetypes
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from datetime import datetime, timezone
from pathlib import Path

BASE = "http://aimark-env.eba-vhpawqa3.us-east-2.elasticbeanstalk.com"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=BASE)
    parser.add_argument("--ffmpeg", required=True)
    parser.add_argument("--out", type=Path, default=Path(__file__).parent / "evidence")
    parser.add_argument("--resume", action="store_true", help="Resume polling the browser tester from saved evidence")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    samples = args.out / "samples"
    samples.mkdir(exist_ok=True)
    raw = args.out / "responses"
    raw.mkdir(exist_ok=True)
    opener = urllib.request.build_opener(NoRedirect())
    records = []
    checks = []
    base = args.base.rstrip("/")

    def call(label, path, method="GET", body=None, content_type=None, timeout=20, headers=None):
        request_headers = {"User-Agent": "AIMArk-HTTP-Verification/1.0"}
        request_headers.update(headers or {})
        if content_type:
            request_headers["Content-Type"] = content_type
        url = urllib.parse.urljoin(base + "/", path)
        request = urllib.request.Request(url, data=body, method=method, headers=request_headers)
        start = time.monotonic()
        try:
            response = opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            response = exc
        except Exception as exc:
            record = {"label": label, "method": method, "url": url, "error": str(exc), "status": None}
            records.append(record)
            flush()
            print(json.dumps(record), flush=True)
            return record, b""
        with response:
            data = response.read()
            status = response.code
            response_headers = {key.title(): value for key, value in response.headers.items()}
        filename = f"{len(records)+1:03d}-{label}"
        ctype = response_headers.get("Content-Type", "")
        suffix = ".json" if "json" in ctype else ".html" if "html" in ctype else ".bin"
        response_file = raw / (filename + suffix)
        response_file.write_bytes(data)
        record = {
            "label": label, "method": method, "url": url, "status": status,
            "content_type": ctype, "headers": response_headers, "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "elapsed_seconds": round(time.monotonic()-start, 3),
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            "response_file": response_file.relative_to(args.out).as_posix(),
        }
        if "json" in ctype:
            try:
                record["json"] = json.loads(data)
            except ValueError:
                pass
        records.append(record)
        flush()
        print(f"{label}: {method} {path} -> {status} ({len(data)} bytes)", flush=True)
        return record, data

    def flush():
        (args.out / "verification-results.json").write_text(json.dumps({
            "base_url": base, "checked_at_utc": datetime.now(timezone.utc).isoformat(),
            "scope": "Public HTTP route checks and small synthetic media; no AWS console or large uploads.",
            "checks": checks, "requests": records,
        }, indent=2), encoding="utf-8")

    def check(name, passed, detail):
        checks.append({"name": name, "passed": bool(passed), "detail": detail})
        flush()
        print(f"CHECK {name}: {'PASS' if passed else 'FAIL'} {detail}", flush=True)

    def json_call(label, path, value, timeout=20):
        return call(label, path, "POST", json.dumps(value).encode(), "application/json", timeout)

    def multipart(file, field="file", fields=None):
        boundary = "aimark-" + uuid.uuid4().hex
        parts = []
        for key, value in (fields or {}).items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{file.name}"\r\nContent-Type: {mimetypes.guess_type(file.name)[0] or "application/octet-stream"}\r\n\r\n'.encode())
        parts.extend([file.read_bytes(), f"\r\n--{boundary}--\r\n".encode()])
        return b"".join(parts), "multipart/form-data; boundary=" + boundary

    def finish_browser(browser_run):
        location = browser_run["headers"]["Location"]
        run_id = urllib.parse.parse_qs(urllib.parse.urlsplit(location).query)["run"][0]
        deadline = time.monotonic() + 200
        while time.monotonic() < deadline:
            report, _ = call("browser-tester-report", "/tester/report/"+run_id)
            if report.get("json", {}).get("status") != "running":
                break
            time.sleep(2)
        call("browser-tester-final-html", location)
        check("browser-tester-passed", report.get("json", {}).get("status") == "passed", str(report.get("json", {}).get("report")))

    if args.resume:
        saved = json.loads((args.out / "verification-results.json").read_text(encoding="utf-8"))
        records[:] = saved["requests"]
        checks[:] = saved["checks"]
        for record in records:
            record["headers"] = {key.title(): value for key, value in record.get("headers", {}).items()}
        # Header names are case insensitive. Repair the initial harness comparison,
        # retaining the exact response body files and original response timestamps.
        by_label = {record["label"]: record for record in records}
        for item in checks:
            if item["name"] == "browser-original-negative":
                r = by_label["browser-original-detect"]
                item["passed"] = r["status"] == 303 and r["headers"].get("Location") == "/detection/not-found"
            elif item["name"] == "browser-round-trip":
                r = by_label["browser-marked-detect"]
                item["passed"] = by_label["browser-download"]["status"] == 200 and r["status"] == 303 and r["headers"].get("Location") == "/detection/found"
        finish_browser(by_label["browser-tester-run"])
        flush()
        print(json.dumps({"passed": sum(c["passed"] for c in checks), "failed": sum(not c["passed"] for c in checks), "requests": len(records)}), flush=True)
        return

    for label, path, expected in [
        ("root", "/", 302), ("insert-alias", "/insert", 302),
        ("watermark-html", "/system", 200), ("detection-html", "/detection", 200),
        ("tester-html", "/tester", 200), ("found-html", "/detection/found", 200),
        ("not-found-html", "/detection/not-found", 200), ("style-css", "/assets/style.css", 200),
        ("system-health", "/system/health", 200), ("system-docs", "/system/docs", 200),
        ("system-redoc", "/system/redoc", 200), ("system-openapi", "/system/openapi.json", 200),
        ("tester-docs", "/tester/docs", 200), ("tester-redoc", "/tester/redoc", 200),
        ("tester-openapi", "/tester/openapi.json", 200),
        ("system-trailing-slash", "/system/", 404), ("tester-trailing-slash", "/tester/", 404),
        ("unknown-job", "/system/watermark-jobs/aimark-verification-missing", 404),
        ("unknown-job-result", "/system/watermark-jobs/aimark-verification-missing/result", 404),
    ]:
        record, _ = call(label, path)
        check(label, record["status"] == expected, f"Expected HTTP {expected}; received {record['status']}")

    # Generated samples contain no user data and are small enough for routine checks.
    from PIL import Image
    image = Image.new("RGB", (96, 64), (40, 110, 175))
    image.save(samples / "sample.png")
    image.save(samples / "sample.jpg")
    with wave.open(str(samples / "sample.wav"), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        output.writeframes(b"\0\0" * 32000)
    commands = [
        [args.ffmpeg, "-v", "error", "-n", "-i", str(samples / "sample.wav"), str(samples / "sample.mp3")],
        [args.ffmpeg, "-v", "error", "-n", "-f", "lavfi", "-i", "color=c=blue:s=96x64:r=10:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(samples / "sample.mp4")],
    ]
    for command in commands:
        if not Path(command[-1]).exists():
            subprocess.run(command, check=True, capture_output=True, timeout=20)

    for extension in ("png", "jpg", "wav", "mp3", "mp4"):
        sample = samples / ("sample." + extension)
        payload = "AIMArk verification " + extension
        form, ctype = multipart(sample)
        original, _ = call("api-original-detect-"+extension, "/system/detect", "POST", form, ctype)
        check("api-original-unmarked-"+extension, original.get("json", {}).get("detected") is False,
              "Synthetic original must not contain the API metadata marker")
        form, ctype = multipart(sample, fields={"payload": payload})
        job, _ = call("api-submit-"+extension, "/system/watermark-jobs", "POST", form, ctype)
        check("api-submit-"+extension, job["status"] == 202, "Job creation must return 202")
        if job["status"] != 202:
            continue
        job_id = job["json"]["id"]
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            status, _ = call("api-poll-"+extension, "/system/watermark-jobs/"+job_id)
            if status.get("json", {}).get("status") in ("completed", "failed"):
                break
            time.sleep(0.5)
        check("api-completed-"+extension, status.get("json", {}).get("status") == "completed", str(status.get("json")))
        if status.get("json", {}).get("status") != "completed":
            continue
        downloaded, data = call("api-download-"+extension, status["json"]["resultUrl"])
        marked = samples / ("api-marked."+extension)
        marked.write_bytes(data)
        form, ctype = multipart(marked)
        detected, _ = call("api-marked-detect-"+extension, "/system/detect", "POST", form, ctype)
        value = detected.get("json", {})
        check("api-round-trip-"+extension, downloaded["status"] == 200 and value.get("detected") is True and value.get("payload") == payload, str(value))

    # Browser marker is a different protocol from the API metadata marker.
    sample = samples / "sample.png"
    form, ctype = multipart(sample, "user-file")
    negative, _ = call("browser-original-detect", "/detection", "POST", form, ctype)
    check("browser-original-negative", negative["status"] == 303 and negative.get("headers", {}).get("Location") == "/detection/not-found", "Expect 303 /detection/not-found")
    page, _ = call("browser-watermark-submit", "/insert_submit", "POST", form, ctype)
    check("browser-submit-html", page["status"] == 200 and "html" in page.get("content_type", ""), "Successful upload should render HTML")
    download, data = call("browser-download", "/download")
    marked = samples / "browser-marked.png"
    marked.write_bytes(data)
    form, ctype = multipart(marked, "user-file")
    positive, _ = call("browser-marked-detect", "/detection", "POST", form, ctype)
    check("browser-round-trip", download["status"] == 200 and positive["status"] == 303 and positive.get("headers", {}).get("Location") == "/detection/found", "Expect marked download and 303 /detection/found")

    # Bounded error checks: no large-body transfers or invalid browser insertion
    # (which would clear the globally shared browser download).
    invalid = samples / "unsupported.txt"
    invalid.write_text("Synthetic verification input", encoding="ascii")
    form, ctype = multipart(invalid)
    unsupported, _ = call("api-unsupported", "/system/watermark-jobs", "POST", form, ctype)
    check("api-unsupported", unsupported["status"] == 415, "Unsupported file -> 415")
    too_long, _ = call("api-long-payload", "/system/watermark-jobs", "POST", *multipart(sample, fields={"payload": "x"*65}))
    check("api-long-payload", too_long["status"] == 400, "65-character payload -> 400")

    sid = "aimark-verification-"+uuid.uuid4().hex
    setup, _ = json_call("system-test-setup", "/system/test/setup", {"session_id": sid, "setup": {}})
    report, _ = call("system-test-report", "/system/test/report?"+urllib.parse.urlencode({"session_id": sid}))
    check("system-test-session", setup["status"] == 201 and report["status"] == 200, "System test setup + coverage report reachable")
    public_setup, _ = json_call("tester-public-target-setup", "/tester/test/setup", {"target_url": base+"/system"})
    if public_setup["status"] == 201:
        target_setup = public_setup
    else:
        target_setup, _ = json_call("tester-local-target-setup", "/tester/test/setup", {"target_url": "http://127.0.0.1:8000/system"})
    check("tester-setup", target_setup["status"] == 201, "Tester setup must prepare an approved target")
    if target_setup["status"] == 201:
        session = target_setup["json"]["session_id"]
        run, _ = json_call("tester-api-run", "/tester/test/run", {"session_id": session}, timeout=65)
        report, _ = call("tester-api-report", "/tester/test/report?"+urllib.parse.urlencode({"session_id": session}))
        check("tester-run-report", run["status"] == 200 and report["status"] == 200, "Retrieve report even after a failed/aborted run")
    browser_run, _ = call("browser-tester-run", "/tester/run", "POST", b"mode=full", "application/x-www-form-urlencoded")
    check("browser-tester-start", browser_run["status"] == 303, "Expected 303 redirect after browser tester start")
    if browser_run["status"] == 303:
        finish_browser(browser_run)
    flush()
    print(json.dumps({"passed": sum(c["passed"] for c in checks), "failed": sum(not c["passed"] for c in checks), "requests": len(records)}), flush=True)


if __name__ == "__main__":
    main()
