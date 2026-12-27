# CivicTrack — Sequence Diagrams

Three sequences required by plan Section 15. All API calls are under
`/api/v1` and carry a Bearer JWT after login.

## 1. Complaint submission with duplicate detection

```mermaid
sequenceDiagram
    actor Citizen
    participant FE as React frontend
    participant API as FastAPI
    participant DB as PostgreSQL + PostGIS
    Citizen->>FE: Details, map pin, landmark, BEFORE photos
    FE->>API: GET /complaints/check-duplicates?category_id&lat&lng
    API->>DB: ST_DWithin(location, point, 50 m), same category, open
    DB-->>API: Candidates (nearest first, no reporter data)
    API-->>FE: Possible duplicates
    alt Citizen links to a candidate
        Citizen->>FE: Link my report
        FE->>API: POST /complaints (multipart, link_to_complaint_id)
    else Submit separately / no candidates
        FE->>API: POST /complaints (multipart)
    end
    API->>API: Validate + EXIF-strip images, route department, SLA deadline
    API->>DB: Complaint + images + history + notifications (one transaction)
    API-->>FE: 201 complaint with CT- reference
    FE-->>Citizen: Success + reference
```

## 2. Officer assignment and field-worker resolution

```mermaid
sequenceDiagram
    actor Officer
    actor Worker
    participant API as FastAPI
    participant DB as PostgreSQL
    Officer->>API: GET /complaints?status=SUBMITTED (department queue)
    API-->>Officer: Queue (linked reports excluded, linked-count badge)
    Officer->>API: GET /departments/me/workers
    Officer->>API: POST /complaints/{id}/assign {worker_id, note}
    API->>DB: Lock row, assignment row, change_status ASSIGNED, notify worker + citizen
    API-->>Officer: Updated complaint
    Worker->>API: POST /complaints/{id}/start
    API->>DB: change_status IN_PROGRESS, notify citizen + officers
    Worker->>API: POST /complaints/{id}/notes {note}
    Worker->>API: POST /complaints/{id}/resolve (notes + AFTER photos)
    API->>API: Validate + EXIF-strip AFTER images
    API->>DB: Images + change_status RESOLVED, clear escalation,<br/>linked reports RESOLVED, notify citizen + officers
    API-->>Worker: Resolved complaint
```

## 3. Citizen verification and reopening

```mermaid
sequenceDiagram
    actor Citizen
    participant API as FastAPI
    participant DB as PostgreSQL
    Citizen->>API: GET /complaints/{id}
    API-->>Citizen: BEFORE/AFTER evidence, timeline, resolution notes
    alt Verify
        Citizen->>API: POST /complaints/{id}/verify {rating?, comments?}
        API->>DB: RESOLVED -> VERIFIED, feedback row if rating,<br/>VERIFIED -> CLOSED, notify officers + worker
        API-->>Citizen: CLOSED complaint with feedback
    else Reopen
        Citizen->>API: POST /complaints/{id}/reopen (reason + optional photos)
        API->>DB: REOPENED, reopen_count+1, fresh SLA deadline,<br/>assignment cleared, unlink if linked, notify officers + previous worker
        API-->>Citizen: REOPENED complaint (back in officer queue)
    end
    opt Feedback skipped at verification
        Citizen->>API: POST /complaints/{id}/feedback {rating, comments?}
        API-->>Citizen: Feedback stored (once only)
    end
```
