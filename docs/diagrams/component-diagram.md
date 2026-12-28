# CivicTrack — Component Diagram

```mermaid
flowchart TB
    subgraph Browser
        FE[React + TypeScript SPA<br/>Vite, Tailwind, react-router<br/>Leaflet maps, Recharts]
    end
    subgraph Backend["FastAPI backend (single Uvicorn worker)"]
        Routers[Routers<br/>auth, complaints, departments,<br/>admin, escalations, notifications, analytics]
        Services[Services<br/>workflow.change_status, scope, geo,<br/>images, notify, audit, analytics]
        Core[Core<br/>Google ID-token verification,<br/>JWT security, deps/roles, config]
        Scheduler[APScheduler<br/>SLA check every 15 min<br/>+ CLI entry point]
        Routers --> Services
        Routers --> Core
        Scheduler --> Services
    end
    DB[(PostgreSQL 16 + PostGIS<br/>13 tables, GIST spatial index)]
    Files[(Local file storage<br/>backend/uploads/<br/>authorised endpoint only)]
    OSM([OpenStreetMap<br/>tile service])

    FE -->|HTTPS/JSON + Bearer JWT<br/>/api/v1| Routers
    FE -->|tile requests| OSM
    Services -->|SQLAlchemy ORM| DB
    Services -->|EXIF-stripped images| Files
    Routers -->|GET /images/id<br/>permission-checked stream| Files
```

Key design points: one `change_status()` path for every status
transition; backend scope checks on every complaint access (404
out-of-scope, 403 wrong role); duplicate detection is a PostGIS
`ST_DWithin` query, never a Python scan; uploads are never statically
mounted.
