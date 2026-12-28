# CivicTrack — Use Case Diagram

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
        UC1(Sign in with Google)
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

UC1 is Google sign-in for all four actors (role from configured email; new emails become citizens), plus
profile self-service (name/phone). Public registration always creates a
Citizen; Administrator/Officer/Worker accounts are provisioned by seed
data (admin user management arrives in Step 7).

Step 9 implements UC14 (Receive in-app notifications) for all four actors
(bell with 30-second unread polling, dropdown, notifications page) and the
analytics half of UC8 (role-scoped dashboards with status/category/
department charts, 30-day trend, worker performance, complaint map, and
public aggregate stats on the landing page).
