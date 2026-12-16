"""Shared pytest fixtures for the QueryMind test suite."""

import sqlite3

import pytest

from create_db import create_database
from src.schema import extract_schema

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

CREATE TABLE log_entries (
    id INTEGER PRIMARY KEY,
    message TEXT NOT NULL
);

CREATE TABLE empty_table (
    id INTEGER PRIMARY KEY,
    label TEXT
);
"""

SEED_SQL = """
INSERT INTO students (student_id, name, gender, department) VALUES
    (1, 'Alice',  'F', 'Computer Science'),
    (2, 'Meera',  'F', 'Computer Science'),
    (3, 'Bob',    'M', 'Computer Science'),
    (4, 'Carlos', 'M', 'Mechanical'),
    (5, 'Diana',  'F', 'Mechanical');

INSERT INTO pets (pet_id, pet_name, pet_type) VALUES
    (1, 'Rex',      'dog'),
    (2, 'Luna',     'cat'),
    (3, 'Max',      'dog');

INSERT INTO student_pets (student_id, pet_id) VALUES
    (1, 1),
    (2, 3),
    (3, 2);

INSERT INTO log_entries (id, message) VALUES
    (1, 'm1'),  (2, 'm2'),  (3, 'm3'),  (4, 'm4'),  (5, 'm5'),
    (6, 'm6'),  (7, 'm7'),  (8, 'm8'),  (9, 'm9'),  (10, 'm10'),
    (11, 'm11'), (12, 'm12'), (13, 'm13'), (14, 'm14'), (15, 'm15'),
    (16, 'm16'), (17, 'm17'), (18, 'm18'), (19, 'm19'), (20, 'm20'),
    (21, 'm21'), (22, 'm22'), (23, 'm23'), (24, 'm24'), (25, 'm25');
"""


@pytest.fixture
def db_path(tmp_path):
    """A temporary SQLite database with a known schema and seed data."""
    path = tmp_path / "test.db"
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.executescript(SEED_SQL)
        conn.commit()
    finally:
        conn.close()
    return path


@pytest.fixture
def db_schema(db_path):
    """The extracted DatabaseSchema for the fixture database."""
    return extract_schema(db_path)

@pytest.fixture
def regression_db_path(tmp_path):
    """The original demo database, generated independently of app settings."""
    return create_database(tmp_path / "sample.db")
