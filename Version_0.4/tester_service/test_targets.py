"""Target selection keeps both public systems available and peer ownership separate."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from .api import ELASTIC_BEANSTALK_SYSTEM, LIGHTSAIL_SYSTEM, create_app
from .client import TargetClient, TargetResponse


class TargetConfigurationTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "tester.sqlite3"
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("POD_SYSTEM_URLS", None)
        os.environ.pop("OWN_SYSTEM_URLS", None)
        self.calls = []

        def request(client, method, path, **kwargs):
            self.calls.append((client.target, method, path))
            if path == "/test/setup":
                self.assertEqual(method, "POST")
                self.assertEqual(kwargs["json_body"], {"session_id": client.session_id, "setup": {}})
                body = {"session_id": client.session_id}
                status = 201
            else:
                self.assertEqual((method, path), ("GET", "/test/report?session_id=" + client.session_id))
                body = {"session_id": client.session_id, "coverage": {"code": {
                    "covered": None, "total": None, "basis": "Not instrumented in configuration test."
                }}}
                status = 200
            return TargetResponse(status, {}, json.dumps(body).encode())

        transport = patch.object(TargetClient, "request", request)
        transport.start()
        self.addCleanup(transport.stop)

    def client(self, **kwargs):
        def selected_target(client):
            return "Selected " + client.target

        return TestClient(create_app(self.database, cases=(("selected-target", selected_target),), **kwargs))

    def run_target(self, client, target):
        setup = client.post("/test/setup", json={"target_url": target})
        self.assertEqual(setup.status_code, 201, setup.text)
        session = setup.json()
        run = client.post("/test/run", json=session)
        self.assertEqual(run.status_code, 200, run.text)
        report = run.json()
        self.assertEqual(report["target_url"], target.rstrip("/"))
        self.assertEqual(report["results"], [{"test_id": "selected-target", "outcome": "pass",
                                             "message": "Selected " + target.rstrip("/")}])
        self.assertEqual(client.get("/test/report", params=session).json(), report)
        return session, report

    def test_default_public_targets_have_independent_reports_and_ownership(self):
        client = self.client()
        first_session, own_report = self.run_target(client, ELASTIC_BEANSTALK_SYSTEM + "/")
        second_session, peer_report = self.run_target(client, LIGHTSAIL_SYSTEM + "/")
        self.assertNotEqual(first_session, second_session)
        self.assertIn("model", own_report["coverage"])
        self.assertNotIn("model", peer_report["coverage"])
        self.assertEqual(client.get("/test/report", params=first_session).json(), own_report)
        self.assertEqual(client.get("/test/report", params=second_session).json(), peer_report)
        self.assertEqual({target for target, _, _ in self.calls},
                         {ELASTIC_BEANSTALK_SYSTEM, LIGHTSAIL_SYSTEM})

    def test_unapproved_target_is_rejected_before_contact(self):
        client = self.client()
        response = client.post("/test/setup", json={"target_url": "https://unapproved.example/system"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["source"], "tester")
        self.assertEqual(self.calls, [])

    def test_environment_overrides_replace_defaults_and_normalize_both_targets(self):
        os.environ["POD_SYSTEM_URLS"] = " " + ELASTIC_BEANSTALK_SYSTEM + "/, " + LIGHTSAIL_SYSTEM + "/ "
        os.environ["OWN_SYSTEM_URLS"] = ELASTIC_BEANSTALK_SYSTEM + "/"
        client = self.client()
        _, own_report = self.run_target(client, ELASTIC_BEANSTALK_SYSTEM)
        _, peer_report = self.run_target(client, LIGHTSAIL_SYSTEM)
        self.assertIn("model", own_report["coverage"])
        self.assertNotIn("model", peer_report["coverage"])
        before = len(self.calls)
        self.assertEqual(client.post("/test/setup", json={"target_url": "http://localhost:8000/system"}).status_code, 403)
        self.assertEqual(len(self.calls), before)

    def test_explicit_targets_override_environment_and_empty_ownership_is_preserved(self):
        os.environ["POD_SYSTEM_URLS"] = LIGHTSAIL_SYSTEM
        os.environ["OWN_SYSTEM_URLS"] = ELASTIC_BEANSTALK_SYSTEM
        client = self.client(approved_targets=[ELASTIC_BEANSTALK_SYSTEM + "/"], own_targets=[])
        _, report = self.run_target(client, ELASTIC_BEANSTALK_SYSTEM + "/")
        self.assertNotIn("model", report["coverage"])
        before = len(self.calls)
        self.assertEqual(client.post("/test/setup", json={"target_url": LIGHTSAIL_SYSTEM}).status_code, 403)
        self.assertEqual(len(self.calls), before)

    def test_environment_can_restrict_known_companion_before_contact(self):
        os.environ["POD_SYSTEM_URLS"] = ELASTIC_BEANSTALK_SYSTEM
        client = self.client()
        response = client.post("/test/setup", json={"target_url": LIGHTSAIL_SYSTEM + "/"})
        self.assertEqual(response.status_code, 403)
        error = response.json()
        self.assertEqual(set(error), {"message", "source"})
        self.assertEqual(error["source"], "tester")
        self.assertIn("'" + LIGHTSAIL_SYSTEM + "'", error["message"])
        self.assertNotIn(LIGHTSAIL_SYSTEM + "/", error["message"])
        self.assertIn("POD_SYSTEM_URLS", error["message"])
        self.assertIn("explicit target policy", error["message"])
        self.assertIn("operator", error["message"].lower())
        self.assertNotIn(ELASTIC_BEANSTALK_SYSTEM, error["message"])
        self.assertEqual(self.calls, [])

    def test_explicit_empty_allowlist_denies_all_despite_environment(self):
        os.environ["POD_SYSTEM_URLS"] = ELASTIC_BEANSTALK_SYSTEM + "," + LIGHTSAIL_SYSTEM
        client = self.client(approved_targets=[])
        for target in (ELASTIC_BEANSTALK_SYSTEM, LIGHTSAIL_SYSTEM):
            with self.subTest(target=target):
                response = client.post("/test/setup", json={"target_url": target})
                self.assertEqual(response.status_code, 403)
                self.assertEqual(set(response.json()), {"message", "source"})
                self.assertEqual(response.json()["source"], "tester")
                self.assertIn("'" + target + "'", response.json()["message"])
        self.assertEqual(self.calls, [])

    def test_approved_companion_is_normalized_through_session_and_report(self):
        os.environ["POD_SYSTEM_URLS"] = " " + LIGHTSAIL_SYSTEM + "/ "
        os.environ["OWN_SYSTEM_URLS"] = ELASTIC_BEANSTALK_SYSTEM
        client = self.client()
        _session, report = self.run_target(client, LIGHTSAIL_SYSTEM + "///")
        self.assertEqual(report["target_url"], LIGHTSAIL_SYSTEM)
        self.assertNotIn("model", report["coverage"])
        self.assertEqual({target for target, _, _ in self.calls}, {LIGHTSAIL_SYSTEM})


if __name__ == "__main__":
    unittest.main()
