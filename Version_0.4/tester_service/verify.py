"""Run one tester HTTP session and export its responses and stored report.

Example:
    python -m tester_service.verify --tester-url http://localhost:8001 \
        --target https://peer.example/system/ --profile text-v1 --output report.json

The run POST is sent once. A timeout or HTTP 500 is recovered through report
GETs, never by starting the suite again. Exit codes: 0 all cases pass; 1 any
case fails, errors, or is skipped; 2 setup, transport, or invalid-report errors.
"""

import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import time
from urllib.parse import unquote, urlsplit

import httpx


PROFILES = ("text-v1", "companion-survey-v1")
OUTCOMES = ("pass", "fail", "error", "skip")


@dataclass(frozen=True)
class VerificationOptions:
    tester_url: str
    target_url: str
    profile: str = "text-v1"
    timeout: float = 160
    poll_deadline: float = 180
    poll_interval: float = 1


def _utc_now():
    return datetime.now(timezone.utc).isoformat()


def _base_url(value, label):
    if not isinstance(value, str) or not value or any(ord(char) <= 32 or ord(char) == 127 for char in value):
        raise ValueError(f"Supply an HTTP(S) {label} base URL without whitespace.")
    try:
        parsed = urlsplit(value)
        invalid_port = parsed.port == 0
    except ValueError as exc:
        raise ValueError(f"Supply a valid HTTP(S) {label} base URL.") from exc
    decoded_path = unquote(parsed.path)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or invalid_port
            or parsed.username is not None or "?" in value or "#" in value
            or "\\" in decoded_path or any(part in (".", "..") for part in decoded_path.split("/"))):
        raise ValueError(f"Supply an HTTP(S) {label} base without credentials, query, fragment, or dot path components.")
    return parsed.geturl().rstrip("/")


def _request(client, method, url, timeout, body=None):
    record = {"method": method, "url": url, "status": None}
    try:
        response = client.request(method, url, json=body, timeout=timeout)
    except httpx.RequestError as exc:
        record["error"] = {"type": type(exc).__name__, "message": str(exc)}
        return record
    record["status"] = response.status_code
    record["content_type"] = response.headers.get("Content-Type", "")
    try:
        record["body"] = response.json()
    except ValueError:
        record["body"] = response.text
    return record


def _valid_report(report, session_id, target, expected_profile="text-v1"):
    if not isinstance(report, dict) or report.get("session_id") != session_id:
        return "Stored report is not a JSON object with the expected session_id."
    if report.get("target_url") != target:
        return "Stored report target_url does not match the selected system."
    # Older testers can omit profile only for the original text contract. An
    # opt-in run must confirm that the server actually selected that profile.
    if report.get("profile", "text-v1") != expected_profile:
        return "Stored report profile does not confirm the requested test profile."
    results = report.get("results")
    if not isinstance(results, list) or not results:
        return "Stored report has no test results."
    for item in results:
        if (not isinstance(item, dict) or item.get("outcome") not in OUTCOMES
                or not isinstance(item.get("test_id"), str) or not item["test_id"].strip()
                or not isinstance(item.get("message"), str) or not item["message"].strip()):
            return "Stored report contains an invalid test result."
    if not isinstance(report.get("coverage"), dict):
        return "Stored report is missing its coverage object."
    return None


def run_verification(options, client, *, monotonic=time.monotonic, sleep=time.sleep):
    """Exercise setup/run/report once; return an export record without writing files."""
    record = {
        "format": "aimark-tester-verification",
        "format_version": "1.0.0",
        "started_at_utc": _utc_now(),
        "tester_url": options.tester_url,
        "target_url": options.target_url,
        "profile": options.profile,
        "session_id": None,
        "setup": None,
        "run": None,
        "report_fetches": [],
        "report_status": None,
        "report": None,
        "counts": {outcome: 0 for outcome in OUTCOMES},
    }

    def finish(code, error=None):
        record["exit_code"] = code
        record["finished_at_utc"] = _utc_now()
        record["statuses"] = {
            "setup": record["setup"]["status"] if record["setup"] else None,
            "run": record["run"]["status"] if record["run"] else None,
            "report": record["report_status"],
        }
        if error:
            record["error"] = error
        return record

    try:
        tester = _base_url(options.tester_url, "tester")
        target = _base_url(options.target_url, "target system")
        if options.profile not in PROFILES:
            raise ValueError("Unknown test profile.")
        for name in ("timeout", "poll_deadline", "poll_interval"):
            value = getattr(options, name)
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be a positive finite number.")
    except (ValueError, TypeError) as exc:
        return finish(2, str(exc))
    record.update(tester_url=tester, target_url=target)
    setup = _request(client, "POST", tester + "/test/setup", options.timeout,
                     {"target_url": target, "profile": options.profile})
    record["setup"] = setup
    setup_body = setup.get("body")
    if setup["status"] != 201:
        return finish(2, "Tester setup did not return HTTP 201; inspect the saved setup response.")
    if (not isinstance(setup_body, dict) or not isinstance(setup_body.get("session_id"), str)
            or not setup_body["session_id"].strip() or len(setup_body["session_id"]) > 200):
        return finish(2, "Tester setup did not return a valid session_id.")
    session_id = setup_body["session_id"]
    record["session_id"] = session_id
    record["run"] = _request(client, "POST", tester + "/test/run", options.timeout,
                             {"session_id": session_id})
    # Always retrieve the persisted report, including after an ambiguous run timeout.
    # In particular, never repeat the run POST for this session.
    report_url = str(httpx.URL(tester + "/test/report", params={"session_id": session_id}))
    deadline = monotonic() + options.poll_deadline
    while True:
        remaining = deadline - monotonic()
        if remaining <= 0:
            return finish(2, "Report polling deadline expired; retain the saved session_id for later GET retrieval.")
        response = _request(client, "GET", report_url, min(options.timeout, remaining))
        record["report_fetches"].append(response)
        record["report_status"] = response["status"]
        if response["status"] == 200:
            record["report"] = response.get("body")
            invalid = _valid_report(record["report"], session_id, target, options.profile)
            if invalid:
                return finish(2, invalid)
            counts = Counter(item["outcome"] for item in record["report"]["results"])
            record["counts"] = {outcome: counts[outcome] for outcome in OUTCOMES}
            return finish(0 if counts["pass"] == len(record["report"]["results"]) else 1)
        if response["status"] == 409:
            # A rejected run did not start a suite; one GET still preserves any
            # existing report, but waiting cannot repair its request validation.
            if record["run"]["status"] not in (None, 200, 500):
                return finish(2, "Tester rejected the run and no finished report is available; inspect the saved responses.")
            sleep(min(options.poll_interval, max(0, deadline - monotonic())))
            continue
        if response["status"] is None:
            # Read-only report retrieval can safely retry within the deadline.
            sleep(min(options.poll_interval, max(0, deadline - monotonic())))
            continue
        return finish(2, "Report retrieval did not return HTTP 200 or pending HTTP 409; inspect the saved response.")


def _positive_number(value):
    try:
        result = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use a positive number of seconds.") from exc
    if not math.isfinite(result) or result <= 0:
        raise argparse.ArgumentTypeError("Use a positive finite number of seconds.")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tester-url", required=True, help="Full tester base, including /tester when mounted.")
    parser.add_argument("--target", required=True, help="Full approved system base, including its deployment prefix.")
    parser.add_argument("--profile", choices=PROFILES, default="text-v1")
    parser.add_argument("--output", required=True, type=Path, help="JSON export path; existing file is replaced.")
    parser.add_argument("--timeout", "--request-timeout", type=_positive_number, default=160,
                        help="Per-request timeout in seconds (default: 160).")
    parser.add_argument("--poll-deadline", type=_positive_number, default=180,
                        help="Maximum report-polling time in seconds after run (default: 180).")
    parser.add_argument("--poll-interval", type=_positive_number, default=1,
                        help="Seconds between pending report GETs (default: 1).")
    args = parser.parse_args(argv)
    options = VerificationOptions(args.tester_url, args.target, args.profile,
                                  args.timeout, args.poll_deadline, args.poll_interval)
    with httpx.Client(follow_redirects=False) as client:
        record = run_verification(options, client)
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"Could not save report: {exc}")
        return 2
    print(f"Target: {record['target_url']} | Profile: {record['profile']}")
    print(f"Session: {record['session_id'] or 'not created'} | HTTP statuses: {record['statuses']}")
    if (record["exit_code"] in (0, 1) and isinstance(record["report"], dict)
            and isinstance(record["report"].get("results"), list)):
        for item in record["report"]["results"]:
            if isinstance(item, dict):
                print(f"{str(item.get('outcome', '?')).upper():5} {item.get('test_id', '?')}: {item.get('message', '')}")
    print("Cases: " + ", ".join(f"{count} {outcome}" for outcome, count in record["counts"].items()))
    if record.get("error"):
        print("Error: " + record["error"])
    print(f"Saved: {args.output.resolve()}")
    return record["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
