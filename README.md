# Database Migration Validation Tool

Python CLI utility for validating database migrations by comparing source and target tables.

## Features

- Row count validation
- Missing and extra record detection
- Column-level mismatch reporting
- JSON-based table configuration
- JSON and CSV report output
- SQLite demo support
- Optional PostgreSQL connectivity

## Quick Start

Create demo databases:

```powershell
python demo_sqlite.py
```

Run validation:

```powershell
python .\db_migration_validator.py `
  --source-dialect sqlite `
  --source-conn .\demo_source.db `
  --target-dialect sqlite `
  --target-conn .\demo_target.db `
  --config .\config.example.json
```

Report files:

- `reports/migration_report.json`
- `reports/migration_report.csv`

## Configuration

Example config:

```json
{
  "tables": [
    {
      "name": "customers",
      "key_columns": ["id"],
      "compare_columns": ["id", "name", "email", "balance"]
    }
  ]
}
```

For renamed tables:

```json
{
  "name": "customers",
  "source_name": "src_customers",
  "target_name": "customers",
  "key_columns": ["id"]
}
```

If `compare_columns` is not provided, shared columns are compared.

## PostgreSQL

Install the PostgreSQL driver:

```powershell
pip install "psycopg[binary]"
```

Example:

```powershell
python .\db_migration_validator.py `
  --source-dialect sqlite `
  --source-conn .\demo_source.db `
  --target-dialect postgres `
  --target-conn "postgresql://user:password@localhost:5432/mydb" `
  --config .\config.example.json
```
