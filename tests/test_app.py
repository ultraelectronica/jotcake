from __future__ import annotations

import io
import os
import re
import tempfile
import time
import unittest
from pathlib import Path

from jotcake import create_app, db

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


class JotcakeAppTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db_path = Path(self.temp_dir.name) / "jotcake.sqlite3"
        self.app = self._make_app()
        self.client = self.app.test_client()

    def _make_app(self, **overrides):
        config = {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATABASE": str(self.db_path),
        }
        config.update(overrides)
        return create_app(config)

    def _csrf(self, client, path):
        response = client.get(path)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        match = CSRF_RE.search(response.get_data(as_text=True))
        self.assertIsNotNone(match, f"csrf token missing from {path}")
        return match.group(1)

    def _create(
        self,
        *,
        client=None,
        kind="meeting",
        title="Team sync",
        tags="",
        source_url="",
        source_text=None,
        filename=None,
        file_bytes=None,
        include_token=True,
    ):
        client = client or self.client
        data = {"kind": kind, "title": title, "tags": tags, "source_url": source_url}

        if filename is None:
            data["source_text"] = (
                "A short transcript." if source_text is None else source_text
            )
        else:
            data["source_file"] = (io.BytesIO(file_bytes or b""), filename)
            if source_text is not None:
                data["source_text"] = source_text

        if include_token:
            data["csrf_token"] = self._csrf(client, "/entries/new")

        return client.post("/entries", data=data, content_type="multipart/form-data")

    def _entry_id(self, response):
        self.assertEqual(response.status_code, 302, response.get_data(as_text=True))
        return int(response.headers["Location"].rstrip("/").rsplit("/", 1)[-1])

    def _save(
        self,
        entry_id,
        *,
        client=None,
        title="Team sync",
        tags="",
        source_url="",
        notes="",
        extra=None,
        token=None,
    ):
        client = client or self.client
        data = {
            "csrf_token": token or self._csrf(client, f"/entries/{entry_id}"),
            "title": title,
            "tags": tags,
            "source_url": source_url,
            "notes": notes,
        }
        if extra:
            data.update(extra)
        return client.post(f"/entries/{entry_id}", data=data)

    # Import and persistence

    def test_paste_import_persists_across_restart(self):
        source = "Transcript: we agreed to ship the beta on Friday."
        response = self._create(
            title="Weekly sync",
            tags="team, planning",
            source_text=source,
        )
        entry_id = self._entry_id(response)

        index = self.client.get("/").get_data(as_text=True)
        self.assertIn("Weekly sync", index)

        restarted_app = self._make_app(SECRET_KEY="another-secret")
        restarted = restarted_app.test_client()

        page = restarted.get(f"/entries/{entry_id}")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn(source, html)
        self.assertIn("## Decisions", html)
        self.assertIn("team", html)

        found = restarted.get(
            "/", query_string={"q": "ship the beta"}
        ).get_data(as_text=True)
        self.assertIn("Weekly sync", found)

    def test_generated_session_secret_and_csrf_survive_restart(self):
        first = self._make_app(SECRET_KEY=None)
        first_client = first.test_client()
        token = self._csrf(first_client, "/entries/new")
        cookie_name = first.config["SESSION_COOKIE_NAME"]
        session_cookie = first_client.get_cookie(cookie_name)
        self.assertIsNotNone(session_cookie)
        self.assertTrue(first.config["SECRET_KEY"])

        restarted = self._make_app(SECRET_KEY=None)
        self.assertEqual(restarted.config["SECRET_KEY"], first.config["SECRET_KEY"])
        self.assertEqual(restarted.config["SESSION_COOKIE_NAME"], cookie_name)

        restarted_client = restarted.test_client()
        restarted_client.set_cookie(cookie_name, session_cookie.value)
        response = restarted_client.post(
            "/entries",
            data={
                "csrf_token": token,
                "kind": "meeting",
                "title": "Survives restart",
                "source_text": "A note kept open across a restart.",
            },
        )

        self.assertEqual(response.status_code, 302)
        page = restarted_client.get(response.headers["Location"])
        self.assertIn("Survives restart", page.get_data(as_text=True))

    def test_session_cookie_name_is_scoped_to_the_library(self):
        other_db = Path(self.temp_dir.name) / "other-library.sqlite3"
        other = self._make_app(DATABASE=str(other_db))

        cookie_name = self.app.config["SESSION_COOKIE_NAME"]
        other_cookie_name = other.config["SESSION_COOKIE_NAME"]

        self.assertTrue(cookie_name.startswith("jotcake_session_"))
        self.assertNotEqual(cookie_name, "session")
        self.assertNotEqual(cookie_name, other_cookie_name)

    def test_upload_markdown_uses_filename_for_title(self):
        response = self._create(
            kind="reading",
            title="",
            filename="article-notes.md",
            file_bytes=b"# Article\n\nA key idea.",
        )
        entry_id = self._entry_id(response)

        page = self.client.get(f"/entries/{entry_id}").get_data(as_text=True)
        self.assertIn("<h1>article-notes</h1>", page)
        self.assertIn("A key idea.", page)
        self.assertIn("## Key takeaways", page)
        self.assertIn("Reading", page)

    def test_txt_upload_is_decoded_and_newlines_normalized(self):
        response = self._create(
            title="",
            filename="notes.txt",
            file_bytes=b"line one\r\nline two\r\n",
        )
        entry_id = self._entry_id(response)

        with self.app.app_context():
            entry = db.get_entry(db.get_db(), entry_id)

        self.assertEqual(entry["source_text"], "line one\nline two\n")

    def test_import_requires_source(self):
        response = self._create(source_text="", title="Empty entry")

        self.assertEqual(response.status_code, 400)
        self.assertIn("Paste some text", response.get_data(as_text=True))
        self.assertIn(
            "The library is empty", self.client.get("/").get_data(as_text=True)
        )

    def test_import_requires_title_when_pasting(self):
        response = self._create(title="", source_text="Some text")

        self.assertEqual(response.status_code, 400)
        self.assertIn("Give the entry a title.", response.get_data(as_text=True))

    def test_import_rejects_non_utf8_file(self):
        response = self._create(
            title="Bad file",
            filename="bad.txt",
            file_bytes=b"\xff\xfe\x00bad",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("not valid UTF-8", response.get_data(as_text=True))

    def test_import_rejects_unsupported_file_type(self):
        response = self._create(
            title="PDF",
            filename="notes.pdf",
            file_bytes=b"%PDF",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("UTF-8 .txt or .md", response.get_data(as_text=True))

    def test_import_rejects_both_paste_and_file(self):
        response = self._create(
            title="Both",
            filename="notes.txt",
            file_bytes=b"from a file",
            source_text="from the textarea",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("either pasted text or a file", response.get_data(as_text=True))

    def test_import_rejects_empty_file(self):
        response = self._create(
            title="Blank",
            filename="blank.txt",
            file_bytes=b"  \n",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("That file is empty.", response.get_data(as_text=True))

    def test_import_rejects_invalid_kind(self):
        response = self._create(kind="podcast", source_text="Some text")

        self.assertEqual(response.status_code, 400)
        self.assertIn("Choose Meeting, Lecture, or Reading.", response.get_data(as_text=True))

    def test_import_rejects_non_http_source_url(self):
        response = self._create(
            source_text="Some text",
            source_url="javascript:alert(1)",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("http:// or https://", response.get_data(as_text=True))

    def test_import_rejects_oversized_fields(self):
        cases = (
            ("title", "x" * 301, "Titles are limited to 300 characters."),
            ("tags", "x" * 501, "Tags are limited to 500 characters."),
            (
                "source_url",
                "https://example.com/" + "x" * 2000,
                "Source URLs are limited to 2000 characters.",
            ),
        )

        for field, value, message in cases:
            with self.subTest(field=field):
                response = self._create(**{field: value})
                self.assertEqual(response.status_code, 400)
                self.assertIn(message, response.get_data(as_text=True))

    def test_import_rejects_oversized_source(self):
        app = self._make_app(MAX_SOURCE_CHARS=20)
        client = app.test_client()

        response = self._create(client=client, source_text="x" * 21)

        self.assertEqual(response.status_code, 400)
        self.assertIn("too long", response.get_data(as_text=True))
        self.assertIn("20 characters", response.get_data(as_text=True))

    def test_import_normalizes_tags(self):
        response = self._create(
            tags="  Team , planning, team ,, ",
            source_text="Some text",
        )
        entry_id = self._entry_id(response)

        with self.app.app_context():
            entry = db.get_entry(db.get_db(), entry_id)

        self.assertEqual(entry["tags"], "Team, planning")

    def test_each_kind_starts_with_its_own_scaffold(self):
        expected = {
            "meeting": "## Action items",
            "lecture": "## Questions to revisit",
            "reading": "## Key takeaways",
        }
        for kind, heading in expected.items():
            with self.subTest(kind=kind):
                response = self._create(
                    kind=kind,
                    title=f"{kind} entry",
                    source_text=f"{kind} source",
                )
                entry_id = self._entry_id(response)
                page = self.client.get(f"/entries/{entry_id}").get_data(as_text=True)
                self.assertIn(heading, page)

    # Editing

    def test_saving_notes_is_explicit_and_never_changes_source(self):
        source = "SOURCE-BEFORE-SAVE"
        response = self._create(title="Editable meeting", source_text=source)
        entry_id = self._entry_id(response)

        response = self._save(
            entry_id,
            title="Editable meeting (renamed)",
            tags="updated",
            notes="## Summary\n\nSaved decision.",
            extra={"source_text": "SOURCE-AFTER-SAVE"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], f"/entries/{entry_id}")

        page = self.client.get(f"/entries/{entry_id}").get_data(as_text=True)
        self.assertIn("Saved decision.", page)
        self.assertIn("Editable meeting (renamed)", page)
        self.assertIn("updated", page)
        self.assertIn(source, page)
        self.assertNotIn("SOURCE-AFTER-SAVE", page)

        with self.app.app_context():
            entry = db.get_entry(db.get_db(), entry_id)

        self.assertEqual(entry["source_text"], source)
        self.assertEqual(entry["notes"], "## Summary\n\nSaved decision.")

    def test_invalid_save_keeps_unsaved_editor_text(self):
        response = self._create(title="Editable meeting", source_text="Some source")
        entry_id = self._entry_id(response)

        response = self._save(
            entry_id,
            title="",
            notes="UNSAVED-EDITOR-TEXT",
        )

        self.assertEqual(response.status_code, 400)
        html = response.get_data(as_text=True)
        self.assertIn("UNSAVED-EDITOR-TEXT", html)
        self.assertIn("Give the entry a title.", html)

        page = self.client.get(f"/entries/{entry_id}").get_data(as_text=True)
        self.assertNotIn("UNSAVED-EDITOR-TEXT", page)

    def test_invalid_save_does_not_update_notes(self):
        response = self._create(title="Editable meeting", source_text="Some source")
        entry_id = self._entry_id(response)
        self._save(entry_id, title="Editable meeting", notes="Saved first")

        response = self._save(
            entry_id,
            title="Editable meeting",
            notes="SECOND-DRAFT",
            source_url="not-a-url",
        )

        self.assertEqual(response.status_code, 400)
        page = self.client.get(f"/entries/{entry_id}").get_data(as_text=True)
        self.assertIn("Saved first", page)
        self.assertNotIn("SECOND-DRAFT", page)

    def test_oversized_notes_are_rejected(self):
        app = self._make_app(MAX_NOTES_CHARS=12)
        client = app.test_client()
        response = self._create(client=client, title="Short notes", source_text="Source")
        entry_id = self._entry_id(response)

        response = self._save(
            entry_id,
            client=client,
            title="Short notes",
            notes="x" * 13,
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Notes are limited to 12 characters", response.get_data(as_text=True))

    # Export

    def test_export_has_notes_and_metadata_but_not_source(self):
        source = "SOURCE-TRANSCRIPT-8f3a"
        response = self._create(
            title="Exportable entry",
            tags="alpha, beta",
            source_url="https://example.com/article",
            source_text=source,
        )
        entry_id = self._entry_id(response)
        self._save(
            entry_id,
            title="Exportable entry",
            tags="alpha, beta",
            source_url="https://example.com/article",
            notes="## Summary\n\nNOTES-BODY-9c1d",
        )

        export = self.client.get(f"/entries/{entry_id}/export.md")

        self.assertEqual(export.status_code, 200)
        self.assertEqual(export.mimetype, "text/markdown")
        disposition = export.headers["Content-Disposition"]
        self.assertIn("attachment", disposition)
        self.assertIn(".md", disposition)

        body = export.get_data(as_text=True)
        self.assertIn("# Exportable entry", body)
        self.assertIn("NOTES-BODY-9c1d", body)
        self.assertIn("**Meeting**", body)
        self.assertIn("alpha, beta", body)
        self.assertIn("https://example.com/article", body)
        self.assertNotIn(source, body)

    def test_export_of_empty_notes_says_so(self):
        source = "SOURCE-ONLY-f91b"
        response = self._create(title="No notes yet", source_text=source)
        entry_id = self._entry_id(response)
        self._save(entry_id, title="No notes yet", notes="")

        body = self.client.get(f"/entries/{entry_id}/export.md").get_data(as_text=True)

        self.assertIn("_No notes saved._", body)
        self.assertNotIn(source, body)

    @unittest.skipUnless(hasattr(time, "tzset"), "time.tzset is required")
    def test_export_shows_the_local_date_of_the_last_save(self):
        response = self._create(title="Local date", source_text="Some source")
        entry_id = self._entry_id(response)

        with self.app.app_context():
            connection = db.get_db()
            connection.execute(
                "UPDATE entries SET updated_at = ? WHERE id = ?",
                ("2026-12-01T23:39:16+00:00", entry_id),
            )
            connection.commit()

        original_tz = os.environ.get("TZ")
        try:
            os.environ["TZ"] = "Asia/Manila"
            time.tzset()
            body = self.client.get(
                f"/entries/{entry_id}/export.md"
            ).get_data(as_text=True)
        finally:
            if original_tz is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = original_tz
            time.tzset()

        self.assertIn("Updated: 2026-12-02", body)

    # Search

    def test_search_matches_title_tags_source_and_notes(self):
        self._entry_id(
            self._create(
                title="Quarterly budget",
                tags="finance",
                source_text="Revenue grew by ten percent.",
            )
        )
        second_id = self._entry_id(
            self._create(
                title="API review",
                tags="engineering",
                source_text="The client retries failed calls.",
            )
        )
        self._save(
            second_id,
            title="API review",
            tags="engineering",
            notes="Remember the zebra migration.",
        )

        cases = {
            "Quarterly": "Quarterly budget",
            "finance": "Quarterly budget",
            "Revenue grew": "Quarterly budget",
            "zebra migration": "API review",
            "engineering": "API review",
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                html = self.client.get(
                    "/", query_string={"q": query}
                ).get_data(as_text=True)
                self.assertIn(expected, html)
                other = (
                    "API review"
                    if expected == "Quarterly budget"
                    else "Quarterly budget"
                )
                self.assertNotIn(other, html)

    def test_search_treats_percent_and_underscore_literally(self):
        self._entry_id(
            self._create(
                title="Percent entry",
                source_text="Progress is 100% done.",
            )
        )
        self._entry_id(
            self._create(
                title="Underscore entry",
                source_text="The snake_case_name column.",
            )
        )

        percent_results = self.client.get(
            "/", query_string={"q": "%"}
        ).get_data(as_text=True)
        self.assertIn("Percent entry", percent_results)
        self.assertNotIn("Underscore entry", percent_results)

        underscore_results = self.client.get(
            "/", query_string={"q": "_"}
        ).get_data(as_text=True)
        self.assertIn("Underscore entry", underscore_results)
        self.assertNotIn("Percent entry", underscore_results)

        exact = self.client.get(
            "/", query_string={"q": "100%"}
        ).get_data(as_text=True)
        self.assertIn("Percent entry", exact)
        self.assertNotIn("Underscore entry", exact)

        prefix = self.client.get(
            "/", query_string={"q": "snake_"}
        ).get_data(as_text=True)
        self.assertIn("Underscore entry", prefix)
        self.assertNotIn("Percent entry", prefix)

    def test_search_is_case_insensitive_for_ascii(self):
        self._entry_id(self._create(title="Roadmap", source_text="A plan"))

        html = self.client.get(
            "/", query_string={"q": "roadmap"}
        ).get_data(as_text=True)

        self.assertIn("Roadmap", html)

    def test_search_is_case_insensitive_for_unicode(self):
        self._entry_id(self._create(title="Café notes", source_text="A transcript"))

        for query in ("Café", "café", "CAFÉ"):
            with self.subTest(query=query):
                html = self.client.get(
                    "/", query_string={"q": query}
                ).get_data(as_text=True)
                self.assertIn("Café notes", html)

    # Write protection and rendering

    def test_pages_declare_a_dark_only_color_scheme(self):
        entry_id = self._entry_id(self._create())
        for path in ("/", "/entries/new", f"/entries/{entry_id}", "/entries/999999"):
            with self.subTest(path=path):
                html = self.client.get(path).get_data(as_text=True)
                self.assertIn('<meta name="color-scheme" content="only dark">', html)

        with self.client.get("/static/style.css") as stylesheet:
            self.assertIn("color-scheme: only dark;", stylesheet.get_data(as_text=True))

    def test_library_entry_has_one_link(self):
        entry_id = self._entry_id(self._create(title="Weekly sync", tags="planning"))

        index = self.client.get("/").get_data(as_text=True)

        self.assertEqual(index.count(f'href="/entries/{entry_id}"'), 1)
        self.assertIn(f'aria-labelledby="entry-title-{entry_id}"', index)
        self.assertIn(f'id="entry-title-{entry_id}">Weekly sync</span>', index)
        self.assertIn("planning", index)

    def test_writes_require_csrf_token(self):
        response = self._create(include_token=False, source_text="No token")

        self.assertEqual(response.status_code, 400)
        self.assertIn("form session expired", response.get_data(as_text=True))
        self.assertIn(
            "The library is empty", self.client.get("/").get_data(as_text=True)
        )

    def test_malformed_csrf_token_is_rejected_without_a_server_error(self):
        self._csrf(self.client, "/entries/new")

        response = self.client.post(
            "/entries",
            data={
                "csrf_token": "é",
                "kind": "meeting",
                "title": "Malformed token",
                "source_text": "Should not be stored.",
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("form session expired", response.get_data(as_text=True))
        self.assertIn(
            "The library is empty", self.client.get("/").get_data(as_text=True)
        )

    def test_cross_origin_writes_are_blocked_even_with_a_valid_token(self):
        token = self._csrf(self.client, "/entries/new")

        response = self.client.post(
            "/entries",
            data={
                "csrf_token": token,
                "kind": "meeting",
                "title": "Forged entry",
                "source_text": "Cross-origin text",
            },
            headers={"Origin": "http://evil.example"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Cross-origin request blocked.", response.get_data(as_text=True))
        self.assertIn(
            "The library is empty", self.client.get("/").get_data(as_text=True)
        )

    def test_malformed_origin_is_rejected_without_a_server_error(self):
        token = self._csrf(self.client, "/entries/new")

        response = self.client.post(
            "/entries",
            data={
                "csrf_token": token,
                "kind": "meeting",
                "title": "Malformed origin",
                "source_text": "Should not be stored.",
            },
            headers={"Origin": "http://[::1"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn(
            "Cross-origin request blocked.",
            response.get_data(as_text=True),
        )
        self.assertIn(
            "The library is empty", self.client.get("/").get_data(as_text=True)
        )

    def test_untrusted_host_is_rejected(self):
        response = self.client.get("/", headers={"Host": "evil.example"})

        self.assertEqual(response.status_code, 400)
        self.assertIn("only accepts local requests", response.get_data(as_text=True))

    def test_malformed_local_hosts_are_rejected(self):
        for host in (
            "127.0.0.1:8765.evil.example",
            "127.0.0.1:99999",
            "127.0.0.1:",
            "127.0.0.1:8765@evil.example",
        ):
            with self.subTest(host=host):
                response = self.client.get("/", headers={"Host": host})

                self.assertEqual(response.status_code, 400)
                self.assertIn(
                    "only accepts local requests",
                    response.get_data(as_text=True),
                )

    def test_security_headers_are_set(self):
        response = self.client.get("/")

        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(response.headers["Referrer-Policy"], "same-origin")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])

    def test_untrusted_text_is_escaped(self):
        source = "<script>alert(1)</script>"
        response = self._create(title="<b>Title</b>", source_text=source)
        entry_id = self._entry_id(response)

        page = self.client.get(f"/entries/{entry_id}").get_data(as_text=True)

        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;b&gt;Title&lt;/b&gt;", page)

    def test_unknown_entry_returns_404(self):
        response = self.client.get("/entries/999999")

        self.assertEqual(response.status_code, 404)
        self.assertIn("Not found", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
