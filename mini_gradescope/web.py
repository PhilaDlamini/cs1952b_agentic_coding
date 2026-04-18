from __future__ import annotations

import cgi
import html
from datetime import datetime
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from mini_gradescope import db


ROOT_DIR = Path(__file__).resolve().parent.parent
STYLESHEET_PATH = ROOT_DIR / "static" / "styles.css"
NOTICE_MESSAGES = {
    "submitted": "Submission saved.",
    "graded": "Grade saved.",
    "signed_out": "Signed out.",
}
STAFF_ROLES = {"ta", "instructor"}


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def is_truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.lower() not in {"", "0", "false", "no", "off"}
    return bool(value)


def format_timestamp(value: str | None) -> str:
    if not value:
        return "Not available"

    candidate = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return value
    return parsed.astimezone().strftime("%Y-%m-%d %H:%M %Z")


def render_text_block(text: str | None, empty_message: str) -> str:
    if not text:
        return f"<p class='empty'>{esc(empty_message)}</p>"
    return f"<pre class='text-block'>{esc(text)}</pre>"


def role_badge(role: str) -> str:
    return f"<span class='badge badge-role'>{esc(role.title())}</span>"


def assignment_mode_badge(assignment: Any) -> str:
    if is_truthy(assignment["anonymous_grading"]):
        label = "Anonymous grading"
        badge_class = "badge-anonymous"
    else:
        label = "Named grading"
        badge_class = "badge-standard"
    return f"<span class='badge {badge_class}'>{esc(label)}</span>"


def submission_status(submission: dict[str, Any] | Any) -> str:
    if submission["grade_id"]:
        return f"Graded: {esc(submission['overall_grade'])} ({esc(submission['score'])})"
    return "Awaiting review"


def is_student(user: Any | None) -> bool:
    return bool(user) and user["role"] == "student"


def is_staff(user: Any | None) -> bool:
    return bool(user) and user["role"] in STAFF_ROLES


def is_instructor(user: Any | None) -> bool:
    return bool(user) and user["role"] == "instructor"


def is_anonymous_assignment(record: Any) -> bool:
    if record is None:
        return False
    if "assignment_anonymous_grading" in record.keys():
        return is_truthy(record["assignment_anonymous_grading"])
    return is_truthy(record["anonymous_grading"])


def anonymous_submission_label(submission: Any) -> str:
    token = submission["anonymous_token"] or f"ANON-{int(submission['id']):04d}"
    return str(token)


def can_grade_submissions(user: Any | None) -> bool:
    return is_staff(user)


def can_view_student_identity(user: Any, submission: Any) -> bool:
    if is_student(user):
        return int(user["id"]) == int(submission["student_id"])
    if not is_staff(user):
        return False
    if not is_anonymous_assignment(submission):
        return True
    if is_instructor(user):
        return bool(submission["grade_id"])
    return False


def submission_identity_hidden(user: Any, submission: Any) -> bool:
    return is_staff(user) and not can_view_student_identity(user, submission)


def can_view_sensitive_submission_details(user: Any, submission: Any) -> bool:
    if is_student(user):
        return int(user["id"]) == int(submission["student_id"])
    return can_view_student_identity(user, submission)


def visible_student_label(user: Any, submission: Any) -> str:
    if can_view_student_identity(user, submission):
        return str(submission["student_name"])
    return anonymous_submission_label(submission)


def visible_submission_timestamp(user: Any, submission: Any) -> str:
    if submission_identity_hidden(user, submission):
        return "Hidden during anonymous grading"
    return format_timestamp(submission["submitted_at"])


def submission_route_reference(user: Any, submission: Any) -> str:
    if submission_identity_hidden(user, submission):
        return anonymous_submission_label(submission)
    return str(submission["id"])


def anonymous_download_name(submission: Any) -> str:
    suffix = db.safe_file_suffix(submission["file_name"])
    token = anonymous_submission_label(submission).lower()
    return f"anonymous-submission-{token}{suffix}"


def visible_attachment_label(user: Any, submission: Any) -> str:
    if can_view_sensitive_submission_details(user, submission):
        return str(submission["file_name"])
    return anonymous_download_name(submission)


def sort_staff_submissions(user: Any, submissions: list[Any]) -> list[Any]:
    return sorted(
        submissions,
        key=lambda submission: (
            str(submission["assignment_title"]),
            visible_student_label(user, submission),
            submission_route_reference(user, submission),
        ),
    )


def page_layout(title: str, body: str, user: Any | None, notice: str | None = None) -> str:
    if user:
        nav = f"""
        <nav class="nav">
            <a href="/">Dashboard</a>
            <span class="nav-user">{esc(user["display_name"])} {role_badge(user["role"])}</span>
            <form method="post" action="/logout">
                <button class="button secondary" type="submit">Sign out</button>
            </form>
        </nav>
        """
    else:
        nav = '<nav class="nav"><a href="/">Mini-Gradescope</a></nav>'

    notice_html = f"<div class='notice'>{esc(notice)}</div>" if notice else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{esc(title)} | Mini-Gradescope</title>
    <link rel="stylesheet" href="/static/styles.css">
</head>
<body>
    <div class="shell">
        <header class="site-header">
            <div>
                <p class="eyebrow">Local demo app</p>
                <h1>{esc(title)}</h1>
            </div>
            {nav}
        </header>
        {notice_html}
        <main>
            {body}
        </main>
    </div>
</body>
</html>
"""


def render_login_page(connection: Any, notice: str | None = None) -> str:
    users = db.list_users(connection)
    options = "".join(
        f"<option value='{user['id']}'>{esc(user['display_name'])} ({esc(user['role'])})</option>"
        for user in users
    )
    body = f"""
    <section class="hero">
        <div class="panel">
            <p class="lead">
                A minimal submission and grading system with assignment-level anonymous grading,
                persistent SQLite storage, and role-based access for students, TAs, and instructors.
            </p>
            <form method="post" action="/switch-user" class="stack">
                <label for="user_id">Sign in as a seeded demo user</label>
                <select id="user_id" name="user_id">
                    {options}
                </select>
                <button class="button" type="submit">Enter the app</button>
            </form>
            <p class="muted">
                Anonymous assignments hide student identity from TAs and reveal it to instructors only
                after grading is complete.
            </p>
        </div>
    </section>
    """
    return page_layout("Mini-Gradescope", body, user=None, notice=notice)


def render_student_dashboard(
    user: Any, assignments: list[Any], submissions: list[Any], notice: str | None = None
) -> str:
    latest_by_assignment: dict[int, Any] = {}
    submission_counts: dict[int, int] = {}

    for submission in submissions:
        assignment_id = int(submission["assignment_id"])
        submission_counts[assignment_id] = submission_counts.get(assignment_id, 0) + 1
        latest_by_assignment.setdefault(assignment_id, submission)

    assignment_cards = []
    for assignment in assignments:
        latest = latest_by_assignment.get(int(assignment["id"]))
        latest_html = (
            f"""
            <p><strong>Latest submission:</strong> {format_timestamp(latest["submitted_at"])}</p>
            <p><strong>Status:</strong> {submission_status(latest)}</p>
            """
            if latest
            else "<p class='muted'>No submission yet.</p>"
        )
        anonymity_note = (
            "<p class='muted'>Your identity stays hidden from TAs until grading is complete.</p>"
            if is_anonymous_assignment(assignment)
            else "<p class='muted'>Graders can see your identity on this assignment.</p>"
        )
        assignment_cards.append(
            f"""
            <article class="card">
                <p class="eyebrow">Assignment</p>
                <div class="card-heading">
                    <h2>{esc(assignment["title"])}</h2>
                    {assignment_mode_badge(assignment)}
                </div>
                <p>{esc(assignment["description"])}</p>
                <p><strong>Due:</strong> {format_timestamp(assignment["due_at"])}</p>
                <p><strong>Max score:</strong> {esc(assignment["max_score"])}</p>
                <p><strong>Attempts:</strong> {submission_counts.get(int(assignment["id"]), 0)}</p>
                {latest_html}
                {anonymity_note}
                <a class="button" href="/assignments/{assignment['id']}">Open assignment</a>
            </article>
            """
        )

    rows = []
    for submission in submissions:
        rows.append(
            f"""
            <tr>
                <td>{esc(submission["assignment_title"])}</td>
                <td>{format_timestamp(submission["submitted_at"])}</td>
                <td>{esc(submission_status(submission))}</td>
                <td><a href="/submissions/{submission['id']}">View</a></td>
            </tr>
            """
        )

    submissions_table = (
        f"""
        <table>
            <thead>
                <tr><th>Assignment</th><th>Submitted</th><th>Status</th><th></th></tr>
            </thead>
            <tbody>{''.join(rows)}</tbody>
        </table>
        """
        if rows
        else "<p class='empty'>You have not submitted anything yet.</p>"
    )

    body = f"""
    <section class="stack">
        <div class="panel">
            <p class="lead">Submit work, track your attempts, and review grades for your own submissions.</p>
        </div>
        <div class="card-grid">
            {''.join(assignment_cards)}
        </div>
        <section class="panel">
            <h2>Your submissions</h2>
            {submissions_table}
        </section>
    </section>
    """
    return page_layout("Student Dashboard", body, user=user, notice=notice)


def render_staff_dashboard(
    user: Any, assignments: list[Any], submissions: list[Any], notice: str | None = None
) -> str:
    assignment_cards = "".join(
        f"""
        <article class="card">
            <p class="eyebrow">Assignment</p>
            <div class="card-heading">
                <h2>{esc(assignment["title"])}</h2>
                {assignment_mode_badge(assignment)}
            </div>
            <p>{esc(assignment["description"])}</p>
            <p><strong>Due:</strong> {format_timestamp(assignment["due_at"])}</p>
            <p><strong>Max score:</strong> {esc(assignment["max_score"])}</p>
            <a class="button" href="/assignments/{assignment['id']}">Review submissions</a>
        </article>
        """
        for assignment in assignments
    )

    rows = []
    for submission in sort_staff_submissions(user, submissions):
        rows.append(
            f"""
            <tr>
                <td>{esc(submission["assignment_title"])}</td>
                <td>{esc(visible_student_label(user, submission))}</td>
                <td>{esc(visible_submission_timestamp(user, submission))}</td>
                <td>{esc(submission_status(submission))}</td>
                <td><a href="/submissions/{submission_route_reference(user, submission)}">Open</a></td>
            </tr>
            """
        )

    submissions_table = (
        f"""
        <table>
            <thead>
                <tr><th>Assignment</th><th>Student / Ref</th><th>Submitted</th><th>Status</th><th></th></tr>
            </thead>
            <tbody>{''.join(rows)}</tbody>
        </table>
        """
        if rows
        else "<p class='empty'>No submissions have been turned in yet.</p>"
    )

    if user["role"] == "ta":
        lead = "Review submissions without access to student identity on anonymous assignments."
        title = "TA Dashboard"
    else:
        lead = "Grade anonymously first, then review identities after grading is complete."
        title = "Instructor Dashboard"

    body = f"""
    <section class="stack">
        <div class="panel">
            <p class="lead">{esc(lead)}</p>
        </div>
        <div class="card-grid">
            {assignment_cards}
        </div>
        <section class="panel">
            <h2>Submission queue</h2>
            {submissions_table}
        </section>
    </section>
    """
    return page_layout(title, body, user=user, notice=notice)


def render_assignment_page(
    user: Any,
    assignment: Any,
    submissions: list[Any],
    notice: str | None = None,
) -> str:
    header = f"""
    <div class="panel">
        <p class="eyebrow">Assignment</p>
        <div class="card-heading">
            <h2>{esc(assignment['title'])}</h2>
            {assignment_mode_badge(assignment)}
        </div>
        <p>{esc(assignment['description'])}</p>
        <p><strong>Due:</strong> {format_timestamp(assignment['due_at'])}</p>
        <p><strong>Max score:</strong> {esc(assignment['max_score'])}</p>
    </div>
    """

    if is_student(user):
        rows = []
        for submission in submissions:
            rows.append(
                f"""
                <tr>
                    <td>{format_timestamp(submission["submitted_at"])}</td>
                    <td>{esc(submission_status(submission))}</td>
                    <td><a href="/submissions/{submission['id']}">View</a></td>
                </tr>
                """
            )

        submissions_table = (
            f"""
            <table>
                <thead>
                    <tr><th>Submitted</th><th>Status</th><th></th></tr>
                </thead>
                <tbody>{''.join(rows)}</tbody>
            </table>
            """
            if rows
            else "<p class='empty'>No submissions for this assignment yet.</p>"
        )

        anonymity_note = (
            "<p class='muted'>TAs will grade this assignment anonymously. Notes are stored for instructors and released after grading.</p>"
            if is_anonymous_assignment(assignment)
            else "<p class='muted'>Graders can see your identity on this assignment.</p>"
        )
        notes_label = "Private note for instructors" if is_anonymous_assignment(assignment) else "Notes for graders"

        form = f"""
        <section class="panel">
            <h2>Submit your work</h2>
            {anonymity_note}
            <form method="post" action="/assignments/{assignment['id']}/submit" enctype="multipart/form-data" class="stack">
                <label for="text_response">Submission text</label>
                <textarea id="text_response" name="text_response" rows="10" placeholder="Paste your solution, summary, or notes here."></textarea>

                <label for="notes">{esc(notes_label)}</label>
                <textarea id="notes" name="notes" rows="4" placeholder="Optional context for your submission."></textarea>

                <label for="submission_file">Attachment</label>
                <input id="submission_file" name="submission_file" type="file">

                <button class="button" type="submit">Submit assignment</button>
            </form>
        </section>
        """
        history = f"""
        <section class="panel">
            <h2>Your submission history</h2>
            {submissions_table}
        </section>
        """
    else:
        rows = []
        for submission in sort_staff_submissions(user, submissions):
            rows.append(
                f"""
                <tr>
                    <td>{esc(visible_student_label(user, submission))}</td>
                    <td>{esc(visible_submission_timestamp(user, submission))}</td>
                    <td>{esc(submission_status(submission))}</td>
                    <td><a href="/submissions/{submission_route_reference(user, submission)}">Open</a></td>
                </tr>
                """
            )

        if is_anonymous_assignment(assignment):
            if user["role"] == "ta":
                anonymity_note = (
                    "Anonymous grading is active. Student identity, exact submission times, notes, and original filenames are hidden from TAs."
                )
            else:
                anonymity_note = (
                    "Anonymous grading is active. Instructor access to student identity unlocks only after a submission has been graded."
                )
        else:
            anonymity_note = "This assignment uses named grading, so staff can see full student details."

        history = f"""
        <section class="panel">
            <h2>Submissions to review</h2>
            <p class="muted">{esc(anonymity_note)}</p>
            {
                f'''
                <table>
                    <thead>
                        <tr><th>Student / Ref</th><th>Submitted</th><th>Status</th><th></th></tr>
                    </thead>
                    <tbody>{''.join(rows)}</tbody>
                </table>
                '''
                if rows
                else "<p class='empty'>No submissions yet.</p>"
            }
        </section>
        """
        form = ""

    body = f"""
    <section class="stack">
        {header}
        {form}
        {history}
    </section>
    """
    return page_layout(f"Assignment: {assignment['title']}", body, user=user, notice=notice)


def render_activity_section(user: Any, submission: Any, activity: list[Any]) -> str:
    if submission_identity_hidden(user, submission):
        items = "".join(
            f"<li><strong>{esc(event['action'].title())}</strong> recorded during anonymous grading.</li>"
            for event in activity
        )
        if not items:
            items = "<li class='empty'>No activity has been recorded yet.</li>"
        return f"<ul class='activity-list'>{items}</ul>"

    items = "".join(
        f"""
        <li>
            <strong>{esc(event['action'].title())}</strong> by {esc(event['actor_name'] or 'System')}
            <span class="muted">on {format_timestamp(event['created_at'])}</span>
        </li>
        """
        for event in activity
    )
    if not items:
        items = "<li class='empty'>No activity has been recorded yet.</li>"
    return f"<ul class='activity-list'>{items}</ul>"


def render_submission_page(
    user: Any,
    submission: Any,
    activity: list[Any],
    notice: str | None = None,
) -> str:
    hidden_identity = submission_identity_hidden(user, submission)
    student_label = visible_student_label(user, submission)
    student_field_label = "Student" if can_view_student_identity(user, submission) else "Anonymous ref"
    submitted_label = visible_submission_timestamp(user, submission)
    hidden_notice = (
        "<p class='muted'>Anonymous grading is active. Student identity, timestamps, notes, and original filenames are hidden in this view.</p>"
        if hidden_identity
        else ""
    )

    if submission["file_name"]:
        file_html = (
            f"<p><a href='/files/{submission_route_reference(user, submission)}'>Download {esc(visible_attachment_label(user, submission))}</a></p>"
        )
    else:
        file_html = "<p class='empty'>No attachment uploaded.</p>"

    if submission["grade_id"]:
        result_html = f"""
        <div class="result-box">
            <p><strong>Score:</strong> {esc(submission['score'])} / {esc(submission['assignment_max_score'])}</p>
            <p><strong>Overall grade:</strong> {esc(submission['overall_grade'])}</p>
            <p><strong>Reviewed by:</strong> {esc(submission['grader_name'])}</p>
            <p><strong>Reviewed at:</strong> {format_timestamp(submission['graded_at'])}</p>
            <h3>Feedback</h3>
            {render_text_block(submission['feedback'], "No feedback recorded.")}
        </div>
        """
    else:
        result_html = "<p class='empty'>This submission has not been graded yet.</p>"

    grading_form = ""
    if can_grade_submissions(user):
        grading_form = f"""
        <section class="panel">
            <h2>Grade submission</h2>
            <form method="post" action="/submissions/{submission_route_reference(user, submission)}/grade" class="stack">
                <label for="score">Score</label>
                <input id="score" name="score" type="number" min="0" max="{esc(submission['assignment_max_score'])}" step="0.1"
                    value="{esc(submission['score']) if submission['score'] is not None else ''}">

                <label for="overall_grade">Overall grade</label>
                <input id="overall_grade" name="overall_grade" type="text" value="{esc(submission['overall_grade']) if submission['overall_grade'] else ''}" placeholder="A, B+, Pass, etc.">

                <label for="feedback">Feedback</label>
                <textarea id="feedback" name="feedback" rows="8" placeholder="Share detailed grading notes.">{esc(submission['feedback']) if submission['feedback'] else ''}</textarea>

                <button class="button" type="submit">Save grade</button>
            </form>
        </section>
        """

    if hidden_identity and is_staff(user):
        notes_html = "<p class='empty'>Student notes are hidden during anonymous grading.</p>"
    else:
        notes_html = render_text_block(submission["notes"], "No notes were added.")

    body = f"""
    <section class="stack">
        <div class="panel">
            <p class="eyebrow">{esc(anonymous_submission_label(submission) if hidden_identity else f"Submission #{submission['id']}")}</p>
            <h2>{esc(submission['assignment_title'])}</h2>
            <p><strong>{esc(student_field_label)}:</strong> {esc(student_label)}</p>
            <p><strong>Submitted:</strong> {esc(submitted_label)}</p>
            <p><strong>Status:</strong> {esc(submission_status(submission))}</p>
            {hidden_notice}
        </div>

        <section class="panel">
            <h2>Student response</h2>
            {render_text_block(submission['text_response'], "No text response was submitted.")}
        </section>

        <section class="panel">
            <h2>Notes</h2>
            {notes_html}
        </section>

        <section class="panel">
            <h2>Attachment</h2>
            {file_html}
        </section>

        <section class="panel">
            <h2>Result</h2>
            {result_html}
        </section>

        {grading_form}

        <section class="panel">
            <h2>Activity</h2>
            {render_activity_section(user, submission, activity)}
        </section>
    </section>
    """
    return page_layout(
        f"Submission {anonymous_submission_label(submission) if hidden_identity else f'#{submission['id']}' }",
        body,
        user=user,
        notice=notice,
    )


def render_error_page(title: str, message: str, user: Any | None = None, status: int = 400) -> tuple[int, str]:
    body = f"""
    <section class="panel">
        <p class="lead">{esc(message)}</p>
        <p><a href="/">Return to the dashboard</a></p>
    </section>
    """
    return status, page_layout(title, body, user=user)


def build_handler(db_path: Path | str = db.DEFAULT_DB_PATH, upload_dir: Path | str = db.DEFAULT_UPLOAD_DIR):
    class MiniGradescopeHandler(BaseHTTPRequestHandler):
        server_version = "MiniGradescope/0.2"
        app_db_path = Path(db_path)
        app_upload_dir = Path(upload_dir)

        def do_GET(self) -> None:
            self.route_request("GET")

        def do_POST(self) -> None:
            self.route_request("POST")

        def log_message(self, format: str, *args: Any) -> None:
            return

        def route_request(self, method: str) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)

            if method == "GET" and path == "/static/styles.css":
                self.serve_stylesheet()
                return
            if method == "GET" and path == "/health":
                self.send_response_bytes(HTTPStatus.OK, b"ok", "text/plain; charset=utf-8")
                return
            if method == "GET" and path == "/favicon.ico":
                self.send_response_bytes(HTTPStatus.NO_CONTENT, b"", "text/plain; charset=utf-8")
                return

            connection = db.get_connection(self.app_db_path)
            try:
                user = self.current_user(connection)
                notice = NOTICE_MESSAGES.get(query.get("notice", [None])[0])

                if method == "GET" and path == "/":
                    if user is None:
                        self.send_html(HTTPStatus.OK, render_login_page(connection, notice=notice))
                    else:
                        assignments = db.list_assignments(connection)
                        if is_student(user):
                            submissions = db.list_submissions_for_student(connection, int(user["id"]))
                            html_body = render_student_dashboard(
                                user,
                                assignments,
                                submissions,
                                notice=notice,
                            )
                        else:
                            submissions = db.list_all_submissions(connection)
                            html_body = render_staff_dashboard(
                                user,
                                assignments,
                                submissions,
                                notice=notice,
                            )
                        self.send_html(HTTPStatus.OK, html_body)
                    return

                if method == "POST" and path == "/switch-user":
                    self.handle_switch_user(connection)
                    return

                if method == "POST" and path == "/logout":
                    self.redirect(
                        "/?" + urlencode({"notice": "signed_out"}),
                        cookies=["mini_gradescope_user=; Max-Age=0; Path=/; SameSite=Lax"],
                    )
                    return

                if user is None:
                    self.redirect("/")
                    return

                if method == "GET" and path.startswith("/assignments/"):
                    assignment_id = self.extract_trailing_int(path, "/assignments/")
                    if assignment_id is None:
                        self.send_html(*render_error_page("Not Found", "Assignment not found.", user, 404))
                        return

                    assignment = db.get_assignment(connection, assignment_id)
                    if assignment is None:
                        self.send_html(*render_error_page("Not Found", "Assignment not found.", user, 404))
                        return

                    if is_student(user):
                        submissions = db.list_submissions_for_student(connection, int(user["id"]), assignment_id)
                    else:
                        submissions = db.list_submissions_for_assignment(connection, assignment_id)
                    self.send_html(
                        HTTPStatus.OK,
                        render_assignment_page(user, assignment, submissions, notice=notice),
                    )
                    return

                if method == "POST" and path.startswith("/assignments/") and path.endswith("/submit"):
                    assignment_id = self.extract_middle_int(path, "/assignments/", "/submit")
                    if assignment_id is None:
                        self.send_html(*render_error_page("Not Found", "Assignment not found.", user, 404))
                        return
                    self.handle_submit(connection, user, assignment_id)
                    return

                if method == "GET" and path.startswith("/submissions/"):
                    submission_reference = self.extract_trailing_segment(path, "/submissions/")
                    if submission_reference is None:
                        self.send_html(*render_error_page("Not Found", "Submission not found.", user, 404))
                        return
                    submission = db.get_submission(connection, submission_reference)
                    if submission is None:
                        self.send_html(*render_error_page("Not Found", "Submission not found.", user, 404))
                        return
                    if not self.can_view_submission(user, submission):
                        self.send_html(*render_error_page("Forbidden", "You cannot view this submission.", user, 403))
                        return

                    activity = db.get_submission_activity(connection, int(submission["id"]))
                    self.send_html(
                        HTTPStatus.OK,
                        render_submission_page(user, submission, activity, notice=notice),
                    )
                    return

                if method == "POST" and path.startswith("/submissions/") and path.endswith("/grade"):
                    submission_reference = self.extract_middle_segment(path, "/submissions/", "/grade")
                    if submission_reference is None:
                        self.send_html(*render_error_page("Not Found", "Submission not found.", user, 404))
                        return
                    self.handle_grade(connection, user, submission_reference)
                    return

                if method == "GET" and path.startswith("/files/"):
                    submission_reference = self.extract_trailing_segment(path, "/files/")
                    if submission_reference is None:
                        self.send_html(*render_error_page("Not Found", "File not found.", user, 404))
                        return
                    self.handle_file_download(connection, user, submission_reference)
                    return

                self.send_html(*render_error_page("Not Found", "We could not find that page.", user, 404))
            finally:
                connection.close()

        def extract_trailing_int(self, path: str, prefix: str) -> int | None:
            if not path.startswith(prefix):
                return None
            candidate = path[len(prefix) :]
            if not candidate or "/" in candidate:
                return None
            try:
                return int(candidate)
            except ValueError:
                return None

        def extract_trailing_segment(self, path: str, prefix: str) -> str | None:
            if not path.startswith(prefix):
                return None
            candidate = path[len(prefix) :]
            if not candidate or "/" in candidate:
                return None
            return candidate

        def extract_middle_int(self, path: str, prefix: str, suffix: str) -> int | None:
            if not path.startswith(prefix) or not path.endswith(suffix):
                return None
            candidate = path[len(prefix) : -len(suffix)]
            if not candidate or "/" in candidate:
                return None
            try:
                return int(candidate)
            except ValueError:
                return None

        def extract_middle_segment(self, path: str, prefix: str, suffix: str) -> str | None:
            if not path.startswith(prefix) or not path.endswith(suffix):
                return None
            candidate = path[len(prefix) : -len(suffix)]
            if not candidate or "/" in candidate:
                return None
            return candidate

        def current_user(self, connection: Any) -> Any | None:
            cookie_header = self.headers.get("Cookie")
            if not cookie_header:
                return None
            cookies = SimpleCookie()
            cookies.load(cookie_header)
            morsel = cookies.get("mini_gradescope_user")
            if morsel is None:
                return None
            try:
                user_id = int(morsel.value)
            except ValueError:
                return None
            return db.get_user(connection, user_id)

        def can_view_submission(self, user: Any, submission: Any) -> bool:
            if is_student(user):
                return int(user["id"]) == int(submission["student_id"])
            return can_grade_submissions(user)

        def parse_form_data(self) -> dict[str, Any]:
            content_type = self.headers.get("Content-Type", "")
            if "multipart/form-data" in content_type:
                field_storage = cgi.FieldStorage(
                    fp=self.rfile,
                    headers=self.headers,
                    environ={
                        "REQUEST_METHOD": "POST",
                        "CONTENT_TYPE": content_type,
                        "CONTENT_LENGTH": self.headers.get("Content-Length", "0"),
                    },
                    keep_blank_values=True,
                )

                form_data: dict[str, Any] = {}
                for key in field_storage.keys():
                    field = field_storage[key]
                    if isinstance(field, list):
                        field = field[0]
                    if field.filename:
                        form_data[key] = {
                            "filename": field.filename,
                            "content_type": field.type or "application/octet-stream",
                            "content": field.file.read(),
                        }
                    else:
                        form_data[key] = field.value
                return form_data

            content_length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(content_length).decode("utf-8")
            parsed = parse_qs(raw_body, keep_blank_values=True)
            return {key: values[0] for key, values in parsed.items()}

        def handle_switch_user(self, connection: Any) -> None:
            form_data = self.parse_form_data()
            user_id = form_data.get("user_id", "")
            try:
                numeric_user_id = int(user_id)
            except ValueError:
                self.send_html(*render_error_page("Sign in failed", "Please choose a valid user."))
                return

            user = db.get_user(connection, numeric_user_id)
            if user is None:
                self.send_html(*render_error_page("Sign in failed", "Please choose a valid user."))
                return

            cookie = f"mini_gradescope_user={user['id']}; Path=/; SameSite=Lax"
            self.redirect("/", cookies=[cookie])

        def handle_submit(self, connection: Any, user: Any, assignment_id: int) -> None:
            if not is_student(user):
                self.send_html(*render_error_page("Forbidden", "Only students can submit work.", user, 403))
                return

            assignment = db.get_assignment(connection, assignment_id)
            if assignment is None:
                self.send_html(*render_error_page("Not Found", "Assignment not found.", user, 404))
                return

            form_data = self.parse_form_data()
            text_response = str(form_data.get("text_response", "")).strip()
            notes = str(form_data.get("notes", "")).strip()
            file_data = form_data.get("submission_file")

            file_name = None
            file_bytes = None
            content_type = None
            if isinstance(file_data, dict) and file_data.get("filename"):
                file_name = str(file_data["filename"])
                file_bytes = file_data.get("content", b"")
                content_type = str(file_data.get("content_type", "application/octet-stream"))

            if not text_response and not file_name:
                self.send_html(
                    *render_error_page(
                        "Missing submission",
                        "Add submission text or upload a file before submitting.",
                        user,
                        400,
                    )
                )
                return

            submission_id = db.create_submission(
                connection=connection,
                upload_dir=self.app_upload_dir,
                assignment_id=assignment_id,
                student_id=int(user["id"]),
                text_response=text_response,
                notes=notes,
                file_name=file_name,
                file_bytes=file_bytes,
                content_type=content_type,
            )
            submission = db.get_submission(connection, submission_id)
            self.redirect(
                f"/submissions/{submission_route_reference(user, submission)}?{urlencode({'notice': 'submitted'})}"
            )

        def handle_grade(self, connection: Any, user: Any, submission_reference: str) -> None:
            if not can_grade_submissions(user):
                self.send_html(*render_error_page("Forbidden", "Only staff graders can score submissions.", user, 403))
                return

            submission = db.get_submission(connection, submission_reference)
            if submission is None:
                self.send_html(*render_error_page("Not Found", "Submission not found.", user, 404))
                return

            form_data = self.parse_form_data()
            score_raw = str(form_data.get("score", "")).strip()
            overall_grade = str(form_data.get("overall_grade", "")).strip()
            feedback = str(form_data.get("feedback", "")).strip()

            try:
                score = float(score_raw)
            except ValueError:
                self.send_html(*render_error_page("Invalid score", "Score must be a number.", user, 400))
                return

            if score < 0 or score > float(submission["assignment_max_score"]):
                self.send_html(
                    *render_error_page(
                        "Invalid score",
                        f"Score must be between 0 and {submission['assignment_max_score']}.",
                        user,
                        400,
                    )
                )
                return

            if not overall_grade:
                self.send_html(
                    *render_error_page(
                        "Missing grade",
                        "Please provide an overall grade label such as A or Pass.",
                        user,
                        400,
                    )
                )
                return

            if not feedback:
                self.send_html(
                    *render_error_page(
                        "Missing feedback",
                        "Please include written feedback for the student.",
                        user,
                        400,
                    )
                )
                return

            db.upsert_grade(
                connection,
                submission_id=int(submission["id"]),
                grader_id=int(user["id"]),
                score=score,
                overall_grade=overall_grade,
                feedback=feedback,
            )
            updated_submission = db.get_submission(connection, submission_reference)
            self.redirect(
                f"/submissions/{submission_route_reference(user, updated_submission)}?{urlencode({'notice': 'graded'})}"
            )

        def handle_file_download(self, connection: Any, user: Any, submission_reference: str) -> None:
            submission = db.get_submission(connection, submission_reference)
            if submission is None:
                self.send_html(*render_error_page("Not Found", "File not found.", user, 404))
                return
            if not self.can_view_submission(user, submission):
                self.send_html(*render_error_page("Forbidden", "You cannot download this file.", user, 403))
                return
            if not submission["storage_path"]:
                self.send_html(*render_error_page("Not Found", "This submission has no attachment.", user, 404))
                return

            file_path = Path(submission["storage_path"])
            if not file_path.exists():
                self.send_html(*render_error_page("Not Found", "The stored file could not be found.", user, 404))
                return

            data = file_path.read_bytes()
            download_name = visible_attachment_label(user, submission)
            headers = [
                ("Content-Disposition", f'attachment; filename="{download_name}"'),
                ("X-Content-Type-Options", "nosniff"),
            ]
            self.send_response_bytes(
                HTTPStatus.OK,
                data,
                submission["content_type"] or "application/octet-stream",
                extra_headers=headers,
            )

        def serve_stylesheet(self) -> None:
            if not STYLESHEET_PATH.exists():
                self.send_response_bytes(HTTPStatus.NOT_FOUND, b"", "text/plain; charset=utf-8")
                return
            self.send_response_bytes(
                HTTPStatus.OK,
                STYLESHEET_PATH.read_bytes(),
                "text/css; charset=utf-8",
            )

        def send_html(self, status: int | HTTPStatus, content: str) -> None:
            self.send_response_bytes(
                HTTPStatus(status),
                content.encode("utf-8"),
                "text/html; charset=utf-8",
            )

        def redirect(self, location: str, cookies: list[str] | None = None) -> None:
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Location", location)
            for cookie in cookies or []:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()

        def send_response_bytes(
            self,
            status: HTTPStatus,
            content: bytes,
            content_type: str,
            extra_headers: list[tuple[str, str]] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            for header, value in extra_headers or []:
                self.send_header(header, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(content)

    return MiniGradescopeHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    db_path: Path | str = db.DEFAULT_DB_PATH,
    upload_dir: Path | str = db.DEFAULT_UPLOAD_DIR,
) -> ThreadingHTTPServer:
    handler = build_handler(db_path=db_path, upload_dir=upload_dir)
    return ThreadingHTTPServer((host, port), handler)
