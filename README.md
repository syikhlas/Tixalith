# Tixalith

Tixalith is a self-hosted support ticket API. Create a ticket, track its status and
close it when the issue is resolved. Policy search and AI-assisted replies are planned.

**Local preview.** Use synthetic data only. Anyone who can reach this API can read,
modify or delete tickets. Keep it off public networks until authentication and
organization isolation are available.

## Start with Docker Compose and PostgreSQL 16

Install Docker with Compose v2. Clone the repository and enter the project folder.

```sh
git clone https://github.com/syikhlas/Tixalith.git
cd Tixalith
```

Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD` to a unique random
alphanumeric value before the first start. Keep this file private. Then run

```sh
docker compose up --build --wait
docker compose exec -T api python - < smoke_test.py
```

The second command uses a POSIX shell. In PowerShell use
`Get-Content -Raw smoke_test.py | docker compose exec -T api python -`.
The check creates, updates and removes one synthetic ticket.

Open [the API docs](http://127.0.0.1:8000/docs). The API binds to loopback on
port 8000. PostgreSQL stays inside the Compose network. Stop with
`docker compose down`. The named volume keeps tickets between starts.
Changing the password in the environment does not rotate an initialized database password.

## Develop with SQLite on Windows

Install Python 3.12. Open PowerShell in the repository root.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --reload
```

On Linux or macOS use python3.12 to create the environment and .venv/bin/python for the remaining commands.

## Try a ticket

Visit [Swagger UI](http://127.0.0.1:8000/docs). Expand POST /tickets, select Try it out, paste this example and click Execute.

```json
{
  "subject": "Laptop return",
  "description": "I bought a laptop 20 days ago. Can I return it?",
  "status": "open"
}
```

Expect HTTP 201 and a new ID. Use GET /tickets to see the queue. Use the ID with
GET, PUT or DELETE /tickets/{ticket_id}. PUT replaces the entire ticket.
Valid statuses are open, in_progress and closed. GET /health checks process availability.


GET /ready checks database access. SQLite mode uses `tixalith.db` or an existing
`resolveai.db` if it is the only database. PostgreSQL uses a separate store.
Existing SQLite tickets are not imported automatically. To run against a separate
PostgreSQL instance, set `TIXALITH_DB=postgres` and the standard libpq variables
`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD` and `PGDATABASE`. Startup creates missing
tables. Schema migrations are planned.

## Contributing

See [the contribution guide](CONTRIBUTING.md). Next priorities are authentication,
organization access controls and migrations, followed by retrieval with citations
and Redis caching.

## License

[Apache License 2.0](LICENSE)
