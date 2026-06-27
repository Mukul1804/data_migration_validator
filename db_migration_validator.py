import argparse
import csv
import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


try:
    import psycopg
except ImportError:
    psycopg = None


SUPPORTED_DIALECTS = {"sqlite", "postgres"}


@dataclass(frozen=True)
class TableConfig:
    name: str
    key_columns: Tuple[str, ...]
    compare_columns: Optional[Tuple[str, ...]] = None
    source_name: Optional[str] = None
    target_name: Optional[str] = None


@dataclass
class TableReport:
    table: str
    source_count: int
    target_count: int
    matched_rows: int
    missing_in_target: List[Dict[str, Any]]
    extra_in_target: List[Dict[str, Any]]
    mismatched_rows: List[Dict[str, Any]]

    @property
    def status(self) -> str:
        return "PASS" if not (
            self.missing_in_target or self.extra_in_target or self.mismatched_rows
        ) else "FAIL"


class DatabaseClient:
    def __init__(self, dialect: str, connection: str):
        if dialect not in SUPPORTED_DIALECTS:
            raise ValueError(f"Unsupported dialect '{dialect}'. Use: {', '.join(sorted(SUPPORTED_DIALECTS))}")
        self.dialect = dialect
        self.connection = connection
        self._conn = None

    def __enter__(self):
        if self.dialect == "sqlite":
            self._conn = sqlite3.connect(self.connection)
            self._conn.row_factory = sqlite3.Row
        elif self.dialect == "postgres":
            if psycopg is None:
                raise RuntimeError("PostgreSQL validation requires psycopg. Install with: pip install psycopg[binary]")
            self._conn = psycopg.connect(self.connection)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._conn is not None:
            self._conn.close()

    def quote_identifier(self, identifier: str) -> str:
        return '"' + identifier.replace('"', '""') + '"'

    def fetch_rows(self, table: str, columns: Sequence[str]) -> List[Dict[str, Any]]:
        if self._conn is None:
            raise RuntimeError("Database connection has not been opened")
        quoted_columns = ", ".join(self.quote_identifier(column) for column in columns)
        query = f"SELECT {quoted_columns} FROM {self.quote_identifier(table)}"
        cursor = self._conn.execute(query)
        rows = cursor.fetchall()
        if self.dialect == "sqlite":
            return [dict(row) for row in rows]
        return [dict(zip(columns, row)) for row in rows]

    def count_rows(self, table: str) -> int:
        if self._conn is None:
            raise RuntimeError("Database connection has not been opened")
        query = f"SELECT COUNT(*) FROM {self.quote_identifier(table)}"
        cursor = self._conn.execute(query)
        return int(cursor.fetchone()[0])

    def table_columns(self, table: str) -> List[str]:
        if self._conn is None:
            raise RuntimeError("Database connection has not been opened")
        if self.dialect == "sqlite":
            cursor = self._conn.execute(f"PRAGMA table_info({self.quote_identifier(table)})")
            return [row["name"] for row in cursor.fetchall()]
        cursor = self._conn.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = current_schema() AND table_name = %s
            ORDER BY ordinal_position
            """,
            (table,),
        )
        return [row[0] for row in cursor.fetchall()]


def normalize_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return value.hex()
    return value


def row_key(row: Dict[str, Any], key_columns: Sequence[str]) -> Tuple[Any, ...]:
    return tuple(normalize_value(row[column]) for column in key_columns)


def row_digest(row: Dict[str, Any], columns: Sequence[str]) -> str:
    payload = json.dumps(
        {column: normalize_value(row.get(column)) for column in columns},
        sort_keys=True,
        default=str,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate_table(source: DatabaseClient, target: DatabaseClient, config: TableConfig) -> TableReport:
    source_table = config.source_name or config.name
    target_table = config.target_name or config.name
    source_columns = source.table_columns(source_table)
    target_columns = target.table_columns(target_table)

    compare_columns = list(config.compare_columns or tuple(
        column for column in source_columns if column in target_columns
    ))
    missing_keys = [column for column in config.key_columns if column not in compare_columns]
    if missing_keys:
        compare_columns = list(config.key_columns) + [column for column in compare_columns if column not in config.key_columns]

    for column in config.key_columns:
        if column not in source_columns:
            raise ValueError(f"Key column '{column}' does not exist in source table '{source_table}'")
        if column not in target_columns:
            raise ValueError(f"Key column '{column}' does not exist in target table '{target_table}'")

    if not compare_columns:
        raise ValueError(f"No comparable columns found for table '{config.name}'")

    source_rows = source.fetch_rows(source_table, compare_columns)
    target_rows = target.fetch_rows(target_table, compare_columns)
    source_by_key = {row_key(row, config.key_columns): row for row in source_rows}
    target_by_key = {row_key(row, config.key_columns): row for row in target_rows}

    missing_keys_set = source_by_key.keys() - target_by_key.keys()
    extra_keys_set = target_by_key.keys() - source_by_key.keys()
    shared_keys = source_by_key.keys() & target_by_key.keys()

    mismatched_rows = []
    for key in sorted(shared_keys):
        source_row = source_by_key[key]
        target_row = target_by_key[key]
        if row_digest(source_row, compare_columns) == row_digest(target_row, compare_columns):
            continue
        differences = {
            column: {
                "source": normalize_value(source_row.get(column)),
                "target": normalize_value(target_row.get(column)),
            }
            for column in compare_columns
            if normalize_value(source_row.get(column)) != normalize_value(target_row.get(column))
        }
        mismatched_rows.append({"key": key_to_dict(config.key_columns, key), "differences": differences})

    matched_rows = len(shared_keys) - len(mismatched_rows)
    return TableReport(
        table=config.name,
        source_count=source.count_rows(source_table),
        target_count=target.count_rows(target_table),
        matched_rows=matched_rows,
        missing_in_target=[source_by_key[key] for key in sorted(missing_keys_set)],
        extra_in_target=[target_by_key[key] for key in sorted(extra_keys_set)],
        mismatched_rows=mismatched_rows,
    )


def key_to_dict(columns: Sequence[str], values: Sequence[Any]) -> Dict[str, Any]:
    return {column: normalize_value(value) for column, value in zip(columns, values)}


def load_config(path: Path) -> List[TableConfig]:
    data = json.loads(path.read_text(encoding="utf-8"))
    tables = data.get("tables", [])
    if not tables:
        raise ValueError("Config must define at least one table")
    return [
        TableConfig(
            name=table["name"],
            source_name=table.get("source_name"),
            target_name=table.get("target_name"),
            key_columns=tuple(table["key_columns"]),
            compare_columns=tuple(table["compare_columns"]) if table.get("compare_columns") else None,
        )
        for table in tables
    ]


def write_json_report(path: Path, reports: Sequence[TableReport]) -> None:
    payload = {
        "summary": {
            "status": "PASS" if all(report.status == "PASS" for report in reports) else "FAIL",
            "tables_checked": len(reports),
            "tables_failed": sum(1 for report in reports if report.status == "FAIL"),
        },
        "tables": [
            {
                "table": report.table,
                "status": report.status,
                "source_count": report.source_count,
                "target_count": report.target_count,
                "matched_rows": report.matched_rows,
                "missing_in_target": report.missing_in_target,
                "extra_in_target": report.extra_in_target,
                "mismatched_rows": report.mismatched_rows,
            }
            for report in reports
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


def write_csv_report(path: Path, reports: Sequence[TableReport]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["table", "issue_type", "key", "details"],
        )
        writer.writeheader()
        for report in reports:
            for row in report.missing_in_target:
                writer.writerow({"table": report.table, "issue_type": "missing_in_target", "key": "", "details": json.dumps(row, default=str)})
            for row in report.extra_in_target:
                writer.writerow({"table": report.table, "issue_type": "extra_in_target", "key": "", "details": json.dumps(row, default=str)})
            for row in report.mismatched_rows:
                writer.writerow({"table": report.table, "issue_type": "mismatched_row", "key": json.dumps(row["key"], default=str), "details": json.dumps(row["differences"], default=str)})


def print_summary(reports: Sequence[TableReport]) -> None:
    print("Migration validation summary")
    print("=" * 30)
    for report in reports:
        print(
            f"{report.table}: {report.status} | "
            f"source={report.source_count} target={report.target_count} matched={report.matched_rows} "
            f"missing={len(report.missing_in_target)} extra={len(report.extra_in_target)} "
            f"mismatched={len(report.mismatched_rows)}"
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compare source and target databases after migration.")
    parser.add_argument("--source-dialect", required=True, choices=sorted(SUPPORTED_DIALECTS))
    parser.add_argument("--source-conn", required=True, help="SQLite file path or PostgreSQL connection string")
    parser.add_argument("--target-dialect", required=True, choices=sorted(SUPPORTED_DIALECTS))
    parser.add_argument("--target-conn", required=True, help="SQLite file path or PostgreSQL connection string")
    parser.add_argument("--config", required=True, type=Path, help="JSON config listing tables and key columns")
    parser.add_argument("--json-report", type=Path, default=Path("reports/migration_report.json"))
    parser.add_argument("--csv-report", type=Path, default=Path("reports/migration_report.csv"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    configs = load_config(args.config)
    with DatabaseClient(args.source_dialect, args.source_conn) as source:
        with DatabaseClient(args.target_dialect, args.target_conn) as target:
            reports = [validate_table(source, target, config) for config in configs]

    write_json_report(args.json_report, reports)
    write_csv_report(args.csv_report, reports)
    print_summary(reports)
    return 0 if all(report.status == "PASS" for report in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
