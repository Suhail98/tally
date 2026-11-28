# tally

**Live polls.** Ask a question, share the link, watch the votes land.

Built by the tally product team. This README is for developers working on the app.
**Putting tally into production? Start with [PROJECT.md](PROJECT.md).**

## What's inside

```
api/        the HTTP API: Python 3.14 + FastAPI. Every route lives under /api.
web/        the front end: plain HTML, CSS and JavaScript files. No build step.
scripts/    devserver.py, a laptop-only web server (see "Run it on your laptop").
```

How the pieces talk to each other:

```
browser ──► web server ──► static files from web/        /   /p/<id>   /app.js   /style.css ...
                     └──► /api/...  ──►  API :8000  ──►  PostgreSQL
```

The browser only ever calls **same-origin** `/api/...`. The API sends no CORS headers, so
whatever serves `web/` must also forward `/api/` to the API.

## Run it on your laptop

You need Python 3.14. Docker is handy for a real PostgreSQL.

```bash
cd api
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

# quickest: the in-memory store (everything is gone when you stop it)
DATABASE_URL=memory:// ADMIN_TOKEN=dev-admin-token-123456 uvicorn app.main:app --reload
```

In a second terminal, from the repo root:

```bash
python scripts/devserver.py            # open http://127.0.0.1:8080
```

`devserver.py` serves `web/`, answers `/p/<id>` with `poll.html` and forwards `/api/` to the API
on port 8000. It is a convenience for laptops only: no TLS, no limits, no security headers.

With a real PostgreSQL instead of the in-memory store:

```bash
docker run -d --name tally-pg -p 127.0.0.1:5432:5432 \
  -e POSTGRES_USER=tally -e POSTGRES_PASSWORD=devpass -e POSTGRES_DB=tally postgres:18-alpine

DATABASE_URL=postgresql://tally:devpass@127.0.0.1:5432/tally \
ADMIN_TOKEN=dev-admin-token-123456 uvicorn app.main:app --reload
```

## Configuration

Everything is configured with environment variables.

| Variable | Required | Default | What it does |
|---|---|---|---|
| `DATABASE_URL` | yes | | `postgresql://USER:PASSWORD@HOST:5432/DBNAME`. `memory://` = in-memory store (laptops and tests). Keep the password free of `@ : / ? #`, or URL-encode it. |
| `ADMIN_TOKEN` | yes | | Bearer token for creating, closing and deleting polls. At least 16 characters: the API refuses to start without one. |
| `GIT_SHA` | no | `dev` | The commit the API was built from. Shown by `/api/version` and in the page footer. |
| `DOCS_ENABLED` | no | `true` | Serves the interactive API docs at `/api/docs` and `/api/openapi.json`. |
| `DB_CONNECT_RETRIES` | no | `30` | At start-up the API waits up to this many seconds for PostgreSQL before giving up. |

Secrets can also be read from files (Docker/Compose secrets): set `ADMIN_TOKEN_FILE=/run/secrets/admin_token`
instead of `ADMIN_TOKEN`. The same works for `DATABASE_URL_FILE`.

## Notes for whoever runs this in production

From the app team, everything we know about how tally behaves:

- **Start command:** from `api/`, with the packages in `api/requirements.txt` installed:
  `uvicorn app.main:app --host 0.0.0.0 --port 8000`.
  uvicorn listens on `127.0.0.1` unless you pass `--host`.
- **Stateless:** all state lives in PostgreSQL. The API can be restarted or replaced at any time.
- **Schema:** on start-up the API creates its tables if they are missing. There is no separate migration step.
- **Start-up order:** the API waits for PostgreSQL (see `DB_CONNECT_RETRIES`), then exits with an error if it never came up.
- **Health:** `GET /api/healthz` returns `200 {"status":"ok","store":"postgres","db":"up"}`, or `503` when the database is unreachable.
- **Disk:** the API writes nothing to disk. Logs go to stdout/stderr.
- **The front end** is a folder of plain files. The web server has to:
  1. serve the files in `web/`,
  2. answer `/p/<number>` with `web/poll.html` (poll pages are routed in the browser),
  3. forward `/api/...` to the API with the path unchanged.

## API

| Method | Path | Auth | What it does |
|---|---|---|---|
| `GET` | `/api/healthz` | | Health of the API and its database |
| `GET` | `/api/version` | | App version and commit |
| `GET` | `/api/polls` | | Polls, newest first (max 200) |
| `POST` | `/api/polls` | admin | Create: `{"question": "...", "options": ["...", "..."]}` (2 to 6 options) → `201` |
| `GET` | `/api/polls/{id}` | | One poll with its vote counts |
| `POST` | `/api/polls/{id}/votes` | | Vote: `{"option_id": 3, "voter_id": "<random id>"}` → `201`; `409` if already voted or closed |
| `POST` | `/api/polls/{id}/close` | admin | Stop voting |
| `DELETE` | `/api/polls/{id}` | admin | Delete the poll and its votes → `204` |
| `GET` | `/api/admin/stats` | admin | Counts, store type, uptime |

**admin** = header `Authorization: Bearer <ADMIN_TOKEN>`. The browser keeps a random `voter_id` in
localStorage: one vote per browser per poll.

## Tests

```bash
cd api
pytest                                             # unit tests, in-memory store, no database needed
TEST_DATABASE_URL=postgresql://tally:devpass@127.0.0.1:5432/tally pytest   # + PostgreSQL integration tests
```

The integration tests create and delete their own polls. Point them at a throwaway database.

## Dependencies

Every version is pinned: `api/requirements.txt` (runtime, direct and transitive) and
`api/requirements-dev.txt` (adds the test tools). Nothing else is needed at runtime.
