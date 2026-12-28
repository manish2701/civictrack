# CivicTrack — Deployment Diagram

Local demo deployment (plan Section 16): no paid services. Only the
database runs in Docker; backend and frontend run directly on the
development/demo machine.

```mermaid
flowchart LR
    subgraph DemoMachine["Demo machine (Mac / laptop)"]
        Browser[Web browser]
        Vite[Vite dev server<br/>React SPA<br/>localhost:5173]
        Uvicorn[Uvicorn single worker<br/>FastAPI<br/>localhost:8000]
        Uploads[(backend/uploads/<br/>complaint photos)]
        subgraph Docker["Docker Compose"]
            PG[(postgis/postgis:16-3.4<br/>PostgreSQL + PostGIS<br/>localhost:5432<br/>named volume)]
        end
        Browser --> Vite
        Browser -->|/api/v1 JSON| Uvicorn
        Uvicorn --> PG
        Uvicorn --> Uploads
    end
    OSM([OpenStreetMap tiles<br/>internet])
    Browser -->|map tiles| OSM
```

Notes:

- Single Uvicorn worker is deliberate: the APScheduler SLA job and the
  Google sign-in needs internet (GIS script + token verification).
- Configuration via `.env` files (untracked); see README setup.
- A production deployment would add a reverse proxy/HTTPS, managed
  PostgreSQL, object storage for images, and a shared rate-limit store —
  listed as future enhancements, out of v1 scope.
