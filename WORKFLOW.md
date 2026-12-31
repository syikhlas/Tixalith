# Northstar Labs · internal IT walkthrough

Northstar Labs is fictional. Its employees need VPN access, and two internal
guides occasionally disagree. The goal is to answer from an approved version
or give a reviewer the evidence needed to resolve the question.

## Run the demo

Follow the [Compose setup](README.md) first. On a disposable instance run

```sh
docker compose exec -T api python - < demo.py
```

PowerShell users can run `Get-Content -Raw demo.py | docker compose exec -T api python -`.
The script creates two organizations, four accounts, documents, cases and audit
events. It prints retrieval decisions and asserts expected results. It leaves its
synthetic data in the volume. Repeated runs within one minute may hit throttling.

## Try the workflow in Swagger

Use [the API docs](http://127.0.0.1:8000/docs). Create an admin following the
README. Have the admin invite a reviewer and a viewer. Register each with a
different email and sign in. Change the bearer token in Authorize when switching
accounts. Use GET /auth/me to check the active identity.

### 1. Publish a runbook

As admin or agent, send POST /documents with the following JSON.

```json
{
  "document": "network-guide",
  "title": "Remote access",
  "topic": "vpn-access",
  "category": "it",
  "questions": ["How do I request VPN access?"],
  "body": "Request VPN access in Service Desk under Network. Your manager must approve it."
}
```

Ingest plain text, up to 32,000 characters per version. Blank lines separate
paragraphs. Use one topic per document. Put the complete approved answer in
paragraph one. Only list exact questions it answers. Omit questions to require
review. Reusing the document slug creates an immutable new draft.

The reviewer checks GET /documents and calls POST /documents/{version_id}/approve
using the returned id. Only the latest draft is eligible. Approval supersedes the
previous published version. POST /documents/{version_id}/withdraw removes an
approved version from retrieval. Drafting a change alone leaves the published
answer intact.

### 2. Ask as an employee

Send POST /ask with `{"category":"it","question":"How do I request VPN access?"}`.
The case has an ID, status, reason, confidence score and citations. An answered
case includes the source slug, title, version ID, version number, paragraph and
exact quote. Repeat to check X-Cache. A new case and audit event are recorded
even on a cache hit. GET /cases/{case_id} is limited to the requester and
reviewers in that organization.

Change the wording to `VPN access request manager?` for a review case. No draft
or raw evidence is sent to the employee while waiting.

| Category | Example | Routing |
| --- | --- | --- |
| support | Troubleshoot a product sign-in | Approved exact FAQ or review |
| it | Request a VPN account | Approved exact FAQ or review |
| onboarding | Find the first-day checklist | Review |
| policy | Find the equipment policy | Review |
| security | Report a missing device | Review |
| legal, compliance | Find the log retention policy | Restricted source pool and review |

Use the right category explicitly. A conservative English keyword check also
routes some sensitive questions to compliance. This is a heuristic and cannot
identify every legal issue. Do not publish legal material as IT FAQs.

### 3. Resolve an escalation

Only the dedicated reviewer role can list GET /reviews, publish documents or
submit POST /reviews/{case_id}. The admin issues reviewer invitations. Treat
each code as a privileged credential and deliver it privately. A reviewer cannot
decide their own request. The queue includes evidence, any model draft and a
stale flag. Select a cited version from the case and send

```json
{
  "action": "approve",
  "version_id": "replace-with-a-cited-version-id",
  "rationale": "Checked the current network runbook."
}
```

The default response releases just the selected paragraph. For an eligible
technical draft, check every claim against its source and add `"use_draft": true`
only when correct. Restricted cases only use approved legal or compliance
paragraphs. Reviewers cannot introduce an uncited answer. If no reliable source
exists, reject with a rationale, publish a corrected document and ask again.
Approving an outdated case returns 409. Repeating a completed decision also
returns 409. The admin and reviewer can inspect GET /audit. These application
events are stored in the same database, without a tamper-proof external archive.

## Retrieval and confidence

The retriever splits approved documents into paragraphs and ranks them by
inverse-frequency-weighted coverage of the query terms. It returns the best
passage per document. Confidence is a coverage score from 0 to 1, not a
probability. The minimum is 0.75 and two meaningful query terms. Even a high
score requires review unless the question matches a curated support or IT FAQ
after case, whitespace and trailing punctuation normalization. Automatic replies
quote the approved paragraph verbatim. A competing passage on the same topic
or another high-scoring guide triggers possible conflict. This rule can overflag
complementary material and is not semantic contradiction detection.

This baseline scans a small approved corpus per cache miss. Run
`python -m unittest discover -s tests -v` for the 10-query, five-document
top-1 fixture, missing answers, cross-tenant checks and a simulated model call.
Use a separate company-specific evaluation set before extending the FAQ list.

The [hybrid overlay](STAGING.md) adds semantic scoring. The preceding lexical
rules describe the default setup. Optional OpenAI drafts require explicit
provider selection and a server-side key.

## Optional local generation

For an internal Ollama service with a model already installed, set
`TIXALITH_OLLAMA_URL` to the trusted service origin reachable from the API
container and `TIXALITH_OLLAMA_MODEL` to its installed model name in .env.
Recreate the API with `docker compose up -d --force-recreate api`. Inside a
container localhost denotes that container. Keep the model endpoint private.

An eligible non-exact IT or support question sends its text and retrieved
passage to the configured service for a structured answer and citation number.
The draft is visible only in the review queue. Invalid output, an unavailable
model or no configuration leaves the evidence for manual review. The demo
prints whether a draft was produced. The automated tests simulate the model
response and do not measure its factual quality. No model runs for restricted
cases, missing evidence, low scores or possible conflicts.

## Cache and operations

Compose runs Redis on the internal network without a published port. Outside
Compose set TIXALITH_REDIS_URL to enable it. Ticket reads expire after 60 seconds.
Writes rotate an organization revision in the database transaction. Knowledge
retrieval expires after 120 seconds and is scoped by organization, publication
snapshot, category and question digest. A publication change makes earlier
cases stale across that organization. Old cache entries expire naturally.
Use X-Cache to distinguish MISS, HIT and BYPASS. Treat Redis as sensitive
because it contains ticket text and approved excerpts.

If Redis fails at runtime the API falls back to database reads and per-process
rate limits. Compose waits for a healthy Redis instance on initial startup.
Registration allows 10 attempts and login allows 20 attempts per client IP per
60-second window. A 429 response includes Retry-After. Verify reverse proxy
handling and add perimeter controls before any external rollout.
