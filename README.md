# Tixalith

Tixalith is a self-hosted knowledge and workflow platform for technical teams.
Employees ask questions against approved company documents. A reviewer handles
uncertain answers, conflicting policies, onboarding, security and compliance
requests. The original ticket API remains available.

**Start with the [internal IT demo](WORKFLOW.md).** Follow a synthetic VPN access
request through publication, citations, escalation and a policy update.
The default workflow is extractive. Optional Ollama generation produces drafts
for human review. No external AI account is required.

**Local preview.** Use synthetic data on loopback. Registration is open. This
preview lacks email verification, session revocation and password recovery.
Reviewers can see all knowledge cases in their organization. Keep confidential
material out of the demo. This is not a legal advice service.

**Upgrade notice.** Back up the database first. Older tickets lack organization
ownership. The original `tickets` table is preserved but hidden from this API.
New tickets live in `org_tickets`. No automatic import runs. Verify ownership
before transferring any records. Existing clients must now send bearer tokens.

## Workspace

The Docker image includes a React dashboard. After startup open
[the workspace](http://127.0.0.1:8000). Choose **Create workspace** to become
an admin, then **Invites** to create a reviewer invitation. Use **Join a team**
in another tab. Add a PDF, DOCX or plain-text draft under **Knowledge**.
The reviewer approves the extracted text before employees use **Ask**.
Use **Refresh** to see new decisions. Tickets and audit history remain available
to the appropriate roles. The UI shows the first page of each collection.

POST /documents/upload accepts multipart fields file, document, topic, title,
category and optional newline-separated questions. Uploads allow 5 MiB and
32,000 extracted characters. Text PDFs are limited to 60 pages. DOCX extraction
reads paragraphs from the document body. Images, OCR and page layout are not
supported. Check text order before publication. Use trusted files only.

See [private staging and model configuration](STAGING.md) for optional
pgvector search with Ollama embeddings and OpenAI or Ollama reviewer drafts.
Default setup requires no model credentials. Do not enable external processing
without approval.

## Start with Docker Compose, PostgreSQL 16 and Redis

Install Docker with Compose v2. Clone the repository and enter the project folder.

```sh
git clone https://github.com/syikhlas/Tixalith.git
cd Tixalith
```

Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD` to a unique random
alphanumeric value before the first start. Keep this file private.
For sessions that survive restarts set `TIXALITH_JWT_SECRET` to a separate random
key generated with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
For local Python runs, export the key in the shell. Without it each process
generates a fresh key, so use a single worker and sign in after restarting.
The API rejects configured keys shorter than 32 bytes. Then run

```sh
docker compose up --build --wait
docker compose exec -T api python - < smoke_test.py
```

The second command uses a POSIX shell. In PowerShell use
`Get-Content -Raw smoke_test.py | docker compose exec -T api python -`.
The ticket check creates two test organizations and three accounts with random
credentials. It removes its ticket but leaves the disposable accounts in place.
Run this only against a test database.

Open [the API docs](http://127.0.0.1:8000/docs). The API binds to loopback on
port 8000. PostgreSQL stays inside the Compose network. Stop with
`docker compose down`. The named volume keeps tickets between starts.
Changing the password in the environment does not rotate an initialized database password.

## Develop with SQLite on Windows

Install Python 3.12. For the optional dashboard install Node 22 and run `npm ci` then `npm run build` in a POSIX shell or WSL. Open PowerShell in the repository root.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --reload
```

On Linux or macOS use python3.12 to create the environment and .venv/bin/python for the remaining commands.

## Sign in and invite teammates

Open [Swagger UI](http://127.0.0.1:8000/docs) and choose **Try it out** under
`POST /auth/register`. Send only these fields, replacing the example password
with a unique passphrase of 15 to 256 characters.

```json
{
  "email": "owner@example.com",
  "password": "replace with a unique passphrase",
  "organization": "Demo Shop"
}
```

1. Use `POST /auth/login` with just the same email and password.
2. Copy the `access_token` value into **Authorize**. Swagger adds the Bearer prefix.
   Tokens expire after 30 minutes. Sign in again to get a fresh one.
3. Call `GET /auth/me` to verify your role and organization ID.
4. As admin, call `POST /organizations/invites` with `{"role":"agent"}`, `{"role":"viewer"}` or
   `{"role":"reviewer"}`. Share the code privately. Anyone holding it can use it
   once within one hour. The teammate registers with their own email, password
   and `invite` instead of `organization`.

Each account belongs to one organization. Emails are unique across accounts.
Registering with the same organization name creates an independent organization.
The server looks up the account's current role and organization on every request.

| Role | View tickets | Create and edit | Delete | Invite |
| --- | --- | --- | --- | --- |
| Admin | Yes | Yes | Yes | Yes |
| Agent | Yes | Yes | No | No |
| Viewer | Yes | No | No | No |
| Reviewer | Yes | No | No | No |

Knowledge permissions are separate. Admins and agents ingest drafts. Reviewers
approve sources and resolve escalations. All roles can ask questions.

Missing or invalid tokens return 401. Disallowed actions return 403. A ticket
outside the caller's organization is unavailable and returns 404 for authorized
operations. Health and readiness checks remain public.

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

See [the contribution guide](CONTRIBUTING.md). Next priorities are account recovery, schema migrations, private deployment controls and larger retrieval evaluations.

## License

[Apache License 2.0](LICENSE)
