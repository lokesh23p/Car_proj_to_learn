"""Async Apache AGE client for AutoDiag knowledge graphs.

Wraps psycopg3 AsyncConnectionPool with:
- Automatic ``LOAD 'age'`` and search_path on every connection.
- Custom agtype decoder so Cypher return values become Python types.
- Convenience methods for Cypher execution, node/edge upserts, and stats.

Usage::

    client = AsyncAGEClient(dsn="postgresql://autodiag:pw@localhost/autodiag")
    await client.open()
    rows = await client.execute_cypher(
        "autodiag_semantic",
        "MATCH (d:DTC {code: $code}) RETURN d.description AS desc",
        params={"code": "P0301"},
        columns=["desc"],
    )
    await client.close()
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import psycopg
import psycopg.adapt
from psycopg.rows import dict_row
from psycopg.types import TypeInfo
from psycopg_pool import AsyncConnectionPool

logger = logging.getLogger("autodiag.knowledge_graph.age_client")

# Strips AGE type annotations appended to JSON values, e.g. "P0301"::text → "P0301"
_AGTYPE_SUFFIX_RE = re.compile(
    r'::(vertex|edge|path|text|integer|float8?|bool|numeric)\b'
)


class AGEClientError(RuntimeError):
    """Raised when an AGE operation fails in a way callers should handle."""


class _AgtypeLoader(psycopg.adapt.Loader):
    """Decode AGE agtype values into native Python objects.

    AGE encodes scalars as ``"value"::text``, ``0.5::float8``, and vertices
    as ``{...}::vertex``.  Strip the suffix and parse as JSON.
    """

    def load(self, data: bytes) -> Any:  # noqa: D102
        s = _AGTYPE_SUFFIX_RE.sub("", data.decode())
        try:
            return json.loads(s)
        except json.JSONDecodeError:
            return s


async def _register_agtype(conn: psycopg.AsyncConnection) -> None:
    """Register the agtype OID loader on *conn* so results decode automatically."""
    # Use the unqualified name — search_path already includes ag_catalog at this point.
    info = await TypeInfo.fetch(conn, "agtype")
    if info is not None:
        conn.adapters.register_loader(info.oid, _AgtypeLoader)
        conn.adapters.register_loader(info.array_oid, _AgtypeLoader)


async def _configure_conn(conn: psycopg.AsyncConnection) -> None:
    """Pool configure callback: arm every new connection for AGE Cypher."""
    await conn.execute("LOAD 'age';")
    await conn.execute("SET search_path = ag_catalog, '$user', public;")
    await _register_agtype(conn)


class AsyncAGEClient:
    """Async Apache AGE client backed by a psycopg3 connection pool.

    Args:
        dsn: PostgreSQL DSN string, e.g.
             ``"postgresql://autodiag:pw@localhost:5432/autodiag"``.
        min_size: Minimum pool connections kept open.
        max_size: Maximum pool connections.
    """

    def __init__(
        self,
        dsn: str,
        *,
        min_size: int = 2,
        max_size: int = 10,
    ) -> None:
        self._dsn = dsn
        self._min_size = min_size
        self._max_size = max_size
        self._pool: AsyncConnectionPool | None = None

    # ── lifecycle ──────────────────────────────────────────────────────────────

    async def open(self) -> None:
        """Open the connection pool.  Must be called before any other method."""
        self._pool = AsyncConnectionPool(
            conninfo=self._dsn,
            min_size=self._min_size,
            max_size=self._max_size,
            configure=_configure_conn,
            kwargs={"row_factory": dict_row},
            open=False,
        )
        await self._pool.open()
        logger.info("AGE pool opened (min=%d max=%d)", self._min_size, self._max_size)

    async def close(self) -> None:
        """Close the connection pool gracefully."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
            logger.info("AGE pool closed")

    def _require_pool(self) -> AsyncConnectionPool:
        if self._pool is None:
            raise AGEClientError("AsyncAGEClient.open() has not been called")
        return self._pool

    # ── core query ─────────────────────────────────────────────────────────────

    async def execute_cypher(
        self,
        graph: str,
        query: str,
        params: dict[str, Any] | None = None,
        columns: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Execute a parameterised Cypher query and return rows as dicts.

        Args:
            graph: Graph name, e.g. ``"autodiag_semantic"``.  Must be a trusted
                   internal constant — never user-supplied input.
            query: Cypher query string (dollar-quoted by this method).
            params: Dict of Cypher parameters referenced as ``$key`` in the query.
            columns: Column names matching the RETURN clause, e.g.
                     ``["part_uid", "weight"]``.  When *None*, the method executes
                     a void query (MERGE/SET with no RETURN) and returns ``[]``.

        Returns:
            List of row dicts keyed by *columns*.

        Raises:
            AGEClientError: On connection or query failure.
        """
        if columns is None:
            # Void query — execute for side-effects, no rows expected.
            await self._exec_void(graph, query, params)
            return []

        col_spec = ", ".join(f"{c} agtype" for c in columns)
        sql = f"SELECT * FROM cypher(%s, %s, %s) AS ({col_spec});"
        try:
            pool = self._require_pool()
            async with pool.connection() as conn:
                cur = await conn.execute(
                    sql,
                    (graph, query, json.dumps(params or {})),
                )
                rows = await cur.fetchall()
                return [dict(row) for row in rows]
        except psycopg.Error as exc:
            raise AGEClientError(f"Cypher query failed on graph '{graph}': {exc}") from exc

    async def _exec_void(
        self,
        graph: str,
        query: str,
        params: dict[str, Any] | None,
    ) -> None:
        """Execute a Cypher statement that returns no columns (MERGE, SET, etc.)."""
        # AGE requires at least one column in the AS clause even for void queries.
        # We use a dummy RETURN and ignore the result.
        augmented = query.rstrip().rstrip(";")
        if "RETURN" not in augmented.upper():
            augmented += "\n RETURN 1"
        sql = "SELECT * FROM cypher(%s, %s, %s) AS (_dummy agtype);"
        try:
            pool = self._require_pool()
            async with pool.connection() as conn:
                await conn.execute(
                    sql,
                    (graph, augmented, json.dumps(params or {})),
                )
        except psycopg.Error as exc:
            raise AGEClientError(f"Cypher void exec failed on graph '{graph}': {exc}") from exc

    # ── convenience upserts ────────────────────────────────────────────────────

    async def upsert_node(
        self,
        graph: str,
        label: str,
        match_props: dict[str, Any],
        set_props: dict[str, Any] | None = None,
    ) -> None:
        """MERGE a node by *match_props*, then SET any *set_props*.

        Args:
            graph: Target graph name.
            label: Node label, e.g. ``"DTC"``.
            match_props: Properties used for the MERGE key (identity).
            set_props: Additional properties to set/update on match or create.
        """
        match_inline = ", ".join(f"{k}: ${k}" for k in match_props)
        cypher = f"MERGE (n:{label} {{{match_inline}}})"
        all_params: dict[str, Any] = dict(match_props)
        if set_props:
            set_clauses = ", ".join(f"n.{k} = $set_{k}" for k in set_props)
            cypher += f"\nSET {set_clauses}"
            for k, v in set_props.items():
                all_params[f"set_{k}"] = v
        await self._exec_void(graph, cypher, all_params)

    async def upsert_edge(
        self,
        graph: str,
        from_label: str,
        from_match: dict[str, Any],
        to_label: str,
        to_match: dict[str, Any],
        rel_type: str,
        props: dict[str, Any] | None = None,
    ) -> None:
        """MERGE an edge between two nodes identified by their match properties.

        Args:
            graph: Target graph name.
            from_label: Label of the source node.
            from_match: Properties to MATCH the source node.
            to_label: Label of the target node.
            to_match: Properties to MATCH the target node.
            rel_type: Relationship type, e.g. ``"CAUSED_BY"``.
            props: Properties to SET on the relationship after MERGE.
        """
        from_filter = ", ".join(f"{k}: $from_{k}" for k in from_match)
        to_filter = ", ".join(f"{k}: $to_{k}" for k in to_match)
        cypher = (
            f"MATCH (a:{from_label} {{{from_filter}}})\n"
            f"MATCH (b:{to_label} {{{to_filter}}})\n"
            f"MERGE (a)-[r:{rel_type}]->(b)"
        )
        all_params: dict[str, Any] = {}
        for k, v in from_match.items():
            all_params[f"from_{k}"] = v
        for k, v in to_match.items():
            all_params[f"to_{k}"] = v
        if props:
            set_clauses = ", ".join(f"r.{k} = $rel_{k}" for k in props)
            cypher += f"\nSET {set_clauses}"
            for k, v in props.items():
                all_params[f"rel_{k}"] = v
        await self._exec_void(graph, cypher, all_params)

    # ── stats ──────────────────────────────────────────────────────────────────

    async def get_graph_stats(self, graph: str) -> dict[str, int]:
        """Return node and edge counts for *graph*.

        Args:
            graph: Graph name to query.

        Returns:
            Dict with keys ``"nodes"`` and ``"edges"``.
        """
        try:
            pool = self._require_pool()
            async with pool.connection() as conn:
                rows = await (
                    await conn.execute(
                        """
                        SELECT l.kind,
                               COALESCE(
                                 (SELECT reltuples::bigint
                                  FROM pg_class
                                  WHERE oid = l.relation),
                                 0
                               ) AS approx_count
                        FROM ag_catalog.ag_label l
                        JOIN ag_catalog.ag_graph g ON g.oid = l.graph
                        WHERE g.name = %s
                          AND l.name <> '_ag_label_vertex'
                          AND l.name <> '_ag_label_edge'
                        """,
                        (graph,),
                    )
                ).fetchall()
        except psycopg.Error as exc:
            raise AGEClientError(f"get_graph_stats failed for '{graph}': {exc}") from exc

        nodes = sum(int(r["approx_count"]) for r in rows if r["kind"] == "v")
        edges = sum(int(r["approx_count"]) for r in rows if r["kind"] == "e")
        return {"nodes": nodes, "edges": edges}

    async def count_label(self, graph: str, label: str) -> int:
        """Return the exact node count for a specific label via Cypher COUNT.

        Args:
            graph: Graph name.
            label: Node label, e.g. ``"DTC"``.

        Returns:
            Exact node count.
        """
        rows = await self.execute_cypher(
            graph,
            f"MATCH (n:{label}) RETURN count(n) AS n",
            columns=["n"],
        )
        return int(rows[0]["n"]) if rows else 0

    async def count_edge_type(self, graph: str, rel_type: str) -> int:
        """Return the exact edge count for a specific relationship type.

        Args:
            graph: Graph name.
            rel_type: Relationship type, e.g. ``"CAUSED_BY"``.

        Returns:
            Exact edge count.
        """
        rows = await self.execute_cypher(
            graph,
            f"MATCH ()-[r:{rel_type}]->() RETURN count(r) AS n",
            columns=["n"],
        )
        return int(rows[0]["n"]) if rows else 0

    # ── context manager support ────────────────────────────────────────────────

    async def __aenter__(self) -> "AsyncAGEClient":
        await self.open()
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.close()
