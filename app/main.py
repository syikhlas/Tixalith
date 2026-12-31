"""Tixalith ticket API for local evaluation with synthetic data."""
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from sqlalchemy import Column, ForeignKey, Integer, Table, Text, URL, create_engine, select
from sqlalchemy.exc import SQLAlchemyError

from .auth import Member, install_auth, metadata
from .cache import TicketCache, invalidate, revisions
from .knowledge import install_knowledge
from .semantic import setup
from fastapi.staticfiles import StaticFiles


class TicketInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    subject: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=5000)
    status: Literal["open", "in_progress", "closed"] = "open"


class Ticket(TicketInput):
    id: int


tickets = Table(
    "org_tickets", metadata,
    Column("org_id", ForeignKey("organizations.id"), nullable=False, index=True),
    Column("id", Integer, primary_key=True),
    Column("subject", Text, nullable=False),
    Column("description", Text, nullable=False),
    Column("status", Text, nullable=False),
    sqlite_autoincrement=True,
)


def database_url(database: str | None) -> URL:
    # An explicit SQLite path keeps unit tests isolated from the configured server.
    if database is None:
        backend = os.getenv("TIXALITH_DB", "sqlite")
        if backend == "postgres":
            # libpq reads PGHOST, PGUSER, PGPASSWORD, PGPORT and PGDATABASE.
            return URL.create("postgresql+psycopg", query={"connect_timeout": "5"})
        if backend != "sqlite":
            raise ValueError("TIXALITH_DB must be sqlite or postgres")
        database = "tixalith.db"
        if not Path(database).exists() and Path("resolveai.db").is_file():
            database = "resolveai.db"
    return URL.create("sqlite", database=database)


def create_app(database: str | None = None) -> FastAPI:
    engine = create_engine(database_url(database), pool_pre_ping=True)
    metadata.create_all(engine)
    setup(engine)
    cache = TicketCache()
    item = TypeAdapter(Ticket)
    page = TypeAdapter(list[Ticket])

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            cache.close()
            engine.dispose()

    api = FastAPI(title="Tixalith", version="0.4.0", lifespan=lifespan)
    current, require = install_auth(api, engine, cache, revisions)
    install_knowledge(api, engine, cache, current, require)
    write = require("admin", "agent")
    admin = require("admin")
    fields = (tickets.c.id, tickets.c.subject, tickets.c.description, tickets.c.status)

    def scoped(member, ticket_id):
        return (tickets.c.org_id == member.org_id) & (tickets.c.id == ticket_id)


    def one(result):
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Ticket not found")
        return Ticket(**row)

    @api.get("/health")
    def health():
        return {"status": "ok"}

    @api.get("/ready")
    def ready():
        try:
            with engine.connect() as conn:
                conn.execute(select(tickets.c.id).limit(1))
        except SQLAlchemyError:
            raise HTTPException(503, "Database unavailable") from None
        return {"status": "ready"}

    @api.post("/tickets", status_code=201)
    def create(ticket: TicketInput, member: Member = Depends(write)) -> Ticket:
        with engine.begin() as conn:
            query = tickets.insert().values(org_id=member.org_id, **ticket.model_dump())
            result = one(conn.execute(query.returning(*fields)))
            invalidate(conn, member.org_id)
            return result

    @api.get("/tickets")
    def list_tickets(response: Response, member: Member = Depends(current),
                     limit: int = Query(25, ge=1, le=100),
                     offset: int = Query(0, ge=0)) -> list[Ticket]:
        def load():
            query = (select(*fields).where(tickets.c.org_id == member.org_id)
                     .order_by(tickets.c.id.desc()).limit(limit).offset(offset))
            with engine.connect() as conn:
                return [Ticket(**row) for row in conn.execute(query).mappings()]

        return cache.read(member, f"page:{limit}:{offset}", response, page, load)

    @api.get("/tickets/{ticket_id}")
    def get(ticket_id: int, response: Response, member: Member = Depends(current)) -> Ticket:
        def load():
            with engine.connect() as conn:
                return one(conn.execute(select(*fields).where(scoped(member, ticket_id))))

        return cache.read(member, f"item:{ticket_id}", response, item, load)

    @api.put("/tickets/{ticket_id}")
    def replace(ticket_id: int, ticket: TicketInput, member: Member = Depends(write)) -> Ticket:
        query = tickets.update().where(scoped(member, ticket_id)).values(**ticket.model_dump())
        with engine.begin() as conn:
            result = one(conn.execute(query.returning(*fields)))
            invalidate(conn, member.org_id)
            return result

    @api.delete("/tickets/{ticket_id}", status_code=204)
    def delete(ticket_id: int, member: Member = Depends(admin)) -> Response:
        with engine.begin() as conn:
            if not conn.execute(tickets.delete().where(scoped(member, ticket_id))).rowcount:
                raise HTTPException(404, "Ticket not found")
            invalidate(conn, member.org_id)
        return Response(status_code=204)

    assets = Path(__file__).with_name("static")
    if (assets / "index.html").is_file():
        api.mount("/", StaticFiles(directory=assets, html=True), name="dashboard")
    return api
