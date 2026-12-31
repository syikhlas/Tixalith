# Private staging and model configuration

Use a disposable environment and synthetic guides. The dashboard is served
by FastAPI at the same origin, with no external scripts or browser API keys.
It keeps the login token in memory, so reloading signs you out.

## Choose one database configuration

Use the default Compose file for an existing installation or to run without
a model. The optional overlay below starts a separate database volume with
PostgreSQL 16 and pgvector. It does not copy tickets, users or policy history.
Never replace the data directory of a running instance. Use a verified backup
and a tested logical restore for any real data migration.

For a fresh hybrid environment, configure a trusted, reachable Ollama service
with an embedding model already installed. Put its URL and exact installed tag
in TIXALITH_OLLAMA_URL and TIXALITH_EMBED_MODEL in .env. The database role
must be able to create the vector extension and tables on first start. Use an
isolated project name and stop any other service listening on port 8000 first.

```sh
docker compose -p tix-hybrid -f compose.yaml -f compose.hybrid.yaml up --build --wait
docker compose -p tix-hybrid -f compose.yaml -f compose.hybrid.yaml ps
```

Repeat the same project and file flags for exec, logs and down. No model
weights are downloaded by Tixalith. The initial search embeds eligible approved
paragraphs in batches and stores their vectors by organization, model tag,
version and paragraph. Pin the tag and use a new tag when changing weights.
Only approved versions in the selected category participate. A model outage
falls back to lexical search. Retrieved results can remain cached for 120
seconds. Superseded vectors stay in storage until an operator purges them.

Cosine similarity of at least 0.55 can boost a lexical score using 65% semantic
similarity and 35% lexical coverage. Semantic matches alone never authorize
automatic answers. A reviewer can inspect the similarity in citation metadata
via the API. This exact search scans eligible vectors and targets small pilots.
CI exercises real PostgreSQL vector operations with deterministic vectors.
Measure paraphrase retrieval on a held-out set with your actual model.

## Reviewer drafts

Default generation uses Ollama only when TIXALITH_OLLAMA_URL and
TIXALITH_OLLAMA_MODEL are both configured. Set TIXALITH_DRAFT_PROVIDER=off
to disable generation. Keep the Ollama service on a private network.

For an explicitly approved external pilot, set TIXALITH_DRAFT_PROVIDER=openai,
TIXALITH_OPENAI_MODEL to a Responses API model supporting structured outputs,
and OPENAI_API_KEY through a secret manager or a protected, untracked .env.
This sends eligible IT and support questions and extracts to OpenAI and can
incur charges. Leave the key unset for local-only use. The request sets
store=false. Review your organization's data and retention requirements first.
Legal and compliance categories bypass embedding and generation. Category
detection is heuristic, so do not rely on it to protect mislabeled data.

Recreate the API after configuration changes. Run the synthetic demo and check
the reviewer draft indicator. Confirm the referenced paragraph supports every
claim before approving any generated text. Test failures, timeouts and changes
to approved versions before considering a wider rollout.

## Private AWS rehearsal

1. Use an existing approved private Linux test host with Docker Compose v2,
   encrypted storage, controlled outbound access and an administrative tunnel.
   Keep inbound ports 8000, 5432 and 6379 closed. No public load balancer is needed.
2. Clone the repository at a reviewed commit. Set restrictive file permissions
   with `umask 077`, copy .env.example to .env and generate separate random
   database and signing secrets. Never commit .env or print its contents.
3. Start the selected Compose configuration. From the host check
   `curl -fsS http://127.0.0.1:8000/ready`. Run the README smoke test and the
   WORKFLOW.md demo. Inspect service logs for failures.
4. Forward local port 8000 through your approved host tunnel and open
   http://127.0.0.1:8000. Try an admin and reviewer in separate browser tabs.
   Verify that another organization cannot see the evidence or cases.
5. Record the commit and test results. Stop with `docker compose down` using
   the same project options. Retain volumes for rollback. Rebuild from the
   prior commit and restore a tested backup if a migration is incompatible.

This is a staging runbook. It provisions no resources. Before handling real
company data add controlled enrollment, account revocation, hardened upload
isolation, monitored backups, retention policies and a security review.
