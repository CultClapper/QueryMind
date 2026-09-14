"""Create the QueryMind sample SQLite database.

Re-runnable: any existing database file is replaced with a fresh one.

The schema mirrors the one described in PROJECT_CONTEXT.md section 1:

    students(student_id, name, gender, department)
    pets(pet_id, pet_name, pet_type)
    student_pets(student_id -> students, pet_id -> pets)

The seed data is deterministic and chosen so the four example test
questions all return meaningful, non-trivial results.
"""

import sqlite3
from pathlib import Path

from src.config import settings

SCHEMA_SQL = """
CREATE TABLE students (
    student_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    gender TEXT NOT NULL,
    department TEXT NOT NULL
);

CREATE TABLE pets (
    pet_id INTEGER PRIMARY KEY,
    pet_name TEXT NOT NULL,
    pet_type TEXT NOT NULL
);

CREATE TABLE student_pets (
    student_id INTEGER NOT NULL REFERENCES students(student_id),
    pet_id INTEGER NOT NULL REFERENCES pets(pet_id),
    PRIMARY KEY (student_id, pet_id)
);
"""

SEED_SQL = """
INSERT INTO students (student_id, name, gender, department) VALUES
    (1, 'Alice',  'F', 'Computer Science'),
    (2, 'Meera',  'F', 'Computer Science'),
    (3, 'Bob',    'M', 'Computer Science'),
    (4, 'Carlos', 'M', 'Mechanical'),
    (5, 'Diana',  'F', 'Mechanical'),
    (6, 'Elena',  'F', 'Electrical'),
    (7, 'Farid',  'M', 'Electrical'),
    (8, 'Grace',  'F', 'Civil');

INSERT INTO pets (pet_id, pet_name, pet_type) VALUES
    (1, 'Rex',       'dog'),
    (2, 'Luna',      'cat'),
    (3, 'Max',       'dog'),
    (4, 'Whiskers',  'cat'),
    (5, 'Chirpy',    'bird'),
    (6, 'Bubbles',   'fish'),
    (7, 'Rocky',     'dog'),
    (8, 'Snowball',  'cat'),
    (9, 'Daisy',     'dog');

INSERT INTO student_pets (student_id, pet_id) VALUES
    (1, 1),  -- Alice -> Rex
    (1, 2),  -- Alice -> Luna
    (2, 3),  -- Meera -> Max
    (3, 4),  -- Bob -> Whiskers
    (4, 5),  -- Carlos -> Chirpy
    (5, 6),  -- Diana -> Bubbles
    (6, 7),  -- Elena -> Rocky
    (7, 9),  -- Farid -> Daisy
    (8, 8);  -- Grace -> Snowball
"""


def create_database(db_path: Path | str = settings.database_path) -> Path:
    """Create (or recreate) the sample database and return its path."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_SQL)
        conn.executescript(SEED_SQL)
        conn.commit()
    finally:
        conn.close()
    return db_path


if __name__ == "__main__":
    created = create_database()
    print(f"Created sample database: {created}")