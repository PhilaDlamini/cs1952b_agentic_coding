# Mini-Gradescope System Flowchart

This flowchart matches the current implementation in this repository.

```mermaid
flowchart TD
    subgraph Actors
        Student[Student]
        Grader[Grader]
    end

    subgraph Client
        Browser[Local Browser UI]
    end

    subgraph App["Mini-Gradescope Python App"]
        Router[HTTP Server and Route Handlers]
        Session[Demo Sign-In and Session Cookie]
        Access[Role Checks in Handlers]
        Assignments[Assignment Views]
        Submission[Submission Workflow]
        Review[Manual Grading Workflow]
        Files[File Download Handler]
    end

    subgraph Storage
        Users[(SQLite: users)]
        AssignmentDB[(SQLite: assignments)]
        SubmissionDB[(SQLite: submissions)]
        GradeDB[(SQLite: grades)]
        AuditDB[(SQLite: audit_log)]
        Uploads[(Disk: storage/uploads)]
    end

    Student -->|sign in, submit, view own results| Browser
    Grader -->|sign in, review and grade| Browser

    Browser --> Router
    Router --> Session
    Session --> Users

    Router --> Access
    Access --> Users

    Router --> Assignments
    Assignments --> AssignmentDB

    Router --> Submission
    Submission --> Access
    Submission --> SubmissionDB
    Submission --> Uploads
    Submission --> AuditDB

    Router --> Review
    Review --> Access
    Review --> SubmissionDB
    Review --> GradeDB
    Review --> AuditDB

    Router --> Files
    Files --> Access
    Files --> Uploads
    Files --> SubmissionDB

    Student -->|view own submission history and grades| SubmissionDB
    Grader -->|view all submissions and grades| SubmissionDB
    Grader -->|assign score, overall grade, feedback| GradeDB
```
