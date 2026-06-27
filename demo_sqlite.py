import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "demo_source.db"
TARGET = ROOT / "demo_target.db"


def reset_database(path: Path) -> sqlite3.Connection:
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE customers (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          email TEXT NOT NULL,
          balance REAL NOT NULL
        );

        CREATE TABLE orders (
          id INTEGER PRIMARY KEY,
          customer_id INTEGER NOT NULL,
          amount REAL NOT NULL,
          status TEXT NOT NULL
        );
        """
    )
    return conn


def main() -> None:
    source = reset_database(SOURCE)
    target = reset_database(TARGET)

    source.executemany(
        "INSERT INTO customers VALUES (?, ?, ?, ?)",
        [
            (1, "Asha Rao", "asha@example.com", 120.50),
            (2, "Ben Carter", "ben@example.com", 88.00),
            (3, "Chloe Kim", "chloe@example.com", 42.25),
        ],
    )
    target.executemany(
        "INSERT INTO customers VALUES (?, ?, ?, ?)",
        [
            (1, "Asha Rao", "asha@example.com", 120.50),
            (2, "Ben Carter", "ben.changed@example.com", 88.00),
            (4, "Dev Singh", "dev@example.com", 19.99),
        ],
    )

    source.executemany(
        "INSERT INTO orders VALUES (?, ?, ?, ?)",
        [
            (100, 1, 250.00, "paid"),
            (101, 2, 90.00, "pending"),
        ],
    )
    target.executemany(
        "INSERT INTO orders VALUES (?, ?, ?, ?)",
        [
            (100, 1, 250.00, "paid"),
            (101, 2, 90.00, "pending"),
        ],
    )

    source.commit()
    target.commit()
    source.close()
    target.close()
    print(f"Created {SOURCE.name} and {TARGET.name}")


if __name__ == "__main__":
    main()
