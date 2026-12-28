# CivicTrack — ER Diagram

Thirteen tables. Integer identity primary keys throughout.
`complaints.location` is a PostGIS `geography(Point,4326)` with a GIST index.

```mermaid
erDiagram
    DEPARTMENTS ||--o{ USERS : "officers/workers belong to"
    DEPARTMENTS ||--o{ COMPLAINT_CATEGORIES : "responsible for"
    DEPARTMENTS ||--o{ COMPLAINTS : "routed to (snapshot)"
    USERS ||--o{ COMPLAINTS : "citizen submits"
    COMPLAINT_CATEGORIES ||--o{ COMPLAINTS : "categorises"
    COMPLAINTS ||--o{ COMPLAINT_IMAGES : "evidence"
    USERS ||--o{ COMPLAINT_IMAGES : "uploads"
    COMPLAINTS ||--o{ ASSIGNMENTS : "assignment history"
    USERS ||--o{ ASSIGNMENTS : "officer assigns"
    USERS ||--o{ ASSIGNMENTS : "worker assigned"
    COMPLAINTS ||--o{ STATUS_HISTORY : "transitions"
    COMPLAINTS ||--o{ WORK_NOTES : "progress notes"
    USERS ||--o{ NOTIFICATIONS : "receives"
    COMPLAINTS ||--o{ NOTIFICATIONS : "about (nullable)"
    COMPLAINTS ||--o| FEEDBACK : "rated once"
    COMPLAINTS ||--o{ ESCALATIONS : "overdue periods"
    COMPLAINTS ||--o{ COMPLAINT_LINKS : "parent of linked reports"
    COMPLAINTS ||--o{ COMPLAINT_LINKS : "linked report"
    USERS ||--o{ AUDIT_LOG : "admin actions"

    USERS {
        int user_id PK
        string name
        string email UK
        string password_hash "nullable, legacy"
        string google_sub "unique, nullable"
        enum role
        string phone
        int department_id FK
        boolean is_active
        timestamptz created_at
    }
    DEPARTMENTS {
        int department_id PK
        string department_name UK
        text description
        boolean is_active
    }
    COMPLAINT_CATEGORIES {
        int category_id PK
        string category_name UK
        int department_id FK
        int sla_hours
        boolean is_active
    }
    COMPLAINTS {
        int complaint_id PK
        int user_id FK
        int category_id FK
        int department_id FK
        string title
        text description
        string address_landmark
        float latitude
        float longitude
        geography location
        enum status
        timestamptz sla_deadline
        boolean is_overdue
        int reopen_count
        timestamptz created_at
        timestamptz updated_at
    }
    COMPLAINT_IMAGES {
        int image_id PK
        int complaint_id FK
        string image_url
        enum image_type
        int uploaded_by FK
        timestamptz uploaded_at
    }
    ASSIGNMENTS {
        int assignment_id PK
        int complaint_id FK
        int officer_id FK
        int worker_id FK
        timestamptz assigned_at
        boolean is_current
    }
    STATUS_HISTORY {
        int history_id PK
        int complaint_id FK
        enum old_status
        enum new_status
        int updated_by FK
        text remarks
        timestamptz updated_at
    }
    WORK_NOTES {
        int note_id PK
        int complaint_id FK
        int user_id FK
        text note
        timestamptz created_at
    }
    NOTIFICATIONS {
        int notification_id PK
        int user_id FK
        int complaint_id FK
        text message
        boolean is_read
        timestamptz created_at
    }
    FEEDBACK {
        int feedback_id PK
        int complaint_id FK,UK
        int user_id FK
        int rating
        text comments
        timestamptz created_at
    }
    ESCALATIONS {
        int escalation_id PK
        int complaint_id FK
        timestamptz escalated_at
        text reason
        timestamptz resolved_at
        int resolved_by FK
    }
    COMPLAINT_LINKS {
        int link_id PK
        int parent_complaint_id FK
        int linked_complaint_id FK
        int created_by FK
        timestamptz created_at
    }
    AUDIT_LOG {
        int log_id PK
        int user_id FK
        string action
        string entity_type
        int entity_id
        json details
        timestamptz created_at
    }
```

Key constraints: one current assignment per complaint and one unresolved
escalation per complaint (partial unique indexes); feedback rating 1–5;
category `sla_hours > 0`; officers/workers must have a department;
a complaint link cannot reference itself and each (parent, linked) pair is
unique.
