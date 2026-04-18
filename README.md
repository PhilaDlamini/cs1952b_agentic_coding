# Mini-Gradescope

A minimal assignment submission and grading system with a local web UI.

This branch contains the Part I implementation.

## What it does

- Students can sign in as a demo user and submit work for an assignment.
- Graders can review all submissions, assign a score, set an overall grade, and leave feedback.
- Results are stored in SQLite and remain available across runs.
- Students can only view their own submissions and grades.
- Graders can view every submission plus the audit trail for submit and grade events.

## Stack

- Python 3.12
- Standard library HTTP server
- SQLite for persistence
- No third-party dependencies required

## Run locally

```bash
python3 app.py
```

Then open [http://127.0.0.1:8000](http://127.0.0.1:8000).

## Demo users

- `Alice Johnson` (`student`)
- `Bob Singh` (`student`)
- `Morgan Reed` (`grader`)
- `Professor Chen` (`grader`)

## Project layout

- `app.py`: starts the local web server
- `mini_gradescope/db.py`: schema, seed data, and persistence helpers
- `mini_gradescope/web.py`: routing, HTML rendering, and permission checks
- `static/styles.css`: UI styling
- `tests/test_app.py`: end-to-end smoke tests
- `docs/system-flowchart.md`: Mermaid system diagram

## Run tests

```bash
python3 -m unittest discover -s tests -v
```
