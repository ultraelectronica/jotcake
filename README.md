# Jotcake

Jotcake is a single-user notebook for meeting and lecture transcripts and reading material. Import source text, keep it alongside editable Markdown notes, search the whole library, and download notes as `.md`.

Phase 1, the offline notebook, is implemented. It runs on one computer, stores everything in a local SQLite file, and needs no API key or network connection. Draft generation with ScaleDown is Phase 2 and is not implemented yet.

## Requirements

- Python 3.14
- [uv](https://docs.astral.sh/uv/)

## Setup and run

```sh
uv sync
uv run jotcake
```

Open <http://127.0.0.1:8765>. Jotcake binds to `127.0.0.1` only. Use `--port` or `JOTCAKE_PORT` to choose another port:

```sh
uv run jotcake --port 9000
```

Once draft generation exists, the launcher will also accept `.env` without any extra Python dependency:

```sh
uv run --env-file .env jotcake
```

Phase 1 does not read the ScaleDown key. `.env.example` is a placeholder for the next phase.

## What you can do

- Paste UTF-8 text or upload a `.txt` or `.md` file.
- Choose Meeting, Lecture, or Reading. Each kind starts with its own Markdown section scaffold.
- Add tags and an optional source URL. The URL is saved as a reference and is never fetched.
- Keep the original source visible while editing and saving notes explicitly.
- Search titles, tags, source text, and saved notes. Search is a case-insensitive literal substring match, so `%` and `_` are not wildcards.
- Download saved notes as Markdown. The source transcript is not included in the export.

## Data location

The database is created on first launch at:

```text
$XDG_DATA_HOME/jotcake/jotcake.sqlite3
```

or, when `XDG_DATA_HOME` is unset:

```text
~/.local/share/jotcake/jotcake.sqlite3
```

Set `JOTCAKE_DB` to use a different file:

```sh
JOTCAKE_DB=/path/to/my-notes.sqlite3 uv run jotcake
```

To back up the library, stop Jotcake and copy `jotcake.sqlite3` somewhere safe. The database is not encrypted, and any copy is only as private as the place you put it.

New database files and their folder are created owner-only (`0600` and `0700`) where the operating system supports it. Existing files keep their current permissions.

To restrict an existing library on a POSIX system:

```sh
chmod 700 ~/.local/share/jotcake
chmod 600 ~/.local/share/jotcake/jotcake.sqlite3
```

## Tests

```sh
uv run python -m unittest discover -s tests -v
```

Tests use temporary SQLite files and Flask's test client. They do not need a key or network access.

## Privacy and limits

- Importing and saving are local. Nothing is uploaded on page load, import, or save.
- Jotcake does not fetch source URLs.
- Jotcake has no login. Run it only on a computer you control; any local user or process that can reach the port can read or change the library.
- Source and notes are capped at 1,000,000 characters by default. Set `JOTCAKE_MAX_SOURCE_CHARS` or `JOTCAKE_MAX_NOTES_CHARS` to change the limits.
- Pages and writes are same-origin only, with a CSRF token on forms.
- Only import material you are allowed to send to an external service later, since Phase 2 will send a source only when you press its generate button.

See [PROJECT_PLAN.md](PROJECT_PLAN.md) for the full scope and later phases.

## Credits

The interface uses [Questrial](https://github.com/googlefonts/questrial), bundled locally under the SIL Open Font License. The license text is in `src/jotcake/static/fonts/OFL.txt`.

## License

MIT. See [LICENSE](LICENSE).
