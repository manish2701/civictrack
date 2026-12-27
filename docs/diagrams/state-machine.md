# CivicTrack — Complaint State Machine

Escalation (`is_overdue` + escalation record) is independent of status.
`CLOSED` and `REJECTED` are final. Linked duplicate reports follow their
parent while it is open (see plan Section 6). `change_status()` in
`backend/app/services/workflow.py` is the only status-change path;
officer (Step 4), worker (Step 5), and citizen verify/reopen
(Step 6) endpoints all go through it; the full lifecycle is implemented
(MVP checkpoint, tag `v0.1-mvp`).

```mermaid
stateDiagram-v2
    [*] --> SUBMITTED: citizen submits
    SUBMITTED --> ASSIGNED: officer assigns worker
    SUBMITTED --> REJECTED: officer rejects (reason)
    ASSIGNED --> IN_PROGRESS: worker starts
    ASSIGNED --> ASSIGNED: officer reassigns
    ASSIGNED --> REJECTED: officer rejects (reason)
    IN_PROGRESS --> ASSIGNED: officer reassigns
    IN_PROGRESS --> RESOLVED: worker submits after photos + notes
    RESOLVED --> VERIFIED: citizen verifies
    VERIFIED --> CLOSED: system (same transaction)
    RESOLVED --> REOPENED: citizen reopens (reason, new SLA)
    REOPENED --> ASSIGNED: officer assigns worker
    REOPENED --> REJECTED: officer rejects (reason)
    CLOSED --> [*]
    REJECTED --> [*]
```
