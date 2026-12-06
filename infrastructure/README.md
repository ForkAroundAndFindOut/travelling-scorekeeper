# Local runtime

Run the commands from the repository root. The Compose stack uses Linux containers and a pinned PostgreSQL 16/PostGIS 3.7 image for `linux/amd64`. The default fixture mode uses the versioned synthetic contracts. It requires Docker Compose and package access for the first build.

## Start and check

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
docker compose --env-file .env -f infrastructure/compose.yaml config --quiet
docker compose --env-file .env -f infrastructure/compose.yaml up --build -d
docker compose --env-file .env -f infrastructure/compose.yaml ps -a
Invoke-RestMethod http://127.0.0.1:5173/api/readyz
docker compose --env-file .env -f infrastructure/compose.yaml exec db psql -U scorekeeper -d scorekeeper -c 'SELECT postgis_full_version();'
docker compose --env-file .env -f infrastructure/compose.yaml run --rm migrate python -m alembic current
```

Open [the local app](http://127.0.0.1:5173) after the web and API services report healthy. The `migrate` service runs once after PostgreSQL is available. Its successful exit starts the API and worker. The browser uses the web origin for `/api/*`, and Vite forwards those requests to the API service. Only the web port is published, on IPv4 loopback. Set `SCOREKEEPER_WEB_PORT` to use a different loopback port.

Compose supplies `DATABASE_URL` to Python from the internal database address and `POSTGRES_PASSWORD`. Use URL-safe password characters. Keep fixture mode on a trusted local workstation with synthetic data. Private mode uses `SCOREKEEPER_OWNER_ID` to identify the principal and requires a `SCOREKEEPER_TOKEN` of at least 24 characters. Keep the token in `.env` or the shell environment. Use the web sign-in prompt or send a bearer token in the API `Authorization` header. For a deployment behind an authenticated HTTPS entry point, set `SCOREKEEPER_SECURE_COOKIE=1`.

```powershell
docker compose --env-file .env -f infrastructure/compose.yaml logs migrate api worker
docker compose --env-file .env -f infrastructure/compose.yaml down
```

The database named volume survives `down`. Use a distinct Compose project name and loopback port for a fresh migration check alongside an existing stack. The migration chain lives in `database/migrations/versions`. On machines with native Python, set `DATABASE_URL` as below and use `python -m alembic upgrade head --sql` to inspect the full upgrade SQL. The initial revision ensures PostGIS is enabled and retains the extension during a downgrade because the database may already use it.

## Routing service

The default stub reports healthy at `/healthz`. Route and Table requests return HTTP 503 with `DisabledDataset`. To start the optional `graph` profile, supply a W4-prepared OSRM v5.27.1 CH dataset under `OSRM_GRAPH_DIRECTORY`, with the graph and companions named for the `region.osrm` prefix. CH provides both distance and duration in this version's Table results. Put W4's measured service region in `coverage.geojson` in the same directory as a GeoJSON Polygon using longitude, latitude. Set `OSRM_NETWORK_VERSION` to the graph fingerprint in `.env`. The graph override wires the internal URL and mounts the bounds read-only.

```powershell
docker compose --env-file .env -f infrastructure/compose.yaml -f infrastructure/compose.graph.yaml --profile graph up --build -d
```

## Run with native tools

Use Python 3.12, Node 24 and a local PostgreSQL 16 database with PostGIS installed. Give the migration connection permission to create the extension if it has yet to be enabled. Run this setup in PowerShell and repeat the environment assignments in each Python service terminal.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:DATABASE_URL = 'postgresql+psycopg://scorekeeper:scorekeeper_local@127.0.0.1:5432/scorekeeper'
$env:SCOREKEEPER_MODE = 'fixture'
$env:SCOREKEEPER_OWNER_ID = 'local-owner'
$env:OSRM_URL = 'http://127.0.0.1:5000'
.\.venv\Scripts\python.exe -m alembic upgrade head
npm.cmd --prefix apps/web ci
```

Start each process from the repository root in its own terminal. The native Vite proxy uses `http://127.0.0.1:8000` as the API target. Keep these listeners on loopback.

```powershell
.\.venv\Scripts\python.exe infrastructure/docker/osrm_stub.py
.\.venv\Scripts\python.exe -m uvicorn backend.platform.app:app --host 127.0.0.1 --port 8000 --no-access-log
.\.venv\Scripts\python.exe -m backend.platform.worker
npm.cmd --prefix apps/web run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

For a native graph, also set `OSRM_NETWORK_VERSION` and the absolute `OSRM_COVERAGE_FILE` in the API and worker terminals. An unconfigured graph returns typed unavailable estimates.

Set `VITE_SCOREKEEPER_BASEMAP=openfreemap` for an online vector basemap in private mode. The fixture runtime keeps its local synthetic map. Use `SCOREKEEPER_PLANNING_CLOCK` with a pinned UTC instant for a replay. Replaying real schedules requires authorized provider captures kept outside the public repository.
