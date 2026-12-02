from __future__ import annotations

import os
import sqlite3
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jotcake import db


class DefaultPathTests(unittest.TestCase):
    def test_jotcake_db_overrides_everything(self):
        with patch.dict(
            os.environ,
            {
                "JOTCAKE_DB": "~/custom-notes.sqlite3",
                "XDG_DATA_HOME": "/data",
                "HOME": "/home/tester",
            },
            clear=True,
        ):
            self.assertEqual(
                db.default_db_path(),
                Path("/home/tester/custom-notes.sqlite3"),
            )

    def test_xdg_data_home_is_used(self):
        with patch.dict(
            os.environ,
            {"XDG_DATA_HOME": "/data", "HOME": "/home/tester"},
            clear=True,
        ):
            self.assertEqual(
                db.default_db_path(),
                Path("/data/jotcake/jotcake.sqlite3"),
            )

    def test_home_fallback_is_used(self):
        with patch.dict(os.environ, {"HOME": "/home/tester"}, clear=True):
            self.assertEqual(
                db.default_db_path(),
                Path("/home/tester/.local/share/jotcake/jotcake.sqlite3"),
            )

    def test_empty_override_is_ignored(self):
        with patch.dict(
            os.environ,
            {"JOTCAKE_DB": "", "XDG_DATA_HOME": "/data"},
            clear=True,
        ):
            self.assertEqual(
                db.default_db_path(),
                Path("/data/jotcake/jotcake.sqlite3"),
            )


class EscapeLikeTests(unittest.TestCase):
    def test_metacharacters_are_escaped(self):
        self.assertEqual(
            db.escape_like("100%_\\done"),
            "100\\%\\_\\\\done",
        )

    def test_plain_text_is_unchanged(self):
        self.assertEqual(db.escape_like("plain text"), "plain text")


class SchemaTests(unittest.TestCase):
    def test_init_db_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "jotcake.sqlite3"

            db.init_db(path)
            db.init_db(path)

            connection = db.connect(path)
            try:
                columns = [
                    row["name"]
                    for row in connection.execute("PRAGMA table_info(entries)")
                ]
                count = connection.execute(
                    "SELECT COUNT(*) AS count FROM entries"
                ).fetchone()["count"]
            finally:
                connection.close()

            self.assertEqual(
                columns,
                [
                    "id",
                    "kind",
                    "title",
                    "tags",
                    "source_url",
                    "source_text",
                    "notes",
                    "created_at",
                    "updated_at",
                ],
            )
            self.assertEqual(count, 0)

    def test_schema_rejects_unknown_kind(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "jotcake.sqlite3"
            db.init_db(path)
            connection = db.connect(path)
            try:
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        """
                        INSERT INTO entries
                            (kind, title, source_text, created_at, updated_at)
                        VALUES ('podcast', 'Title', 'Text', 'now', 'now')
                        """
                    )
            finally:
                connection.close()

    @unittest.skipUnless(os.name == "posix", "POSIX file modes are required")
    def test_new_database_is_owner_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private" / "jotcake.sqlite3"

            db.init_db(path)

            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)


if __name__ == "__main__":
    unittest.main()
