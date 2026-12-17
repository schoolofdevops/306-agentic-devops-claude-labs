from pathlib import Path
from src.migrate import discover, pending, REQUIRED_SCHEMA


def test_discover_orders_by_number(tmp_path: Path):
    for name in ["002_add_note.sql", "001_create.sql", "010_later.sql", "README.md"]:
        (tmp_path / name).write_text("-- sql")
    assert [m.version for m in discover(tmp_path)] == [1, 2, 10]


def test_pending_skips_applied(tmp_path: Path):
    for name in ["001_a.sql", "002_b.sql", "003_c.sql"]:
        (tmp_path / name).write_text("-- sql")
    assert [m.version for m in pending(discover(tmp_path), applied={1, 2})] == [3]


def test_repository_migrations_reach_required_schema():
    repo_migrations = Path(__file__).resolve().parents[1] / "migrations"
    versions = [m.version for m in discover(repo_migrations)]
    assert versions and max(versions) == REQUIRED_SCHEMA
