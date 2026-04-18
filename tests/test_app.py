from __future__ import annotations

import http.client
import threading
import time
import unittest
from http.cookies import SimpleCookie
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode, urlparse

from mini_gradescope import db
from mini_gradescope.web import create_server


class TestClient:
    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self.cookies: dict[str, str] = {}

    def request(
        self,
        method: str,
        path: str,
        data: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        request_headers = dict(headers or {})
        body = None

        if data is not None:
            body = urlencode(data)
            request_headers["Content-Type"] = "application/x-www-form-urlencoded"

        if self.cookies:
            request_headers["Cookie"] = "; ".join(
                f"{name}={value}" for name, value in self.cookies.items()
            )

        connection = http.client.HTTPConnection(self.host, self.port, timeout=5)
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        payload = response.read()

        for header_name, header_value in response.getheaders():
            if header_name.lower() == "set-cookie":
                parsed_cookie = SimpleCookie()
                parsed_cookie.load(header_value)
                for key, morsel in parsed_cookie.items():
                    self.cookies[key] = morsel.value

        response_headers = {key.lower(): value for key, value in response.getheaders()}
        connection.close()
        return response.status, response_headers, payload

    def login_as(self, user_id: int) -> None:
        status, _, _ = self.request("POST", "/switch-user", data={"user_id": str(user_id)})
        if status != 303:
            raise AssertionError(f"expected login redirect, received {status}")


class MiniGradescopeServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = TemporaryDirectory()
        self.db_path = Path(self.tempdir.name) / "mini_gradescope.db"
        self.upload_dir = Path(self.tempdir.name) / "uploads"
        db.initialize_database(self.db_path)

        self.server = create_server("127.0.0.1", 0, self.db_path, self.upload_dir)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        time.sleep(0.05)
        self.port = self.server.server_address[1]

        connection = db.get_connection(self.db_path)
        try:
            self.alice_id = int(db.get_user_by_username(connection, "alice")["id"])
            self.bob_id = int(db.get_user_by_username(connection, "bob")["id"])
            self.grader_id = int(db.get_user_by_username(connection, "ta_morgan")["id"])
        finally:
            connection.close()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tempdir.cleanup()

    def test_student_submission_and_grading_workflow(self) -> None:
        student = TestClient("127.0.0.1", self.port)
        student.login_as(self.alice_id)

        status, headers, _ = student.request(
            "POST",
            "/assignments/1/submit",
            data={
                "text_response": "Linear algebra solution draft",
                "notes": "Please focus on question three.",
            },
        )
        self.assertEqual(status, 303)
        self.assertIn("/submissions/", headers["location"])

        parsed_location = urlparse(headers["location"])
        submission_id = int(parsed_location.path.rsplit("/", 1)[-1])

        status, _, page = student.request("GET", f"/submissions/{submission_id}")
        self.assertEqual(status, 200)
        self.assertIn(b"Linear algebra solution draft", page)
        self.assertIn(b"Awaiting review", page)

        grader = TestClient("127.0.0.1", self.port)
        grader.login_as(self.grader_id)
        status, _, _ = grader.request(
            "POST",
            f"/submissions/{submission_id}/grade",
            data={
                "score": "95",
                "overall_grade": "A",
                "feedback": "Strong work with a clear explanation.",
            },
        )
        self.assertEqual(status, 303)

        status, _, graded_page = student.request("GET", f"/submissions/{submission_id}")
        self.assertEqual(status, 200)
        self.assertIn(b"Strong work with a clear explanation.", graded_page)
        self.assertIn(b"95.0 / 100.0", graded_page)

    def test_student_cannot_view_another_students_submission(self) -> None:
        alice = TestClient("127.0.0.1", self.port)
        alice.login_as(self.alice_id)

        status, headers, _ = alice.request(
            "POST",
            "/assignments/1/submit",
            data={"text_response": "Private draft", "notes": ""},
        )
        self.assertEqual(status, 303)
        submission_id = int(urlparse(headers["location"]).path.rsplit("/", 1)[-1])

        bob = TestClient("127.0.0.1", self.port)
        bob.login_as(self.bob_id)
        status, _, forbidden_page = bob.request("GET", f"/submissions/{submission_id}")

        self.assertEqual(status, 403)
        self.assertIn(b"You cannot view this submission.", forbidden_page)


if __name__ == "__main__":
    unittest.main()

