"""Optional local embedding search. Store only approved version IDs and vectors."""
import json
import logging
import math
import os
import re

import httpx
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

log = logging.getLogger(__name__)


def model():
    return os.getenv("TIXALITH_EMBED_MODEL", "").strip()


def setup(engine):
    if not model():
        return
    if engine.dialect.name != "postgresql":
        raise ValueError("Embedding search requires PostgreSQL with pgvector")
    if not os.getenv("TIXALITH_OLLAMA_URL"):
        raise ValueError("Set TIXALITH_OLLAMA_URL for local embeddings")
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        conn.execute(text("""CREATE TABLE IF NOT EXISTS knowledge_vectors (
            org_id text NOT NULL, version_id text NOT NULL, model text NOT NULL,
            paragraph integer NOT NULL, embedding vector NOT NULL,
            PRIMARY KEY(org_id, model, version_id, paragraph))"""))


def embed(inputs):
    with httpx.Client(timeout=30, trust_env=False) as client:
        url = os.environ["TIXALITH_OLLAMA_URL"].rstrip("/") + "/api/embed"
        vectors = client.post(url, json={"model": model(), "input": inputs}).raise_for_status().json()["embeddings"]
    if not isinstance(vectors, list) or len(vectors) != len(inputs):
        raise ValueError("Incomplete embedding response")
    for v in vectors:
        if not isinstance(v, list) or not v or not any(v) or not all(math.isfinite(n) for n in v):
            raise ValueError("Invalid embedding")
    return [json.dumps(v, allow_nan=False) for v in vectors]


def search(conn, org, rows, question):
    if not model() or not rows:
        return {}
    # Lazy backfill also handles documents approved before enabling semantic search.
    params = {"org": org, "model": model(), "ids": [r.id for r in rows]}
    try:
        with conn.begin_nested():
            indexed = set(conn.scalars(text("""SELECT DISTINCT version_id FROM knowledge_vectors
                WHERE org_id=:org AND model=:model AND version_id = ANY(:ids)"""), params))
            for row in rows:
                if row.id in indexed:
                    continue
                fragments = re.split(r"\n\s*\n", row.body)
                for start in range(0, len(fragments), 16):
                    values = embed([row.title + "\n" + s for s in fragments[start:start+16]])
                    conn.execute(text("""INSERT INTO knowledge_vectors
                        (org_id, version_id, model, paragraph, embedding)
                        VALUES (:org, :id, :model, :n, CAST(:v AS vector)) ON CONFLICT DO NOTHING"""),
                        [dict(org=org, id=row.id, model=model(), n=start+i, v=v)
                         for i, v in enumerate(values, 1)])
            params["q"] = embed([question])[0]
            matches = conn.execute(text("""SELECT version_id, paragraph,
                1 - (embedding <=> CAST(:q AS vector)) AS similarity
                FROM knowledge_vectors WHERE org_id=:org AND model=:model
                AND version_id = ANY(:ids)"""), params)
            return {(r.version_id, r.paragraph): float(r.similarity) for r in matches}
    except (ValueError, TypeError, KeyError, httpx.HTTPError, SQLAlchemyError):
        log.warning("Embedding search unavailable. Using lexical ranking.")
        return {}
