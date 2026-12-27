# CivicTrack — Activity Diagram

End-to-end complaint handling: submission with duplicate check, officer
assignment, field work, citizen verification, and reopening. Escalation
(SLA job) runs independently of status.

```mermaid
flowchart TD
    A([Citizen starts report wizard]) --> B[Enter category, title, description]
    B --> C[Pick map location + landmark, add 1-5 BEFORE photos]
    C --> D{Same-category open complaints<br/>within 50 m?}
    D -->|Yes| E[Show possible duplicates on map]
    E --> F{Link to existing<br/>or submit separately?}
    F -->|Link| G[Create linked report<br/>follows parent]
    F -->|Separate| H[Create complaint SUBMITTED]
    D -->|No| H
    H --> I{Category mapped<br/>to a department?}
    I -->|No| J[Admin review queue:<br/>assign department]
    J --> K[Officer queue]
    I -->|Yes| K
    K --> L{Officer decision}
    L -->|Reject with reason| M([REJECTED - final])
    L -->|Assign worker| N[ASSIGNED - worker + citizen notified]
    N --> O[Worker starts work IN_PROGRESS]
    O --> P[Worker adds notes]
    P --> Q[Worker submits AFTER photos + notes]
    Q --> R[RESOLVED - citizen notified<br/>linked reports also RESOLVED]
    R --> S{Citizen compares<br/>BEFORE / AFTER}
    S -->|Verify, optional rating| T[VERIFIED then CLOSED]
    S -->|Reopen with reason/photos| U[REOPENED - new SLA period]
    U --> K
    T --> V{Feedback given?}
    V -->|No| W[Citizen may add feedback once]
    V -->|Yes| X([End])
    W --> X
    G -.->|parent resolved| R
```

Parallel process (not shown as a swimlane): the SLA scheduler checks
every 15 minutes (configurable); open complaints past `sla_deadline` are
flagged overdue and escalated exactly once per overdue period, notifying
department officers and admins. Resolving or rejecting clears the
escalation.
