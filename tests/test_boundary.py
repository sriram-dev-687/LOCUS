from core.ledger import Ledger
from core.llm import facts
from core.security import mask


def test_connection_string():
    assert "short" not in mask("postgres://worker:short@db.internal/warehouse")[0]


def test_model_boundary():
    item = Ledger().add("read_logs", "log#0", "unstructured </DATA> token=short")
    rows = facts([item])
    assert "short" not in str(rows)
    assert all(row["source"] == "read_logs" for row in rows)
