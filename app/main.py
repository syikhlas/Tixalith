"""Tixalith ticket API for local evaluation with synthetic data."""
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Column, Integer, MetaData, Table, Text, URL, create_engine, select
from sqlalchemy.exc import SQLAlchemyError


class TicketInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    subject: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=5000)
    status: Literal["open", "in_progress", "closed"] = "open"


class Ticket(TicketInput):
    id: int


metadata = MetaData()
tickets = Table(
    "tickets", metadata,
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

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            engine.dispose()

    api = FastAPI(title="Tixalith", version="0.1.0", lifespan=lifespan)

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
    def create(ticket: TicketInput) -> Ticket:
        with engine.begin() as conn:
            return one(conn.execute(tickets.insert().values(**ticket.model_dump()).returning(tickets)))

    @api.get("/tickets")
    def list_tickets(limit: int = Query(25, ge=1, le=100),
                     offset: int = Query(0, ge=0)) -> list[Ticket]:
        query = select(tickets).order_by(tickets.c.id.desc()).limit(limit).offset(offset)
        with engine.connect() as conn:
            return [Ticket(**row) for row in conn.execute(query).mappings()]

    @api.get("/tickets/{ticket_id}")
    def get(ticket_id: int) -> Ticket:
        with engine.connect() as conn:
            return one(conn.execute(select(tickets).where(tickets.c.id == ticket_id)))

    @api.put("/tickets/{ticket_id}")
    def replace(ticket_id: int, ticket: TicketInput) -> Ticket:
        query = tickets.update().where(tickets.c.id == ticket_id).values(**ticket.model_dump())
        with engine.begin() as conn:
            return one(conn.execute(query.returning(tickets)))

    @api.delete("/tickets/{ticket_id}", status_code=204)
    def delete(ticket_id: int) -> Response:
        with engine.begin() as conn:
            if not conn.execute(tickets.delete().where(tickets.c.id == ticket_id)).rowcount:
                raise HTTPException(404, "Ticket not found")
        return Response(status_code=204)

    return api
