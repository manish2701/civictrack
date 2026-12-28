# CivicTrack — Class Diagram

Domain classes as implemented in `backend/app/models/` (SQLAlchemy 2.x).
Service classes/functions (`workflow.change_status`, `scope`, `geo`,
`images`, `notify`, `audit`, `analytics`, SLA job) operate on these
entities; all status changes go through the single `change_status()`
function.

```mermaid
classDiagram
    class User {
        +int user_id
        +string name
        +string email
        +string password_hash (nullable, legacy)
        +string google_sub (unique, nullable)
        +UserRole role
        +string phone
        +int department_id
        +bool is_active
        +datetime created_at
    }
    class Department {
        +int department_id
        +string department_name
        +string description
        +bool is_active
    }
    class ComplaintCategory {
        +int category_id
        +string category_name
        +int department_id
        +int sla_hours
        +bool is_active
    }
    class Complaint {
        +int complaint_id
        +string reference
        +int user_id
        +int category_id
        +int department_id
        +string title
        +string description
        +string address_landmark
        +float latitude
        +float longitude
        +geography location
        +ComplaintStatus status
        +datetime sla_deadline
        +bool is_overdue
        +int reopen_count
        +datetime created_at
        +datetime updated_at
    }
    class ComplaintImage {
        +int image_id
        +int complaint_id
        +string image_url
        +ImageType image_type
        +int uploaded_by
        +datetime uploaded_at
    }
    class Assignment {
        +int assignment_id
        +int complaint_id
        +int officer_id
        +int worker_id
        +datetime assigned_at
        +bool is_current
    }
    class StatusHistory {
        +int history_id
        +int complaint_id
        +ComplaintStatus old_status
        +ComplaintStatus new_status
        +int updated_by
        +string remarks
        +datetime updated_at
    }
    class WorkNote {
        +int note_id
        +int complaint_id
        +int user_id
        +string note
        +datetime created_at
    }
    class Notification {
        +int notification_id
        +int user_id
        +int complaint_id
        +string message
        +bool is_read
        +datetime created_at
    }
    class Feedback {
        +int feedback_id
        +int complaint_id
        +int user_id
        +int rating
        +string comments
        +datetime created_at
    }
    class Escalation {
        +int escalation_id
        +int complaint_id
        +datetime escalated_at
        +string reason
        +datetime resolved_at
        +int resolved_by
    }
    class ComplaintLink {
        +int link_id
        +int parent_complaint_id
        +int linked_complaint_id
        +int created_by
        +datetime created_at
    }
    class AuditLog {
        +int log_id
        +int user_id
        +string action
        +string entity_type
        +int entity_id
        +json details
        +datetime created_at
    }
    Department "1" --> "0..*" User : employs officers/workers
    Department "1" --> "0..*" ComplaintCategory : responsible for
    User "1" --> "0..*" Complaint : submits
    ComplaintCategory "1" --> "0..*" Complaint : categorises
    Department "0..1" --> "0..*" Complaint : routed to
    Complaint "1" *-- "1..*" ComplaintImage : evidence
    Complaint "1" *-- "0..*" Assignment : assignment history
    Complaint "1" *-- "1..*" StatusHistory : transitions
    Complaint "1" *-- "0..*" WorkNote : progress notes
    Complaint "1" --> "0..1" Feedback : rated once
    Complaint "1" *-- "0..*" Escalation : overdue periods
    Complaint "1" --> "0..*" ComplaintLink : parent / linked
    User "1" --> "0..*" Notification : receives
    User "1" --> "0..*" AuditLog : admin actions
```

Notes: `Complaint.reference` (e.g. `CT-000042`) is computed from the id,
not stored. One current assignment and one unresolved escalation per
complaint are enforced by partial unique indexes.
