"""Organization-scoped publication, retrieval, review and audit trail."""
import hashlib
import time
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Depends, HTTPException, Query, Response, Form, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, Column, ForeignKey, Integer, Table, Text, UniqueConstraint, func, select
from sqlalchemy.exc import IntegrityError

from . import semantic
from .imports import extract
from .auth import Member, metadata, organizations
from .retrieval import RISK, generate_draft, rank, supported

Category = Literal["support", "it", "onboarding", "policy", "security", "legal", "compliance"]
RESTRICTED = {"legal", "compliance"}


def key_columns():
    return (Column("id", Text, primary_key=True),
            Column("org_id", ForeignKey("organizations.id"), nullable=False, index=True))


documents = Table(
    "knowledge_versions", metadata, *key_columns(),
    Column("document", Text, nullable=False), Column("version", Integer, nullable=False),
    Column("author", Text, nullable=False), Column("status", Text, nullable=False),
    Column("title", Text, nullable=False), Column("topic", Text, nullable=False),
    Column("category", Text, nullable=False), Column("questions", JSON, nullable=False),
    Column("body", Text, nullable=False),
    UniqueConstraint("org_id", "document", "version"),
)
cases = Table(
    "knowledge_cases", metadata, *key_columns(),
    Column("requester", Text, nullable=False), Column("category", Text, nullable=False),
    Column("question", Text, nullable=False), Column("status", Text, nullable=False),
    Column("reason", Text, nullable=False), Column("confidence", Text, nullable=False),
    Column("snapshot", Text, nullable=False), Column("citations", JSON, nullable=False),
    Column("answer", Text), Column("reviewer", Text), Column("draft", JSON),
    Column("created", Integer, nullable=False),
)
events = Table(
    "knowledge_audit", metadata, *key_columns(),
    Column("actor", Text, nullable=False), Column("action", Text, nullable=False),
    Column("target", Text, nullable=False), Column("created", Integer, nullable=False),
    Column("details", JSON, nullable=False),
)


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Document(Input):
    document: str = Field(pattern=r"^[a-z0-9-]{1,80}$")
    topic: str = Field(pattern=r"^[a-z0-9-]{1,80}$")
    title: str = Field(min_length=2, max_length=160)
    category: Category
    body: str = Field(min_length=5, max_length=32000)
    questions: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(default_factory=list, max_length=10)


class Question(Input):
    category: Category = "it"
    question: str = Field(min_length=3, max_length=1000)


class Decision(Input):
    action: Literal["approve", "reject"]
    version_id: str | None = None
    use_draft: bool = False
    rationale: str = Field(min_length=5, max_length=500)


def audit(conn, member, action, target, **details):
    conn.execute(events.insert().values(id=str(uuid4()), org_id=member.org_id,
                 actor=member.id, action=action, target=target, created=int(time.time()), details=details))


def lock_org(conn, org):
    conn.execute(select(organizations.c.id).where(organizations.c.id == org).with_for_update())


def snapshot(conn, org):
    ids = conn.scalars(select(documents.c.id).where(
        documents.c.org_id == org, documents.c.status == "approved").order_by(documents.c.id)).all()
    # A withdrawal must not revive cases from a previously identical source set.
    generation = conn.scalar(select(func.count()).select_from(documents).where(
        documents.c.org_id == org, documents.c.status != "draft"))
    return hashlib.sha256(f"{generation}:{'|'.join(ids)}".encode()).hexdigest(), ids


def find(conn, table, member, key):
    row = conn.execute(select(table).where(table.c.org_id == member.org_id,
                                           table.c.id == key)).mappings().first()
    if not row:
        raise HTTPException(404, "Record not found")
    return row


def public_case(row, latest):
    result = {k: row[k] for k in ("id", "category", "status", "reason", "confidence", "answer")}
    result["confidence"] = float(result["confidence"])
    if row["snapshot"] != latest:
        result.update(status="stale", reason="sources_changed", answer=None)
    result["citations"] = row["citations"] if result["status"] == "answered" else []
    return result


def install_knowledge(api, engine, cache, current, require):
    editor = require("agent", "admin")
    reviewer = require("reviewer")
    staff = require("agent", "admin", "reviewer")

    @api.post("/documents", status_code=201)
    def ingest(data: Document, member: Member = Depends(editor)):
        body = data.body.replace("\r\n", "\n")
        values = data.model_dump()
        values.update(body=body, id=str(uuid4()), org_id=member.org_id,
                      author=member.id, status="draft")
        try:
            with engine.begin() as conn:
                lock_org(conn, member.org_id)
                last = conn.scalar(select(func.max(documents.c.version)).where(
                    documents.c.org_id == member.org_id, documents.c.document == data.document))
                values["version"] = (last or 0) + 1
                conn.execute(documents.insert().values(**values))
                audit(conn, member, "ingested", values["id"], version=values["version"])
        except IntegrityError:
            raise HTTPException(409, "Concurrent version change. Retry.") from None
        return values

    @api.post("/documents/upload", status_code=201)
    def upload(file: UploadFile, document: str = Form(...), title: str = Form(...),
               topic: str = Form(...), category: Category = Form(...),
               questions: str = Form(""), member: Member = Depends(editor)):
        body = extract(file)
        try:
            data = Document(document=document, topic=topic, title=title, category=category,
                            body=body, questions=[q for q in questions.splitlines() if q.strip()])
        except ValueError:
            raise HTTPException(422, "Check the document slug, topic, title and FAQ lengths") from None
        return ingest(data, member)

    @api.get("/cases")
    def my_cases(member: Member = Depends(current)):
        with engine.connect() as conn:
            stamp, _ = snapshot(conn, member.org_id)
            rows = conn.execute(select(cases).where(cases.c.org_id == member.org_id,
                cases.c.requester == member.id).order_by(cases.c.created.desc(), cases.c.id).limit(50))
            return [dict(public_case(row, stamp), question=row["question"], created=row["created"])
                    for row in rows.mappings()]

    @api.get("/documents")
    def versions(member: Member = Depends(staff), limit: int = Query(50, ge=1, le=100),
                 offset: int = Query(0, ge=0)):
        with engine.connect() as conn:
            query = select(documents).where(documents.c.org_id == member.org_id).order_by(
                documents.c.document, documents.c.version.desc()).limit(limit).offset(offset)
            return [dict(r) for r in conn.execute(query).mappings()]

    @api.post("/documents/{version_id}/{action}")
    def publish(version_id: str, action: Literal["approve", "withdraw"],
                member: Member = Depends(reviewer)):
        with engine.begin() as conn:
            lock_org(conn, member.org_id)
            row = find(conn, documents, member, version_id)
            same = (documents.c.org_id == member.org_id) & (documents.c.document == row["document"])
            if action == "approve":
                if row["author"] == member.id:
                    raise HTTPException(403, "A separate reviewer is required")
                latest = conn.scalar(select(func.max(documents.c.version)).where(same))
                if row["status"] != "draft" or row["version"] != latest:
                    raise HTTPException(409, "Only the latest draft can be approved")
                conn.execute(documents.update().where(same, documents.c.status == "approved")
                             .values(status="superseded"))
                status = "approved"
            else:
                if row["status"] != "approved":
                    raise HTTPException(409, "Only published versions can be withdrawn")
                status = "withdrawn"
            conn.execute(documents.update().where(same, documents.c.id == version_id).values(status=status))
            audit(conn, member, status, version_id, document=row["document"], version=row["version"])
            return {"id": version_id, "status": status}

    @api.post("/ask", status_code=201)
    def ask(data: Question, response: Response, member: Member = Depends(current)):
        org = member.org_id
        category = data.category
        if category not in RESTRICTED and RISK.search(data.question):
            category = "compliance"
        categories = sorted(RESTRICTED) if category in RESTRICTED else [category]
        with engine.begin() as conn:
            stamp, ids = snapshot(conn, org)

            def load():
                rows = conn.execute(select(documents).where(
                    documents.c.org_id == org, documents.c.id.in_(ids),
                    documents.c.category.in_(categories), documents.c.status == "approved")).all()
                scores = {} if category in RESTRICTED else semantic.search(conn, org, rows, data.question)
                return rank(data.question, category, rows, scores)

            result = cache.evidence(org, stamp + ":rank2:" + semantic.model(), category, data.question, response, load)
        auto = result.reason == "approved_match"
        draft = None
        if (category in ("it", "support") and result.reason == "review_required"
                and not any(RISK.search(c.quote) for c in result.citations)):
            draft = generate_draft(data.question, result.citations)
        row = dict(id=str(uuid4()), org_id=org, requester=member.id, category=category,
                   question=data.question, snapshot=stamp, confidence=str(result.confidence),
                   reason=result.reason, created=int(time.time()), draft=draft,
                   status="answered" if auto else "pending",
                   answer=result.citations[0].quote if auto else None,
                   citations=[c.model_dump() for c in result.citations])
        with engine.begin() as conn:
            lock_org(conn, org)
            if snapshot(conn, org)[0] != stamp:
                raise HTTPException(409, "Sources changed. Submit the question again.")
            conn.execute(cases.insert().values(**row))
            audit(conn, member, row["status"], row["id"], reason=result.reason,
                  confidence=result.confidence, sources=[c.version_id for c in result.citations])
        return public_case(row, stamp)

    @api.get("/cases/{case_id}")
    def case_status(case_id: str, member: Member = Depends(current)):
        with engine.connect() as conn:
            row = find(conn, cases, member, case_id)
            if member.id != row["requester"] and member.role != "reviewer":
                raise HTTPException(404, "Record not found")
            return public_case(row, snapshot(conn, member.org_id)[0])

    @api.get("/reviews/metrics")
    def metrics(member: Member = Depends(reviewer)):
        # Aggregate in SQL across the whole organization, including older pages.
        status, reason, reviewer_id = cases.c.status, cases.c.reason, cases.c.reviewer
        reviewed = reviewer_id.is_not(None)
        query = (select(status, reason, reviewed, func.count(), func.min(cases.c.created))
                 .where(cases.c.org_id == member.org_id)
                 .group_by(status, reason, reviewed))
        totals = dict(pending=0, approved=0, rejected=0, automatic=0)
        reasons = {}
        oldest = None
        with engine.connect() as conn:
            for state, cause, human, count, first in conn.execute(query):
                if state == "pending":
                    reasons[cause] = count + reasons.get(cause, 0)
                    oldest = first if oldest is None else min(first, oldest)
                if state == "answered":
                    state = "approved" if human else "automatic"
                totals[state] += count
        return dict(**totals, reasons=reasons, oldest=oldest)

    @api.get("/reviews")
    def queue(member: Member = Depends(reviewer), limit: int = Query(25, ge=1, le=100),
              offset: int = Query(0, ge=0)):
        with engine.connect() as conn:
            stamp, _ = snapshot(conn, member.org_id)
            query = select(cases).where(cases.c.org_id == member.org_id,
                                        cases.c.status == "pending").order_by(
                                            cases.c.created, cases.c.id).limit(limit).offset(offset)
            return [dict(row, stale=row["snapshot"] != stamp) for row in conn.execute(query).mappings()]

    @api.post("/reviews/{case_id}")
    def decide(case_id: str, data: Decision, member: Member = Depends(reviewer)):
        with engine.begin() as conn:
            lock_org(conn, member.org_id)
            row = find(conn, cases, member, case_id)
            if row["requester"] == member.id:
                raise HTTPException(403, "A separate reviewer is required")
            if row["status"] != "pending":
                raise HTTPException(409, "Already reviewed")
            stamp, _ = snapshot(conn, member.org_id)
            changes = dict(status="rejected", reviewer=member.id, answer=None)
            if data.action == "approve":
                if row["snapshot"] != stamp:
                    raise HTTPException(409, "Sources changed. Ask again.")
                cite = next((c for c in row["citations"] if c["version_id"] == data.version_id), None)
                if cite is None:
                    raise HTTPException(422, "Select a retrieved approved source")
                answer = cite["quote"]
                if data.use_draft:
                    draft = row["draft"]
                    if row["category"] not in ("it", "support") or not draft or draft["version_id"] != data.version_id:
                        raise HTTPException(422, "No eligible draft")
                    if not supported(draft["text"], cite["quote"]):
                        raise HTTPException(422, "Draft differs from the approved passage")
                    answer = draft["text"]
                changes.update(answer=answer, citations=[cite], status="answered")
            changed = conn.execute(cases.update().where(cases.c.org_id == member.org_id,
                cases.c.id == case_id, cases.c.status == "pending").values(**changes))
            if changed.rowcount != 1:
                raise HTTPException(409, "Already reviewed")
            audit(conn, member, data.action, case_id, source=data.version_id,
                  rationale=data.rationale, used_draft=data.use_draft)
            return public_case(dict(row, **changes), stamp)

    @api.get("/audit")
    def history(member: Member = Depends(require("admin", "reviewer")),
                limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
        with engine.connect() as conn:
            query = select(events).where(events.c.org_id == member.org_id).order_by(
                events.c.created.desc(), events.c.id).limit(limit).offset(offset)
            return [dict(row) for row in conn.execute(query).mappings()]
