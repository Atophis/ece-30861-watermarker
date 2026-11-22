"""Shared cases retain strict errors, meaningful fixtures, and result checks."""

from io import BytesIO
import json
import unittest
from unittest.mock import patch

from PIL import Image

from .cases import CASES
from .client import TargetClient, TargetResponse
from .companion_cases import COMPANION_CASES, SURVEY_VECTORS, survey_fields
from .runner import initial_report, run_suite


SHARED_IDS = (
    "empty-upload", "corrupt-image", "multiple-files",
    "mismatched-image-format", "repeatable-download",
)
PROFILES = (("text-v1", CASES), ("companion-survey-v1", COMPANION_CASES))


def response(status, value):
    return TargetResponse(status, {"Content-Type": "application/json"}, json.dumps(value).encode())


def png_bytes(color):
    output = BytesIO()
    Image.new("RGB", (128, 96), color).save(output, "PNG")
    return output.getvalue()


class RejectedUploadClient:
    """Record the exact negative request; do not infer validity for the case."""

    session_id = "test-session"

    def __init__(self, status=400, error=None):
        self.status = status
        self.error = {"code": "bad_request", "message": "Invalid upload."} if error is None else error
        self.calls = []

    def remaining(self):
        return 30

    def request(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if method == "GET" and path.startswith("/test/report?"):
            return response(200, {"session_id": "test-session", "coverage": {"code": {
                "covered": None, "total": None, "basis": "No instrumentation in the fake target."
            }}})
        return response(self.status, self.error)


class RepeatableDownloadClient:
    """Supply valid PNG bytes and independent detections for profile callbacks."""

    target = "https://target.example/system"
    job_id = "11111111-1111-4111-8111-111111111111"
    path = "/watermark-jobs/" + job_id
    link_path = TargetClient.link_path

    def __init__(self, payload, *, changed_result=False):
        self.payload = payload
        self.reported_payload = payload
        self.changed_result = changed_result
        self.marked = png_bytes((10, 20, 30))
        self.different_marked = png_bytes((90, 100, 110))
        self.calls = []
        self.download_count = 0

    def job(self):
        return {"id": self.job_id, "status": "completed", "mediaKind": "image",
                "createdAt": "2026-11-21T12:00:00+00:00", "resultUrl": "/system" + self.path + "/result"}

    def request(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if (method, path) == ("POST", "/watermark-jobs"):
            value = self.job()
            return TargetResponse(202, {"Location": "/system" + self.path}, json.dumps(value).encode())
        if (method, path) == ("GET", self.path):
            return response(200, self.job())
        if (method, path) == ("GET", self.path + "/result"):
            self.download_count += 1
            body = self.different_marked if self.changed_result and self.download_count == 2 else self.marked
            return TargetResponse(200, {"Content-Type": "image/png"}, body)
        if (method, path) == ("POST", "/detect"):
            file = kwargs["file"]
            detected = file[1] in (self.marked, self.different_marked)
            return response(200, {"detected": detected, "confidence": 1.0 if detected else 0.0,
                                  "mediaKind": "image", "payload": self.reported_payload if detected else None})
        raise AssertionError(f"Unexpected fake target request: {method} {path}")

    def pause(self, _seconds):
        raise AssertionError("The fake job is already completed; no polling pause is expected.")


class SharedCaseTests(unittest.TestCase):
    def test_both_suites_append_the_same_five_unique_ids(self):
        expected_first_ten = (
            "health", "roundtrip-png", "roundtrip-jpeg", "roundtrip-wav", "roundtrip-mp3",
            "roundtrip-mp4", "independent-jobs", "malformed-upload", "unsupported-media", "unknown-job",
        )
        for profile, cases in PROFILES:
            with self.subTest(profile=profile):
                ids = tuple(name for name, _ in cases)
                self.assertEqual(ids, expected_first_ten + SHARED_IDS)
                self.assertEqual(len(ids), 15)
                self.assertEqual(len(set(ids)), 15)

    def assert_invalid_fixture(self, case_id, kwargs):
        if case_id == "multiple-files":
            self.assertNotIn("file", kwargs)
            files = kwargs["files"]
            self.assertEqual(len(files), 2)
            decoded = []
            for _filename, contents, _mime in files:
                with Image.open(BytesIO(contents)) as image:
                    decoded.append(image.format)
                    image.load()
            self.assertEqual(decoded, ["PNG", "JPEG"])
            return

        self.assertNotIn("files", kwargs)
        filename, contents, mime = kwargs["file"]
        self.assertTrue(filename.endswith(".png"))
        self.assertEqual(mime, "image/png")
        if case_id == "empty-upload":
            self.assertEqual(contents, b"")
        elif case_id == "corrupt-image":
            self.assertTrue(contents.startswith(b"\x89PNG\r\n\x1a\n"))
            with self.assertRaises(OSError):
                with Image.open(BytesIO(contents)) as image:
                    image.load()
        elif case_id == "mismatched-image-format":
            with Image.open(BytesIO(contents)) as image:
                self.assertEqual(image.format, "JPEG")
                image.load()
        else:
            self.fail("Unexpected negative case ID: " + case_id)

    def test_negative_cases_use_valid_profile_fields_and_both_routes(self):
        for profile, cases in PROFILES:
            for case_id, case in cases[-5:-1]:
                with self.subTest(profile=profile, case=case_id):
                    client = RejectedUploadClient()
                    self.assertIsInstance(case(client), str)
                    self.assertEqual([(method, path) for method, path, _ in client.calls],
                                     [("POST", "/watermark-jobs"), ("POST", "/detect")])
                    for _method, route, kwargs in client.calls:
                        self.assert_invalid_fixture(case_id, kwargs)
                        fields = tuple(kwargs["fields"])
                        if route == "/detect":
                            self.assertEqual(fields, ())
                        elif profile == "text-v1":
                            self.assertEqual(fields, (("payload", "shared-regression"),))
                        else:
                            self.assertEqual(fields, tuple(survey_fields(SURVEY_VECTORS[0])))

    def test_unexpected_negative_status_is_a_failed_runner_result(self):
        for profile, cases in PROFILES:
            for case_id, case in cases[-5:-1]:
                with self.subTest(profile=profile, case=case_id):
                    client = RejectedUploadClient(status=200)
                    selected = ((case_id, case),)
                    report = initial_report("test-session", "https://target.example/system", selected, False)
                    with patch("tester_service.runner.TargetClient", return_value=client):
                        aborted = run_suite(report, selected, lambda _report: None, 30)
                    self.assertFalse(aborted)
                    self.assertEqual(report["results"][0]["outcome"], "fail")
                    self.assertIn("HTTP 200; expected 400", report["results"][0]["message"])
                    self.assertNotIn("source", report["results"][0])

    def test_http_400_without_project_error_fields_is_not_a_pass(self):
        for profile, cases in PROFILES:
            with self.subTest(profile=profile):
                empty_upload = dict(cases)["empty-upload"]
                with self.assertRaisesRegex(AssertionError, "nonempty code"):
                    empty_upload(RejectedUploadClient(error={"message": "Missing the project error code."}))

    def test_repeatable_download_passes_identical_bytes_and_checks_profile_payload(self):
        for profile, cases in PROFILES:
            with self.subTest(profile=profile):
                payload = "shared-regression" if profile == "text-v1" else SURVEY_VECTORS[0][2]
                client = RepeatableDownloadClient(payload)
                self.assertIsInstance(dict(cases)["repeatable-download"](client), str)
                self.assertEqual(client.download_count, 2)
                submissions = [kwargs for method, path, kwargs in client.calls if (method, path) == ("POST", "/watermark-jobs")]
                self.assertEqual(len(submissions), 1)
                expected_fields = (("payload", "shared-regression"),) if profile == "text-v1" else tuple(survey_fields(SURVEY_VECTORS[0]))
                self.assertEqual(tuple(submissions[0]["fields"]), expected_fields)
                detections = [kwargs for method, path, kwargs in client.calls if (method, path) == ("POST", "/detect")]
                self.assertEqual(len(detections), 1)
                self.assertEqual(detections[0]["file"][1], client.marked)

    def test_repeatable_download_rejects_changed_but_decodable_png_bytes(self):
        for profile, cases in PROFILES:
            with self.subTest(profile=profile):
                payload = "shared-regression" if profile == "text-v1" else SURVEY_VECTORS[0][2]
                client = RepeatableDownloadClient(payload, changed_result=True)
                with self.assertRaisesRegex(AssertionError, "different bytes"):
                    dict(cases)["repeatable-download"](client)
                self.assertEqual(client.download_count, 2)

    def test_repeatable_download_rejects_incorrect_recovered_payload(self):
        for profile, cases in PROFILES:
            with self.subTest(profile=profile):
                payload = "shared-regression" if profile == "text-v1" else SURVEY_VECTORS[0][2]
                client = RepeatableDownloadClient(payload)
                client.reported_payload = "wrong watermark payload"
                with self.assertRaisesRegex(AssertionError, "payload"):
                    dict(cases)["repeatable-download"](client)


if __name__ == "__main__":
    unittest.main()
