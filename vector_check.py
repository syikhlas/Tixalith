"""Exercise real pgvector SQL using deterministic test vectors in disposable CI."""
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import create_engine
from app import semantic
from app.main import database_url


def check():
    engine = create_engine(database_url(None))
    a, b = str(uuid4()), str(uuid4())
    row = SimpleNamespace(id=str(uuid4()), title="Expenses", body="Travel receipts")
    with patch.dict("os.environ", TIXALITH_OLLAMA_URL="http://fixture", TIXALITH_EMBED_MODEL="fixture"):
        semantic.setup(engine)
        with engine.connect() as conn, patch.object(semantic, "embed") as embed:
            embed.side_effect = [['[1,0]'], ['[1,0]'], ['[0,1]'], ['[0,1]'], ['[1,0]']]
            assert semantic.search(conn, a, [row], "expense")[(row.id, 1)] == 1
            assert semantic.search(conn, b, [row], "travel")[(row.id, 1)] == 1
            assert semantic.search(conn, a, [row], "expense")[(row.id, 1)] == 1
            assert embed.call_count == 5
            conn.rollback()
    print("pgvector indexing, reuse and tenant scoping passed")


if __name__ == "__main__":
    check()
