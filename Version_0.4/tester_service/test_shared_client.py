"""Multipart requests preserve repeated file parts and the single-file interface."""

from email import policy
from email.message import Message
from email.parser import BytesParser
from io import BytesIO
import unittest

from .client import TargetClient, multipart


FILE = ("same.png", b"first\x00\xff", "image/png")
SECOND_FILE = ("same.png", b"second\x00\xfe", "image/png")


def parts(data, content_type):
    document = BytesParser(policy=policy.default).parsebytes(
        b"MIME-Version: 1.0\r\nContent-Type: " + content_type.encode("ascii") + b"\r\n\r\n" + data
    )
    return [(part.get_param("name", header="Content-Disposition"), part.get_filename(),
             part.get_content_type(), part.get_payload(decode=True)) for part in document.iter_parts()]


class Response(BytesIO):
    def __init__(self):
        super().__init__(b"{}")
        self.code = 200
        self.headers = Message()
        self.headers["Content-Length"] = "2"


class Opener:
    def __init__(self):
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        return Response()


class SharedClientMultipartTests(unittest.TestCase):
    def client(self):
        client = TargetClient("http://example.invalid/system", "test-session", 5)
        client.opener = Opener()
        return client

    def test_repeated_file_fields_with_duplicate_names_preserve_both_bodies(self):
        data, content_type = multipart([("payload", "label")], files=[FILE, SECOND_FILE])
        self.assertEqual(data.count(b'Content-Disposition: form-data; name="file"; filename="same.png"'), 2)
        self.assertEqual(parts(data, content_type), [
            ("payload", None, "text/plain", b"label"),
            ("file", "same.png", "image/png", FILE[1]),
            ("file", "same.png", "image/png", SECOND_FILE[1]),
        ])

    def test_single_file_argument_retains_original_encoding(self):
        original, original_type = multipart([], FILE)
        repeated, repeated_type = multipart([], files=[FILE])
        expected = [("file", FILE[0], FILE[2], FILE[1])]
        self.assertEqual(parts(original, original_type), expected)
        self.assertEqual(parts(repeated, repeated_type), expected)
        client = self.client()
        client.request("POST", "/detect", file=FILE)
        request = client.opener.requests[0]
        self.assertEqual(parts(request.data, request.get_header("Content-type")), expected)

    def test_conflicting_file_arguments_are_rejected_before_sending(self):
        with self.assertRaises(ValueError):
            multipart([], FILE, files=[])
        client = self.client()
        with self.assertRaises(ValueError):
            client.request("POST", "/detect", file=FILE, files=[SECOND_FILE])
        self.assertEqual(client.opener.requests, [])

    def test_empty_files_collection_still_sends_multipart_body(self):
        client = self.client()
        client.request("POST", "/detect", files=[])
        request = client.opener.requests[0]
        content_type = request.get_header("Content-type")
        self.assertTrue(content_type.startswith("multipart/form-data; boundary="))
        self.assertEqual(parts(request.data, content_type), [])
        self.assertTrue(request.data.endswith(b"--\r\n"))
        self.assertEqual(request.get_header("X-test-session-id"), "test-session")

    def test_request_sends_all_repeated_file_parts(self):
        client = self.client()
        client.request("POST", "/watermark-jobs", fields=[("payload", "label")], files=[FILE, SECOND_FILE])
        request = client.opener.requests[0]
        self.assertEqual(request.full_url, "http://example.invalid/system/watermark-jobs")
        decoded = parts(request.data, request.get_header("Content-type"))
        self.assertEqual([part[0] for part in decoded], ["payload", "file", "file"])
        self.assertEqual([part[3] for part in decoded[1:]], [FILE[1], SECOND_FILE[1]])


if __name__ == "__main__":
    unittest.main()
