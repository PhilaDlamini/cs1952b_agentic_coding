from __future__ import annotations

import json
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = ROOT_DIR / "data" / "mini_gradescope.db"
DEFAULT_UPLOAD_DIR = ROOT_DIR / "storage" / "uploads"


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('student', 'grader'))
);

CREATE TABLE IF NOT EXISTS staff_roles (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    staff_role TEXT NOT NULL CHECK(staff_role IN ('ta', 'instructor'))
);

CREATE TABLE IF NOT EXISTS assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    due_at TEXT NOT NULL,
    max_score REAL NOT NULL,
    anonymous_grading INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    anonymous_token TEXT,
    submitted_at TEXT NOT NULL,
    text_response TEXT,
    notes TEXT,
    file_name TEXT,
    storage_path TEXT,
    content_type TEXT
);

CREATE TABLE IF NOT EXISTS grades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id INTEGER NOT NULL UNIQUE REFERENCES submissions(id) ON DELETE CASCADE,
    grader_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    score REAL NOT NULL,
    overall_grade TEXT NOT NULL,
    feedback TEXT NOT NULL,
    graded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    details TEXT,
    created_at TEXT NOT NULL
);
"""


USER_SELECT = """
SELECT
    users.id,
    users.username,
    users.display_name,
    users.role AS base_role,
    COALESCE(
        staff_roles.staff_role,
        CASE users.role
            WHEN 'grader' THEN 'ta'
            ELSE users.role
        END
    ) AS role
FROM users
LEFT JOIN staff_roles ON staff_roles.user_id = users.id
"""


SUBMISSION_SELECT = """
SELECT
    s.id,
    s.assignment_id,
    s.anonymous_token,
    a.title AS assignment_title,
    a.description AS assignment_description,
    a.max_score AS assignment_max_score,
    a.due_at AS assignment_due_at,
    a.anonymous_grading AS assignment_anonymous_grading,
    s.student_id,
    student.display_name AS student_name,
    student.username AS student_username,
    s.submitted_at,
    s.text_response,
    s.notes,
    s.file_name,
    s.storage_path,
    s.content_type,
    g.id AS grade_id,
    g.score,
    g.overall_grade,
    g.feedback,
    g.graded_at,
    g.grader_id,
    grader.display_name AS grader_name,
    COALESCE(
        grader_staff.staff_role,
        CASE grader.role
            WHEN 'grader' THEN 'ta'
            ELSE grader.role
        END
    ) AS grader_role
FROM submissions s
JOIN assignments a ON a.id = s.assignment_id
JOIN users student ON student.id = s.student_id
LEFT JOIN grades g ON g.submission_id = s.id
LEFT JOIN users grader ON grader.id = g.grader_id
LEFT JOIN staff_roles grader_staff ON grader_staff.user_id = g.grader_id
"""


SEED_USERS = [
    ("alice", "Alice Johnson", "student"),
    ("bob", "Bob Singh", "student"),
    ("ta_morgan", "Morgan Reed", "grader"),
    ("prof_chen", "Professor Chen", "grader"),
]

SEED_STAFF_ROLES = {
    "ta_morgan": "ta",
    "prof_chen": "instructor",
}

SEED_ASSIGNMENTS = [
    (
        "Problem Set 1",
        "Submit a short response describing your solution approach and, optionally, attach a file.",
        "2026-04-25T23:59:00-04:00",
        100,
        1,
    ),
    (
        "Project Proposal",
        "Turn in a one-page project proposal and supporting notes.",
        "2026-05-01T17:00:00-04:00",
        50,
        0,
    ),
]


def current_timestamp() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_connection(db_path: Path | str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    connection = sqlite3.connect(str(db_path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database(db_path: Path | str = DEFAULT_DB_PATH) -> None:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    connection = get_connection(db_path)
    try:
        connection.executescript(SCHEMA)
        ensure_schema_updates(connection)
        seed_data(connection)
        ensure_submission_tokens(connection)
        connection.commit()
    finally:
        connection.close()


def table_columns(connection: sqlite3.Connection, table_name: str) -> set[str]:
    rows = connection.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {str(row["name"]) for row in rows}


def ensure_schema_updates(connection: sqlite3.Connection) -> None:
    assignment_columns = table_columns(connection, "assignments")
    if "anonymous_grading" not in assignment_columns:
        connection.execute(
            "ALTER TABLE assignments ADD COLUMN anonymous_grading INTEGER NOT NULL DEFAULT 0"
        )

    submission_columns = table_columns(connection, "submissions")
    if "anonymous_token" not in submission_columns:
        connection.execute("ALTER TABLE submissions ADD COLUMN anonymous_token TEXT")


def seed_data(connection: sqlite3.Connection) -> None:
    connection.executemany(
        "INSERT OR IGNORE INTO users (username, display_name, role) VALUES (?, ?, ?)",
        SEED_USERS,
    )

    for username, staff_role in SEED_STAFF_ROLES.items():
        user = connection.execute(
            "SELECT id FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if user is None:
            continue
        connection.execute(
            """
            INSERT INTO staff_roles (user_id, staff_role)
            VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE SET staff_role = excluded.staff_role
            """,
            (int(user["id"]), staff_role),
        )

    for assignment in SEED_ASSIGNMENTS:
        title, description, due_at, max_score, anonymous_grading = assignment
        existing = connection.execute(
            "SELECT id FROM assignments WHERE title = ?",
            (title,),
        ).fetchone()
        if existing is None:
            connection.execute(
                """
                INSERT INTO assignments (title, description, due_at, max_score, anonymous_grading)
                VALUES (?, ?, ?, ?, ?)
                """,
                (title, description, due_at, max_score, anonymous_grading),
            )
        else:
            connection.execute(
                """
                UPDATE assignments
                SET description = ?, due_at = ?, max_score = ?, anonymous_grading = ?
                WHERE id = ?
                """,
                (description, due_at, max_score, anonymous_grading, int(existing["id"])),
            )


def sanitize_filename(filename: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("._")
    return cleaned or "submission.bin"


def safe_file_suffix(filename: str | None) -> str:
    if not filename:
        return ""
    suffix = Path(filename).suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{1,10}", suffix):
        return suffix
    return ""


def generate_anonymous_token(connection: sqlite3.Connection) -> str:
    while True:
        candidate = f"ANON-{secrets.token_hex(4).upper()}"
        exists = connection.execute(
            "SELECT 1 FROM submissions WHERE anonymous_token = ?",
            (candidate,),
        ).fetchone()
        if exists is None:
            return candidate


def ensure_submission_tokens(connection: sqlite3.Connection) -> None:
    rows = connection.execute(
        "SELECT id FROM submissions WHERE anonymous_token IS NULL OR anonymous_token = ''"
    ).fetchall()
    for row in rows:
        connection.execute(
            "UPDATE submissions SET anonymous_token = ? WHERE id = ?",
            (generate_anonymous_token(connection), int(row["id"])),
        )


def log_audit(
    connection: sqlite3.Connection,
    actor_id: int | None,
    action: str,
    entity_type: str,
    entity_id: int,
    details: dict[str, Any] | None = None,
) -> None:
    connection.execute(
        """
        INSERT INTO audit_log (actor_id, action, entity_type, entity_id, details, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            actor_id,
            action,
            entity_type,
            entity_id,
            json.dumps(details or {}),
            current_timestamp(),
        ),
    )


def list_users(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    return connection.execute(
        f"""
        SELECT * FROM ({USER_SELECT})
        ORDER BY
            CASE role
                WHEN 'student' THEN 0
                WHEN 'ta' THEN 1
                WHEN 'instructor' THEN 2
                ELSE 3
            END,
            display_name
        """
    ).fetchall()


def get_user(connection: sqlite3.Connection, user_id: int) -> sqlite3.Row | None:
    return connection.execute(
        f"SELECT * FROM ({USER_SELECT}) WHERE id = ?",
        (user_id,),
    ).fetchone()


def get_user_by_username(connection: sqlite3.Connection, username: str) -> sqlite3.Row | None:
    return connection.execute(
        f"SELECT * FROM ({USER_SELECT}) WHERE username = ?",
        (username,),
    ).fetchone()


def list_assignments(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    return connection.execute(
        "SELECT * FROM assignments ORDER BY due_at, id"
    ).fetchall()


def get_assignment(connection: sqlite3.Connection, assignment_id: int) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM assignments WHERE id = ?",
        (assignment_id,),
    ).fetchone()


def get_submission(
    connection: sqlite3.Connection, submission_reference: int | str
) -> sqlite3.Row | None:
    reference_text = str(submission_reference)
    if reference_text.isdigit():
        query = f"{SUBMISSION_SELECT} WHERE s.id = ?"
        parameter: int | str = int(reference_text)
    else:
        query = f"{SUBMISSION_SELECT} WHERE s.anonymous_token = ?"
        parameter = reference_text
    return connection.execute(query, (parameter,)).fetchone()


def list_submissions_for_student(
    connection: sqlite3.Connection, student_id: int, assignment_id: int | None = None
) -> list[sqlite3.Row]:
    if assignment_id is None:
        query = f"{SUBMISSION_SELECT} WHERE s.student_id = ? ORDER BY s.submitted_at DESC, s.id DESC"
        params: tuple[Any, ...] = (student_id,)
    else:
        query = (
            f"{SUBMISSION_SELECT} WHERE s.student_id = ? AND s.assignment_id = ? "
            "ORDER BY s.submitted_at DESC, s.id DESC"
        )
        params = (student_id, assignment_id)
    return connection.execute(query, params).fetchall()


def list_submissions_for_assignment(
    connection: sqlite3.Connection, assignment_id: int
) -> list[sqlite3.Row]:
    return connection.execute(
        f"{SUBMISSION_SELECT} WHERE s.assignment_id = ? ORDER BY s.submitted_at DESC, s.id DESC",
        (assignment_id,),
    ).fetchall()


def list_all_submissions(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    return connection.execute(
        f"{SUBMISSION_SELECT} ORDER BY s.submitted_at DESC, s.id DESC"
    ).fetchall()


def get_submission_activity(connection: sqlite3.Connection, submission_id: int) -> list[sqlite3.Row]:
    return connection.execute(
        """
        SELECT
            audit_log.id,
            audit_log.action,
            audit_log.details,
            audit_log.created_at,
            users.display_name AS actor_name
        FROM audit_log
        LEFT JOIN users ON users.id = audit_log.actor_id
        WHERE audit_log.entity_type = 'submission' AND audit_log.entity_id = ?
        ORDER BY audit_log.created_at DESC, audit_log.id DESC
        """,
        (submission_id,),
    ).fetchall()


def create_submission(
    connection: sqlite3.Connection,
    upload_dir: Path | str,
    assignment_id: int,
    student_id: int,
    text_response: str,
    notes: str,
    file_name: str | None = None,
    file_bytes: bytes | None = None,
    content_type: str | None = None,
) -> int:
    upload_dir = Path(upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    anonymous_token = generate_anonymous_token(connection)

    cursor = connection.execute(
        """
        INSERT INTO submissions (
            assignment_id,
            student_id,
            anonymous_token,
            submitted_at,
            text_response,
            notes,
            file_name,
            storage_path,
            content_type
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            assignment_id,
            student_id,
            anonymous_token,
            current_timestamp(),
            text_response,
            notes,
            file_name,
            None,
            content_type,
        ),
    )
    submission_id = int(cursor.lastrowid)

    storage_path = None
    if file_name and file_bytes is not None:
        suffix = safe_file_suffix(file_name)
        storage_path = upload_dir / f"{anonymous_token.lower()}{suffix}"
        storage_path.write_bytes(file_bytes)
        connection.execute(
            "UPDATE submissions SET storage_path = ? WHERE id = ?",
            (str(storage_path), submission_id),
        )

    log_audit(
        connection,
        actor_id=student_id,
        action="submitted",
        entity_type="submission",
        entity_id=submission_id,
        details={
            "assignment_id": assignment_id,
            "anonymous_token": anonymous_token,
            "stored_file": bool(storage_path),
        },
    )
    connection.commit()
    return submission_id


def upsert_grade(
    connection: sqlite3.Connection,
    submission_id: int,
    grader_id: int,
    score: float,
    overall_grade: str,
    feedback: str,
) -> None:
    connection.execute(
        """
        INSERT INTO grades (
            submission_id,
            grader_id,
            score,
            overall_grade,
            feedback,
            graded_at
        )
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(submission_id) DO UPDATE SET
            grader_id = excluded.grader_id,
            score = excluded.score,
            overall_grade = excluded.overall_grade,
            feedback = excluded.feedback,
            graded_at = excluded.graded_at
        """,
        (
            submission_id,
            grader_id,
            score,
            overall_grade,
            feedback,
            current_timestamp(),
        ),
    )
    log_audit(
        connection,
        actor_id=grader_id,
        action="graded",
        entity_type="submission",
        entity_id=submission_id,
        details={"score": score, "overall_grade": overall_grade},
    )
    connection.commit()
