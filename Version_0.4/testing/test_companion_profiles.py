"""HTTP regressions for explicit profiles, durable selection, and strict checks.

The target and tester run on independent loopback sockets. Profile dispatch
tests substitute small cases; the two-target regression executes the original
fifteen-case text contract, including real media uploads and downloads.
"""

from contextlib import ExitStack, closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import httpx

from system_service.api import create_app as create_system
from tester_service import api as tester_api
from tester_service.cases import CASES, download
from tester_service.checks import check_health
from tester_service.client import TargetClient, TargetResponse
from testing.http_server import serve


TEXT_PROFILE = "text-v1"
COMPANION_PROFILE = "companion-survey-v1"


def prefixed_system(database, prefix):
    mounted = FastAPI()
    mounted.mount(prefix, create_system(database))
    return mounted


class WavAliasDownloadClient:
    """Only fake transport for the shared download helper's MIME policy."""

    job_id = "11111111-1111-4111-8111-111111111111"
    job_path = "/watermark-jobs/" + job_id

    def __init__(self):
        self.calls = []

    def request(self, method, path):
        self.calls.append((method, path))
        if (method, path) == ("GET", self.job_path):
            job = {"id": self.job_id, "status": "completed", "mediaKind": "audio",
                   "createdAt": "2026-11-21T12:00:00+00:00", "resultUrl": self.job_path + "/result"}
            return TargetResponse(200, {}, json.dumps(job).encode())
        if (method, path) == ("GET", self.job_path + "/result"):
            return TargetResponse(200, {"Content-Type": "audio/x-wav"}, b"marked-WAV-bytes")
        raise AssertionError(f"Unexpected fake download request: {method} {path}")

    def link_path(self, link):
        return link


class CompanionProfileHttpTests(unittest.TestCase):
    def test_default_download_rejects_wav_mime_alias(self):
        client = WavAliasDownloadClient()
        media = ("sample.wav", b"original-WAV-bytes", "audio/wav")
        with self.assertRaisesRegex(AssertionError, "Content-Type was audio/x-wav; expected audio/wav"):
            download(client, media, client.job_id, client.job_path)

    def test_companion_download_accepts_explicit_wav_mime_alias(self):
        client = WavAliasDownloadClient()
        media = ("sample.wav", b"original-WAV-bytes", "audio/wav")
        marked = download(client, media, client.job_id, client.job_path,
                          accepted_mime_types=("audio/wav", "audio/x-wav"))
        self.assertEqual(marked, ("sample.wav", b"marked-WAV-bytes", "audio/wav"))
        self.assertEqual(client.calls, [("GET", client.job_path), ("GET", client.job_path + "/result")])

    def setup_session(self, client, target, profile=None):
        body = {"target_url": target}
        if profile is not None:
            body["profile"] = profile
        response = client.post("/test/setup", json=body)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["session_id"]

    def run_session(self, client, session, **extra):
        response = client.post("/test/run", json={"session_id": session, **extra})
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        saved = client.get("/test/report", params={"session_id": session})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json(), report)
        return report

    def test_one_tester_runs_full_text_suite_on_two_origins_and_prefixes(self):
        with TemporaryDirectory() as directory, ExitStack() as resources:
            root = Path(directory)
            first_origin = resources.enter_context(serve(prefixed_system(root / "first.sqlite3", "/pod-a/system")))
            second_origin = resources.enter_context(serve(prefixed_system(root / "second.sqlite3", "/partner/system")))
            first = first_origin + "/pod-a/system"
            second = second_origin + "/partner/system"
            self.assertNotEqual(first_origin, second_origin)
            database = root / "tester.sqlite3"
            app = tester_api.create_app(database, approved_targets=[first, second], own_targets=[first])
            reports = {}
            with serve(app) as tester, httpx.Client(base_url=tester, timeout=90, trust_env=False) as client:
                first_session = self.setup_session(client, first + "/")
                second_session = self.setup_session(client, second, TEXT_PROFILE)
                self.assertNotEqual(first_session, second_session)
                for target, session in ((first, first_session), (second, second_session)):
                    with self.subTest(target=target):
                        pending = client.get("/test/report", params={"session_id": session})
                        self.assertEqual(pending.status_code, 409)
                        report = self.run_session(client, session)
                        self.assertEqual(report["target_url"], target)
                        self.assertEqual(report["profile"], TEXT_PROFILE)
                        self.assertEqual(report["session_id"], session)
                        self.assertEqual([item["test_id"] for item in report["results"]], [name for name, _ in CASES])
                        self.assertEqual({item["outcome"] for item in report["results"]}, {"pass"}, report["results"])
                        self.assertEqual("model" in report["coverage"], target == first)
                        self.assertEqual(client.post("/test/run", json={"session_id": session}).status_code, 409)
                        reports[session] = report

            # A fresh tester process must retrieve each target's own saved report.
            restarted = tester_api.create_app(database, approved_targets=[first, second], own_targets=[first])
            with serve(restarted) as tester, httpx.Client(base_url=tester, timeout=20, trust_env=False) as client:
                for session, report in reports.items():
                    self.assertEqual(client.get("/test/report", params={"session_id": session}).json(), report)

    def test_explicit_profile_survives_restart_and_run_cannot_replace_it(self):
        selected = []

        def text_case(client):
            selected.append(TEXT_PROFILE)
            return check_health(client)

        def companion_case(client):
            selected.append(COMPANION_PROFILE)
            check_health(client)
            return "The selected companion case ran."

        def mismatch(_client):
            raise AssertionError("A profile-specific mismatch stays a failed result.")

        by_profile = {
            TEXT_PROFILE: (("text-case", text_case),),
            COMPANION_PROFILE: (("companion-case", companion_case), ("mismatch", mismatch)),
        }
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with serve(prefixed_system(root / "system.sqlite3", "/system")) as origin:
                target = origin + "/system"
                database = root / "tester.sqlite3"
                with patch.object(tester_api, "cases_for_profile", side_effect=lambda profile: by_profile[profile]):
                    app = tester_api.create_app(database, approved_targets=[target], own_targets=[])
                    with serve(app) as tester, httpx.Client(base_url=tester, timeout=20, trust_env=False) as client:
                        default_session = self.setup_session(client, target)
                        companion_session = self.setup_session(client, target, COMPANION_PROFILE)
                    self.assertEqual(selected, [])

                    restarted = tester_api.create_app(database, approved_targets=[target], own_targets=[])
                    with serve(restarted) as tester, httpx.Client(base_url=tester, timeout=20, trust_env=False) as client:
                        companion = self.run_session(client, companion_session, profile=TEXT_PROFILE)
                        self.assertEqual(companion["profile"], COMPANION_PROFILE)
                        self.assertEqual([item["test_id"] for item in companion["results"]], ["companion-case", "mismatch"])
                        self.assertEqual([item["outcome"] for item in companion["results"]], ["pass", "fail"])
                        self.assertIn("stays a failed result", companion["results"][1]["message"])
                        default = self.run_session(client, default_session)
                        self.assertEqual(default["profile"], TEXT_PROFILE)
                        self.assertEqual(default["results"][0]["test_id"], "text-case")
                        self.assertEqual(default["results"][0]["outcome"], "pass")
                    self.assertEqual(selected, [COMPANION_PROFILE, TEXT_PROFILE])

                    final_app = tester_api.create_app(database, approved_targets=[target], own_targets=[])
                    with serve(final_app) as tester, httpx.Client(base_url=tester, timeout=20, trust_env=False) as client:
                        self.assertEqual(client.get("/test/report", params={"session_id": companion_session}).json(), companion)
                        self.assertEqual(client.get("/test/report", params={"session_id": default_session}).json(), default)

    def test_default_text_profile_reports_incompatible_target_as_failure(self):
        """A target rejecting text payloads must not silently select a new suite."""
        submissions = []
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target_app = FastAPI()

            @target_app.post("/partner/system/watermark-jobs")
            async def reject_text_contract(request: Request):
                async with request.form() as form:
                    submissions.append(tuple(form.keys()))
                return JSONResponse({"code": "bad_request", "message": "Custom text payload is not supported."}, status_code=400)

            target_app.mount("/partner/system", create_system(root / "system.sqlite3"))
            with serve(target_app) as origin:
                target = origin + "/partner/system"
                app = tester_api.create_app(root / "tester.sqlite3", approved_targets=[target], own_targets=[])
                with serve(app) as tester, httpx.Client(base_url=tester, timeout=90, trust_env=False) as client:
                    session = self.setup_session(client, target)
                    report = self.run_session(client, session)
                    self.assertEqual(report["profile"], TEXT_PROFILE)
                    self.assertEqual([item["test_id"] for item in report["results"]], [name for name, _ in CASES])
                    results = {item["test_id"]: item for item in report["results"]}
                    self.assertEqual(results["health"]["outcome"], "pass")
                    self.assertEqual(results["roundtrip-png"]["outcome"], "fail")
                    self.assertIn("HTTP 400", results["roundtrip-png"]["message"])
                    self.assertTrue(any("payload" in fields for fields in submissions))
                    self.assertFalse(any("ai_status" in fields for fields in submissions))

    def test_invalid_profiles_are_rejected_before_contacting_target(self):
        with TemporaryDirectory() as directory:
            target = "http://127.0.0.1:12345/system"
            app = tester_api.create_app(Path(directory) / "tester.sqlite3", approved_targets=[target], own_targets=[])
            with serve(app) as tester, httpx.Client(base_url=tester, timeout=20, trust_env=False) as client:
                with patch.object(TargetClient, "request", side_effect=AssertionError("Invalid profile contacted target")) as request:
                    for profile in ("unknown", "", None, 7, [], {}):
                        with self.subTest(profile=profile):
                            response = client.post("/test/setup", json={"target_url": target, "profile": profile})
                            self.assertEqual(response.status_code, 400, response.text)
                            self.assertEqual(response.json()["source"], "tester")
                    request.assert_not_called()

    def test_legacy_database_sessions_migrate_to_text_without_rewriting_reports(self):
        old_report = {"session_id": "old-finished", "target_url": "http://old.example/system", "results": [], "coverage": {}}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with serve(prefixed_system(root / "system.sqlite3", "/legacy/system")) as origin:
                target = origin + "/legacy/system"
                database = root / "tester.sqlite3"
                with closing(sqlite3.connect(database)) as connection:
                    connection.execute("""CREATE TABLE contract_tester_sessions (
                        id TEXT PRIMARY KEY, target_url TEXT NOT NULL,
                        status TEXT NOT NULL CHECK (status IN ('ready','running','finished','aborted')),
                        report TEXT, expires_at REAL)""")
                    connection.execute("INSERT INTO contract_tester_sessions (id,target_url,status) VALUES (?,?,'ready')", ("old-ready", target))
                    connection.execute("INSERT INTO contract_tester_sessions (id,target_url,status,report) VALUES (?,?,'finished',?)",
                                       ("old-finished", old_report["target_url"], json.dumps(old_report)))
                    connection.commit()
                with httpx.Client(timeout=20, trust_env=False) as target_client:
                    prepared = target_client.post(target + "/test/setup", json={"session_id": "old-ready", "setup": {}})
                    self.assertEqual(prepared.status_code, 201, prepared.text)

                app = tester_api.create_app(database, approved_targets=[target], own_targets=[], cases=(("legacy-health", check_health),))
                with serve(app) as tester, httpx.Client(base_url=tester, timeout=20, trust_env=False) as client:
                    report = self.run_session(client, "old-ready")
                    self.assertEqual(report["profile"], TEXT_PROFILE)
                    self.assertEqual(report["results"][0]["outcome"], "pass")
                    self.assertEqual(client.get("/test/report", params={"session_id": "old-finished"}).json(), old_report)
                with closing(sqlite3.connect(database)) as connection:
                    row = connection.execute("SELECT profile FROM contract_tester_sessions WHERE id='old-ready'").fetchone()
                    self.assertEqual(row, (TEXT_PROFILE,))


if __name__ == "__main__":
    unittest.main()
