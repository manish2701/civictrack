# CivicTrack — Use Case Diagram (draft, Step 0)

Mermaid flowchart representation of the four actors and their use cases.
There is no officer "request clarification" use case and no separate
"accepted" state in v1 (see plan Decision Log).

```mermaid
flowchart LR
    Citizen([Citizen])
    Admin([Administrator])
    Officer([Department Officer])
    Worker([Field Worker])

    subgraph CivicTrack
        UC1(Register / log in)
        UC2(Submit complaint with map + photos)
        UC3(Review possible duplicates / link report)
        UC4(Track own complaints and timeline)
        UC5(Verify resolution / reopen / feedback)
        UC6(Manage users, departments, categories, SLA)
        UC7(Route unrouted complaints)
        UC8(View escalations and analytics)
        UC9(Review department queue)
        UC10(Assign / reassign worker)
        UC11(Reject complaint with reason)
        UC12(Start work and add notes)
        UC13(Submit resolution with after photos)
        UC14(Receive in-app notifications)
    end

    Citizen --> UC1
    Citizen --> UC2
    Citizen --> UC3
    Citizen --> UC4
    Citizen --> UC5
    Citizen --> UC14

    Admin --> UC1
    Admin --> UC6
    Admin --> UC7
    Admin --> UC8
    Admin --> UC14

    Officer --> UC1
    Officer --> UC9
    Officer --> UC10
    Officer --> UC11
    Officer --> UC8
    Officer --> UC14

    Worker --> UC1
    Worker --> UC12
    Worker --> UC13
    Worker --> UC14
```
