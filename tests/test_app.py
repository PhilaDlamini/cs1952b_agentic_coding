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
            self.ta_id = int(db.get_user_by_username(connection, "ta_morgan")["id"])
            self.instructor_id = int(db.get_user_by_username(connection, "prof_chen")["id"])
        finally:
            connection.close()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.tempdir.cleanup()

    def get_submission(self, submission_reference: int | str):
        connection = db.get_connection(self.db_path)
        try:
            return db.get_submission(connection, submission_reference)
        finally:
            connection.close()

    def create_submission_directly(
        self,
        assignment_id: int,
        student_id: int,
        *,
        text_response: str,
        notes: str,
        file_name: str | None = None,
        file_bytes: bytes | None = None,
        content_type: str | None = None,
    ) -> int:
        connection = db.get_connection(self.db_path)
        try:
            return db.create_submission(
                connection=connection,
                upload_dir=self.upload_dir,
                assignment_id=assignment_id,
                student_id=student_id,
                text_response=text_response,
                notes=notes,
                file_name=file_name,
                file_bytes=file_bytes,
                content_type=content_type,
            )
        finally:
            connection.close()

    def test_anonymous_assignment_hides_identity_from_ta_and_reveals_to_instructor_after_grading(self) -> None:
        student = TestClient("127.0.0.1", self.port)
        student.login_as(self.alice_id)

        status, headers, _ = student.request(
            "POST",
            "/assignments/1/submit",
            data={
                "text_response": "Linear algebra solution draft",
                "notes": "Alice private note for instructors only.",
            },
        )
        self.assertEqual(status, 303)
        submission_id = int(urlparse(headers["location"]).path.rsplit("/", 1)[-1])
        submission = self.get_submission(submission_id)
        anonymous_token = str(submission["anonymous_token"])

        ta = TestClient("127.0.0.1", self.port)
        ta.login_as(self.ta_id)

        status, _, assignment_page = ta.request("GET", "/assignments/1")
        self.assertEqual(status, 200)
        self.assertIn(anonymous_token.encode(), assignment_page)
        self.assertNotIn(b"Alice Johnson", assignment_page)
        self.assertIn(b"Hidden during anonymous grading", assignment_page)

        status, _, ta_page = ta.request("GET", f"/submissions/{anonymous_token}")
        self.assertEqual(status, 200)
        self.assertIn(anonymous_token.encode(), ta_page)
        self.assertNotIn(b"Alice Johnson", ta_page)
        self.assertNotIn(b"Alice private note", ta_page)

        instructor = TestClient("127.0.0.1", self.port)
        instructor.login_as(self.instructor_id)

        status, _, instructor_pre_grade = instructor.request("GET", f"/submissions/{anonymous_token}")
        self.assertEqual(status, 200)
        self.assertNotIn(b"Alice Johnson", instructor_pre_grade)

        status, _, _ = ta.request(
            "POST",
            f"/submissions/{anonymous_token}/grade",
            data={
                "score": "95",
                "overall_grade": "A",
                "feedback": "Strong work with a clear explanation.",
            },
        )
        self.assertEqual(status, 303)

        status, _, ta_post_grade = ta.request("GET", f"/submissions/{anonymous_token}")
        self.assertEqual(status, 200)
        self.assertNotIn(b"Alice Johnson", ta_post_grade)

        status, _, instructor_post_grade = instructor.request("GET", f"/submissions/{anonymous_token}")
        self.assertEqual(status, 200)
        self.assertIn(b"Alice Johnson", instructor_post_grade)
        self.assertIn(b"Strong work with a clear explanation.", instructor_post_grade)

    def test_anonymous_attachment_download_uses_generic_filename_for_ta(self) -> None:
        submission_id = self.create_submission_directly(
            1,
            self.alice_id,
            text_response="See attached work.",
            notes="Alice metadata note.",
            file_name="alice_johnson_solution.pdf",
            file_bytes=b"%PDF-1.4 fake pdf bytes",
            content_type="application/pdf",
        )
        submission = self.get_submission(submission_id)
        anonymous_token = str(submission["anonymous_token"])

        ta = TestClient("127.0.0.1", self.port)
        ta.login_as(self.ta_id)

        status, headers, page = ta.request("GET", f"/submissions/{anonymous_token}")
        self.assertEqual(status, 200)
        self.assertNotIn(b"alice_johnson_solution.pdf", page)
        self.assertNotIn(b"Alice metadata note", page)

        status, headers, _ = ta.request("GET", f"/files/{anonymous_token}")
        self.assertEqual(status, 200)
        disposition = headers["content-disposition"].lower()
        self.assertIn("anonymous-submission-anon-", disposition)
        self.assertNotIn("alice_johnson_solution", disposition)

        student = TestClient("127.0.0.1", self.port)
        student.login_as(self.alice_id)
        status, _, student_page = student.request("GET", f"/submissions/{submission_id}")
        self.assertEqual(status, 200)
        self.assertIn(b"alice_johnson_solution.pdf", student_page)
        self.assertIn(b"Alice metadata note", student_page)

    def test_standard_assignment_remains_named_for_ta(self) -> None:
        student = TestClient("127.0.0.1", self.port)
        student.login_as(self.alice_id)

        status, headers, _ = student.request(
            "POST",
            "/assignments/2/submit",
            data={
                "text_response": "Project proposal draft",
                "notes": "Normal visible note.",
            },
        )
        self.assertEqual(status, 303)
        submission_id = int(urlparse(headers["location"]).path.rsplit("/", 1)[-1])

        ta = TestClient("127.0.0.1", self.port)
        ta.login_as(self.ta_id)

        status, _, assignment_page = ta.request("GET", "/assignments/2")
        self.assertEqual(status, 200)
        self.assertIn(b"Alice Johnson", assignment_page)

        status, _, submission_page = ta.request("GET", f"/submissions/{submission_id}")
        self.assertEqual(status, 200)
        self.assertIn(b"Alice Johnson", submission_page)
        self.assertIn(b"Normal visible note.", submission_page)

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
