"""只读盘点画布的数据库结构与迁移证据。"""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg2
from psycopg2.extensions import connection as PgConnection

DEFAULT_ENV_FILE = Path("applications/hidata_backend/hidata_canvas_backend/.env")

DEVELOPMENT_QUERIES = {
    "schemas": """
        SELECT nspname
        FROM pg_namespace
        WHERE nspname NOT LIKE 'pg_%'
          AND nspname <> 'information_schema'
        ORDER BY nspname
    """,
    "domain_tables": """
        SELECT n.nspname, c.relname, GREATEST(c.reltuples::bigint, 0)
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p')
          AND n.nspname = 'hidata_canvas'
        ORDER BY n.nspname, c.relname
    """,
    "canvas_rows": """
        SELECT count(*)
        FROM hidata_canvas.canvases
    """,
}

PRODUCTION_QUERIES = {
    "canvas_snapshot_identity": """
        SELECT
            count(DISTINCT snapshot.showcase_project_id) AS projects,
            count(*) AS snapshots,
            count(*) FILTER (
                WHERE showcase.source_project_key
                    = snapshot.snapshot_payload->'project'->>'id'
            ) AS source_key_matches
        FROM public.showcase_project_snapshots AS snapshot
        JOIN public.showcase_projects AS showcase
          ON showcase.id = snapshot.showcase_project_id
        WHERE showcase.project_type = 'canvas'
    """,
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE)
    parser.add_argument("--development-db", default="app")
    parser.add_argument("--production-db", help="optional legacy public-schema database for snapshot checks")
    return parser.parse_args()


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


@contextmanager
def readonly_connection(
    env: dict[str, str],
    database: str,
) -> Iterator[PgConnection]:
    connection = psycopg2.connect(
        dbname=database,
        user=env.get("DATABASE_USER"),
        password=env.get("DATABASE_PASSWORD"),
        host=env.get("DATABASE_HOST"),
        port=int(env.get("DATABASE_PORT", "5432")),
        connect_timeout=5,
        options=("-c default_transaction_read_only=on -c statement_timeout=15000"),
    )
    connection.set_session(readonly=True, autocommit=False)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


def render_value(value: Any) -> str:
    return "NULL" if value is None else str(value)


def run_queries(
    env: dict[str, str],
    database: str,
    queries: dict[str, str],
) -> None:
    print(f"=== {database} ===")
    with (
        readonly_connection(env, database) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute("SHOW transaction_read_only")
        readonly = cursor.fetchone()
        if readonly != ("on",):
            raise RuntimeError(f"数据库 {database} 未处于只读事务")
        print("transaction_read_only=on")

        for label, query in queries.items():
            print(f"--- {label} ---")
            cursor.execute(query)
            for row in cursor.fetchall():
                print("\t".join(render_value(value) for value in row))


def main() -> int:
    args = parse_args()
    env = load_env(args.env_file)
    run_queries(env, args.development_db, DEVELOPMENT_QUERIES)
    if args.production_db:
        run_queries(env, args.production_db, PRODUCTION_QUERIES)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
