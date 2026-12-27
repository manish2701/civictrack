# CivicTrack — Data Flow Diagrams (draft, Step 0)

## DFD Level 0 (context)

```mermaid
flowchart LR
    Citizen([Citizen])
    Admin([Administrator])
    Officer([Department Officer])
    Worker([Field Worker])
    OSM([OpenStreetMap tiles])

    System((CivicTrack))

    Citizen -->|"complaint details, photos, location, verification"| System
    System -->|"status, duplicate warnings, notifications"| Citizen
    Admin -->|"users, departments, categories, SLA config"| System
    System -->|"reports, escalations, review queue"| Admin
    Officer -->|"assignments, rejections"| System
    System -->|"department queue, escalations"| Officer
    Worker -->|"progress notes, after photos"| System
    System -->|"assigned tasks"| Worker
    System -->|"map tile requests"| OSM
    OSM -->|"map tiles"| System
```

## DFD Level 1

```mermaid
flowchart TB
    Citizen([Citizen])
    Admin([Administrator])
    Officer([Department Officer])
    Worker([Field Worker])

    P1((1. Authentication<br/>and role access))
    P2((2. Complaint reporting<br/>and duplicate detection))
    P3((3. Department workflow<br/>assignment and field work))
    P4((4. Verification,<br/>reopening, feedback))
    P5((5. SLA monitoring<br/>and escalation))
    P6((6. Notifications<br/>and dashboards))

    D1[(Users, departments,<br/>categories)]
    D2[(Complaints, images,<br/>links, history)]
    D3[(Assignments,<br/>work notes)]
    D4[(Feedback)]
    D5[(Escalations)]
    D6[(Notifications,<br/>audit log)]

    Citizen --> P1
    Admin --> P1
    Officer --> P1
    Worker --> P1
    P1 <--> D1

    Citizen -->|"report wizard"| P2
    P2 <--> D1
    P2 --> D2
    P2 -->|"duplicate candidates"| Citizen

    Officer -->|"assign / reject"| P3
    Worker -->|"start / notes / resolve"| P3
    P3 <--> D2
    P3 <--> D3

    Citizen -->|"verify / reopen"| P4
    P4 <--> D2
    P4 --> D4

    P5 -->|"overdue check"| D2
    P5 --> D5
    P5 -->|"escalation alerts"| P6

    P2 --> P6
    P3 --> P6
    P4 --> P6
    P6 <--> D6
    P6 -->|"notifications, dashboards"| Citizen
    P6 -->|"notifications, dashboards"| Admin
    P6 -->|"notifications, dashboards"| Officer
    P6 -->|"notifications, dashboards"| Worker
```
