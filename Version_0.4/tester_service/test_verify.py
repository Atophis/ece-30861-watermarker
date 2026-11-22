"""Mock HTTP regressions for one-run verification and report recovery."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

from .verify import VerificationOptions, main, run_verification


TESTER = "https://tester.example/pod/tester"
TARGET = "https://system.example/system"
SESSION = "verification-session"


def report(outcome="pass", profile=None):
    value = {"session_id": SESSION, "target_url": TARGET,
             "results": [{"test_id": "roundtrip-png", "outcome": outcome, "message": "Recorded outcome."}],
             "coverage": {}}
    if profile is not None:
        value["profile"] = profile
    return value


class Clock:
    def __init__(self):
        self.elapsed = 0

    def now(self):
        return self.elapsed

    def sleep(self, seconds):
        self.elapsed += seconds


class VerifyTests(unittest.TestCase):
    def verify(self, handler, **changes):
        clock = Clock()
        options = VerificationOptions(TESTER + "/", TARGET + "/", **changes)
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            return run_verification(options, client, monotonic=clock.now, sleep=clock.sleep)

    def test_prefixed_lifecycle_sends_profile_then_only_session(self):
        calls = []

        def handler(request):
            calls.append((request.method, str(request.url), json.loads(request.content) if request.content else None))
            if request.url.path.endswith("/test/setup"):
                return httpx.Response(201, json={"session_id": SESSION})
            return httpx.Response(200, json=report())

        result = self.verify(handler)
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["counts"], {"pass": 1, "fail": 0, "error": 0, "skip": 0})
        self.assertEqual(calls, [("POST", TESTER + "/test/setup", {"target_url": TARGET, "profile": "text-v1"}),
                                 ("POST", TESTER + "/test/run", {"session_id": SESSION}),
                                 ("GET", TESTER + "/test/report?session_id=" + SESSION, None)])

    def test_run_500_recovers_stored_failure_and_preserves_error(self):
        run_error = {"message": "The suite aborted.", "source": "tester"}

        def handler(request):
            if request.url.path.endswith("/test/setup"):
                self.assertEqual(json.loads(request.content)["profile"], "companion-survey-v1")
                return httpx.Response(201, json={"session_id": SESSION})
            if request.url.path.endswith("/test/run"):
                return httpx.Response(500, json=run_error)
            return httpx.Response(200, json=report("error", "companion-survey-v1"))

        result = self.verify(handler, profile="companion-survey-v1")
        self.assertEqual(result["exit_code"], 1)
        self.assertEqual(result["statuses"], {"setup": 201, "run": 500, "report": 200})
        self.assertEqual(result["run"]["body"], run_error)
        self.assertEqual(result["report"], report("error", "companion-survey-v1"))

    def test_companion_profile_requires_report_to_confirm_opt_in(self):
        for actual_profile in (None, "text-v1", "companion-survey-v1"):
            with self.subTest(actual_profile=actual_profile):
                def handler(request):
                    if request.url.path.endswith("/test/setup"):
                        return httpx.Response(201, json={"session_id": SESSION})
                    return httpx.Response(200, json=report(profile=actual_profile))

                result = self.verify(handler, profile="companion-survey-v1")
                expected = 0 if actual_profile == "companion-survey-v1" else 2
                self.assertEqual(result["exit_code"], expected)
                self.assertEqual(result["counts"]["pass"], 1 if expected == 0 else 0)
                if expected == 2:
                    self.assertIn("profile", result["error"])

    def test_text_profile_allows_legacy_absence_but_rejects_present_mismatch(self):
        for actual_profile in (None, "text-v1", "companion-survey-v1"):
            with self.subTest(actual_profile=actual_profile):
                def handler(request):
                    if request.url.path.endswith("/test/setup"):
                        return httpx.Response(201, json={"session_id": SESSION})
                    return httpx.Response(200, json=report(profile=actual_profile))

                result = self.verify(handler)
                self.assertEqual(result["exit_code"], 2 if actual_profile == "companion-survey-v1" else 0)

    def test_cli_does_not_print_pass_for_ignored_companion_profile(self):
        def handler(request):
            if request.url.path.endswith("/test/setup"):
                return httpx.Response(201, json={"session_id": SESSION})
            return httpx.Response(200, json=report())

        with TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            client = httpx.Client(transport=httpx.MockTransport(handler))
            with patch("tester_service.verify.httpx.Client", return_value=client), redirect_stdout(StringIO()) as text:
                code = main(["--tester-url", TESTER, "--target", TARGET, "--profile", "companion-survey-v1",
                             "--output", str(output)])
            self.assertEqual(code, 2)
            self.assertNotIn("PASS ", text.getvalue())
            self.assertIn("0 pass", text.getvalue())

    def test_run_timeout_does_not_repeat_post_and_polls_pending_report(self):
        methods = []
        polls = 0

        def handler(request):
            nonlocal polls
            methods.append((request.method, request.url.path))
            if request.url.path.endswith("/test/setup"):
                return httpx.Response(201, json={"session_id": SESSION})
            if request.url.path.endswith("/test/run"):
                raise httpx.ReadTimeout("Run response timed out.", request=request)
            polls += 1
            if polls == 1:
                return httpx.Response(409, json={"message": "The suite has not ended.", "source": "tester"})
            return httpx.Response(200, json=report())

        result = self.verify(handler)
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["run"]["error"]["type"], "ReadTimeout")
        self.assertEqual([item["status"] for item in result["report_fetches"]], [409, 200])
        self.assertEqual(sum(method == "POST" for method, _ in methods), 2)

    def test_setup_rejection_is_saved_without_run(self):
        error = {"message": "Unapproved target.", "source": "tester"}
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(403, json=error)

        result = self.verify(handler)
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(result["setup"]["body"], error)
        self.assertEqual(result["statuses"], {"setup": 403, "run": None, "report": None})
        self.assertEqual(len(calls), 1)

    def test_report_polling_deadline_retains_session_without_rerun(self):
        run_posts = 0

        def handler(request):
            nonlocal run_posts
            if request.url.path.endswith("/test/setup"):
                return httpx.Response(201, json={"session_id": SESSION})
            if request.url.path.endswith("/test/run"):
                run_posts += 1
                raise httpx.ReadTimeout("Timed out.", request=request)
            return httpx.Response(409, json={"message": "The suite has not ended.", "source": "tester"})

        result = self.verify(handler, poll_deadline=2, poll_interval=1)
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(result["session_id"], SESSION)
        self.assertEqual(len(result["report_fetches"]), 2)
        self.assertEqual(run_posts, 1)

    def test_invalid_final_report_is_an_error_and_body_is_preserved(self):
        def handler(request):
            if request.url.path.endswith("/test/setup"):
                return httpx.Response(201, json={"session_id": SESSION})
            return httpx.Response(200, json={"not": "a report"})

        result = self.verify(handler)
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(result["report"], {"not": "a report"})

    def test_cli_exports_invalid_body_and_returns_error_without_crashing(self):
        def handler(request):
            if request.url.path.endswith("/test/setup"):
                return httpx.Response(201, json={"session_id": SESSION})
            return httpx.Response(200, json={"session_id": SESSION, "target_url": TARGET, "results": 3})

        with TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            client = httpx.Client(transport=httpx.MockTransport(handler))
            with patch("tester_service.verify.httpx.Client", return_value=client), redirect_stdout(StringIO()) as text:
                code = main(["--tester-url", TESTER, "--target", TARGET, "--output", str(output)])
            exported = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(code, 2)
            self.assertEqual(exported["report"]["results"], 3)
            self.assertIn("Error:", text.getvalue())
            self.assertIn("Saved:", text.getvalue())


if __name__ == "__main__":
    unittest.main()
