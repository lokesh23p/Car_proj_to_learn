"""Initialize Apache AGE knowledge graphs for AutoDiag.

Idempotent — safe to run multiple times (all operations use MERGE).

What this script does:

1. Connects to PostgreSQL with autocommit and runs ``schema.sql``:
   - ``CREATE EXTENSION IF NOT EXISTS age``
   - Creates the three graphs if they do not exist
2. Opens an AsyncAGEClient pool and runs the seeders:
   - ``semantic_seeder`` — DTC and Component nodes + CAUSED_BY/PART_OF edges
   - ``procedural_seeder`` — DiagnosticSkill and SkillVersion nodes
3. Creates property indexes on the label tables (requires label tables to
   already exist, which is why this runs post-seed).
4. Prints a stats table.

Usage::

    # default connection (reads env vars)
    python -m backend.scripts.init_knowledge_graph

    # explicit DSN
    POSTGRES_HOST=localhost POSTGRES_PASSWORD=autodiag_pw \\
        python -m backend.scripts.init_knowledge_graph
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

import psycopg

from backend.knowledge_graph.age_client import AGEClientError, AsyncAGEClient
from backend.knowledge_graph.seeders import procedural_seeder, semantic_seeder

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s  %(name)s  %(message)s",
)
logger = logging.getLogger("autodiag.scripts.init_knowledge_graph")


def _build_dsn() -> str:
    """Build a PostgreSQL DSN from environment variables.

    Returns:
        DSN string for psycopg.

    Raises:
        SystemExit: If required variables are missing.
    """
    host = os.getenv("POSTGRES_HOST", "localhost")
    port = os.getenv("POSTGRES_PORT", "5432")
    user = os.getenv("POSTGRES_USER", "autodiag")
    password = os.getenv("POSTGRES_PASSWORD", "autodiag_pw")
    db = os.getenv("POSTGRES_DB", "autodiag")
    if not password:
        logger.error("POSTGRES_PASSWORD is not set")
        sys.exit(1)
    return f"postgresql://{user}:{password}@{host}:{port}/{db}"


def _schema_sql_path() -> Path:
    """Resolve the schema.sql path relative to this script's location."""
    return Path(__file__).resolve().parent.parent / "knowledge_graph" / "schema.sql"


async def _run_schema_ddl(dsn: str) -> None:
    """Execute schema.sql against PostgreSQL with autocommit=True.

    Args:
        dsn: PostgreSQL connection string.

    Raises:
        SystemExit: On connection or SQL errors.
    """
    schema_path = _schema_sql_path()
    if not schema_path.is_file():
        logger.error("schema.sql not found at %s", schema_path)
        sys.exit(1)

    sql = schema_path.read_text(encoding="utf-8")
    logger.info("Running schema DDL from %s", schema_path.name)
    try:
        conn = await psycopg.AsyncConnection.connect(dsn, autocommit=True)
        try:
            # Execute each statement; skip comment-only blocks (no executable tokens)
            for statement in _split_sql(sql):
                executable_lines = [
                    ln for ln in statement.splitlines()
                    if ln.strip() and not ln.strip().startswith("--")
                ]
                if executable_lines:
                    await conn.execute(statement)
        finally:
            await conn.close()
    except psycopg.Error as exc:
        logger.error("Schema DDL failed: %s", exc)
        sys.exit(1)
    logger.info("Schema DDL complete — AGE extension and graphs created")


def _split_sql(sql: str) -> list[str]:
    """Split a SQL file into individual statements, handling dollar-quoted blocks.

    Uses character-by-character scanning so ``$$;`` (closing tag immediately
    followed by semicolon on the same line) is correctly detected.

    Args:
        sql: Full SQL file contents.

    Returns:
        List of individual SQL statements (stripped, non-empty).
    """
    statements: list[str] = []
    current: list[str] = []
    in_dollar_quote = False
    i = 0
    n = len(sql)

    while i < n:
        ch = sql[i]
        if not in_dollar_quote:
            if sql[i : i + 2] == "$$":
                # Opening dollar-quote tag
                in_dollar_quote = True
                current.append("$$")
                i += 2
            elif ch == ";":
                current.append(";")
                stmt = "".join(current).strip()
                if stmt:
                    statements.append(stmt)
                current = []
                i += 1
            else:
                current.append(ch)
                i += 1
        else:
            if sql[i : i + 2] == "$$":
                # Closing dollar-quote tag
                in_dollar_quote = False
                current.append("$$")
                i += 2
            else:
                current.append(ch)
                i += 1

    tail = "".join(current).strip()
    if tail:
        statements.append(tail)
    return statements


async def _create_indexes(dsn: str) -> list[str]:
    """Create property indexes on AGE label tables (runs post-seed).

    Label tables only exist after the first node of that label is upserted,
    so this must run after the seeders.

    Args:
        dsn: PostgreSQL connection string.

    Returns:
        List of index names that were created or already existed.
    """
    indexes = [
        (
            "idx_dtc_code",
            'autodiag_semantic."DTC"',
            "(properties->>'code')",
        ),
        (
            "idx_component_part_uid",
            'autodiag_semantic."Component"',
            "(properties->>'part_uid')",
        ),
        (
            "idx_decision_trace_session",
            'autodiag_episodic."DecisionTrace"',
            "(properties->>'session_id')",
        ),
    ]
    created: list[str] = []
    try:
        conn = await psycopg.AsyncConnection.connect(dsn, autocommit=True)
        try:
            for idx_name, table, expr in indexes:
                # Skip if the label table doesn't exist yet (e.g. episodic is empty)
                table_exists = await _table_exists(conn, table)
                if not table_exists:
                    logger.info("Skipping index %s — label table not yet created", idx_name)
                    continue
                await conn.execute(
                    f"CREATE INDEX IF NOT EXISTS {idx_name} ON {table} ({expr});"
                )
                created.append(idx_name)
                logger.info("Index ready: %s", idx_name)
        finally:
            await conn.close()
    except psycopg.Error as exc:
        logger.warning("Index creation failed (non-fatal): %s", exc)
    return created


async def _table_exists(conn: psycopg.AsyncConnection, qualified_table: str) -> bool:
    """Return True if the schema-qualified table exists in PostgreSQL.

    Args:
        conn: Open psycopg connection.
        qualified_table: Schema-qualified table, e.g. ``autodiag_semantic."DTC"``.

    Returns:
        True if the table exists.
    """
    # Parse schema and table name from the qualified identifier
    parts = qualified_table.replace('"', "").split(".")
    schema = parts[0] if len(parts) == 2 else "public"
    table = parts[1] if len(parts) == 2 else parts[0]
    row = await (
        await conn.execute(
            """
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = %s AND table_name = %s
            LIMIT 1
            """,
            (schema, table),
        )
    ).fetchone()
    return row is not None


def _print_stats(
    semantic_stats: dict,
    procedural_stats: dict,
    indexes: list[str],
) -> None:
    """Print the initialization summary table.

    Args:
        semantic_stats: Stats returned by :func:`semantic_seeder.run`.
        procedural_stats: Stats returned by :func:`procedural_seeder.run`.
        indexes: List of index names created.
    """
    sep = "─" * 48
    print(f"\nKnowledge Graph Initialization Complete")
    print(sep)
    print("Graph: autodiag_semantic")
    print(f"  DTC nodes:          {semantic_stats.get('dtc_nodes', '?')}")
    print(f"  Component nodes:    {semantic_stats.get('component_nodes', '?')}")
    print(f"  CAUSED_BY edges:    {semantic_stats.get('caused_by_edges', '?')}")
    vehicles = semantic_stats.get("vehicles_processed", [])
    print(f"  Vehicles:           {', '.join(vehicles) or '(none)'}")
    print()
    print("Graph: autodiag_procedural")
    print(f"  DiagnosticSkills:   {procedural_stats.get('skills_seeded', '?')}")
    print(f"  SkillVersions:      {procedural_stats.get('versions_seeded', '?')}")
    print()
    print("Graph: autodiag_episodic")
    print("  (empty — populated at runtime by agents)")
    print()
    if indexes:
        print(f"Indexes created:     {', '.join(indexes)}")
    else:
        print("Indexes:             (none created — label tables may be empty)")
    print(sep)


async def main() -> None:
    """Entry point: orchestrate full knowledge graph initialization."""
    dsn = _build_dsn()
    logger.info("Connecting to PostgreSQL: %s", dsn.replace(dsn.split(":")[2].split("@")[0], "***"))

    # Phase 1: DDL — CREATE EXTENSION + graphs (autocommit connection)
    await _run_schema_ddl(dsn)

    # Phase 2: Seed data via AsyncAGEClient pool
    client = AsyncAGEClient(dsn=dsn)
    try:
        await client.open()
        semantic_stats = await semantic_seeder.run(client)
        procedural_stats = await procedural_seeder.run(client)
    except AGEClientError as exc:
        logger.error("Seeding failed: %s", exc)
        sys.exit(1)
    finally:
        await client.close()

    # Phase 3: Create indexes (autocommit, post-seed so label tables exist)
    indexes = await _create_indexes(dsn)

    # Summary
    _print_stats(semantic_stats, procedural_stats, indexes)


if __name__ == "__main__":
    asyncio.run(main())
