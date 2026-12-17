"""Apply the SQL files in migrations/ in order, once each.

Run before the service starts:  python -m src.migrate
The service reports not ready until the schema reaches REQUIRED_SCHEMA.
"""
import asyncio
import logging
import re
from dataclasses import dataclass
from pathlib import Path

import asyncpg

from src.config import Settings

REQUIRED_SCHEMA = 2
MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"
logger = logging.getLogger("orders-api.migrate")


@dataclass(frozen=True)
class Migration:
    version: int
    path: Path


def discover(directory: Path) -> list[Migration]:
    found = []
    for path in directory.glob("*.sql"):
        match = re.match(r"^(\d+)_", path.name)
        if match:
            found.append(Migration(int(match.group(1)), path))
    return sorted(found, key=lambda m: m.version)


def pending(migrations: list[Migration], applied: set[int]) -> list[Migration]:
    return [m for m in migrations if m.version not in applied]


def asyncpg_dsn(database_url: str) -> str:
    return database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def migrate(database_url: str | None = None) -> int:
    conn = await asyncpg.connect(asyncpg_dsn(database_url or Settings().database_url))
    try:
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version INTEGER PRIMARY KEY, applied_at TIMESTAMP NOT NULL DEFAULT now())"
        )
        applied = {r["version"] for r in await conn.fetch("SELECT version FROM schema_migrations")}
        todo = pending(discover(MIGRATIONS_DIR), applied)
        for m in todo:
            async with conn.transaction():
                await conn.execute(m.path.read_text())
                await conn.execute("INSERT INTO schema_migrations (version) VALUES ($1)", m.version)
            logger.info("applied migration %s", m.path.name)
        return len(todo)
    finally:
        await conn.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    count = asyncio.run(migrate())
    print(f"applied {count} migration(s)")
