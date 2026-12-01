# Jotcake: Project Plan

Jotcake turns meeting and lecture transcripts and reading material into editable notes you can search and export. It runs on one computer for one person. Importing, editing, searching, and exporting work offline. Draft generation sends the source text directly to ScaleDown and requires an internet connection. Jotcake does not use OpenRouter or fall back to another provider.

## What to build first

1. **Import and save.** Paste text or upload a UTF-8 `.txt` or `.md` file. Choose Meeting, Lecture, or Reading, give it a title, and optionally add tags or a source URL. Save the original text locally before generating anything. A saved URL is a reference, not a fetch request.
2. **Generate a draft.** Keep the source visible on the entry page. An explicit **Generate draft with ScaleDown** button sends that source after a notice about remote processing. Nothing is uploaded on import, save, or page load.
3. **Review and edit.** Show the generated draft alongside the source in a plain Markdown editor. Saving notes is explicit. Regeneration never replaces saved notes, and it is disabled while the editor has unsaved changes unless the user chooses to discard them. Failed requests leave both the source and notes intact.
4. **Find and export.** Search titles, tags, source text, and saved notes. Download the saved notes as `.md`. The original transcript is not included in the export by default.

**Note templates:** Meeting: summary, decisions, action items, open questions. Lecture: summary, key concepts, questions to revisit. Reading: summary and key takeaways. In the first pass, generate the summary and let the user fill the other sections. Add automated decisions and action items only after the extraction test below. Leave unstated owners or deadlines blank, not inferred.

## Tech stack

| Area | Choice | Why |
| --- | --- | --- |
| Runtime and setup | Python 3.14, `uv`, `pyproject.toml`, committed `uv.lock` | Python and `uv` are already installed on the target machine. One tool handles the environment, dependencies, and running the app. |
| Web and UI | Flask, Jinja templates, plain HTML and CSS, a small amount of vanilla JavaScript | Server-rendered pages work well for uploads, forms, and downloads. Use JavaScript only to fetch a draft without losing editor state. No npm or frontend build. |
| Local serving | Waitress bound to `127.0.0.1` | Run one local process without deploying Flask's development server as the everyday launcher. |
| Database and search | SQLite via Python's `sqlite3`, parameterized SQL, escaped literal `LIKE` search | One database file and no database service or ORM. Start with substring search. Consider FTS5 only when the library needs faster search or ranking. |
| Model calls | Direct ScaleDown HTTPS API through `urllib.request` in one small Python module | No gateway, model SDK, or provider framework. Set a timeout, validate the response, and attach the key only on the server. |
| Tests | `unittest`, Flask's test client, temporary SQLite files, and a mocked model call | No test framework dependency or real API key needed for automated checks. |

**Why this stack:** Flask already covers the library, editor, form, and download workflows without requiring a separate frontend. SQLite and the Python standard library cover data storage, search, HTTP, and testing. Keep Flask and Waitress as the only direct runtime dependencies to start. No Docker, ORM, worker queue, vector database, or desktop shell.

**Commands:** `uv sync` to set up, `uv run --env-file .env jotcake` to start with ScaleDown enabled, `uv run jotcake` for the local notebook without loading `.env`, and `uv run python -m unittest discover -s tests` to test. The `jotcake` command launches Waitress and prints the local URL. Use the Flask development server only when actively developing.

## Direct ScaleDown integration

- Keep the existing `SCALEDOWN_AI_AGENT` variable in `.env`. Load it with `uv run --env-file .env` as shown above, without another Python dependency. The Flask server reads it from its environment and passes it as the HTTPS `x-api-key` header to `POST https://api.scaledown.ai/v1/chat/completions`. If the key is missing, keep the notebook usable and show setup guidance for generation.
- `.env` stays local and is ignored by Git. A future `.env.example` may contain only a blank `SCALEDOWN_AI_AGENT=` placeholder. Never expose the key, raw provider errors, or submitted text in logs or the browser's configuration.

| Model | Role in Jotcake | Decision |
| --- | --- | --- |
| `summarize-1` | Draft a summary from source text. | Start with the pinned version. Put the source in the last user message and short guidance in a system message. Parse the JSON string in `choices[0].message.content` and read `summary`. If `finish_reason` is `length`, label the draft incomplete. |
| `extract-1` | Find source-backed decisions and action items. | Use the same endpoint with a `response_format` JSON schema. Parse the JSON string in the response content. Check `entities` for source spans or `structured_result` for grouped fields. Ship only if multiple items can be represented reliably with verifiable evidence and without guessing missing owners or dates. |
| Toolcall | Map a natural-language command to a defined local action. | Not in the first release. Revisit only if a specific action is easier to type than click. Keep any later action allowlisted and validated, with confirmation for changes. |

Check key access and available credits with a small synthetic smoke test during implementation. Do not assume provider retention or pricing from OpenRouter listings. Review ScaleDown's current terms before submitting real meeting content. A failed call must not overwrite notes, automatically retry, or silently send the source elsewhere.

## Local storage and privacy

- Start with one `entries` table: ID, kind, title, tags, optional source URL, original text, saved Markdown notes, and timestamps. No draft history or separate action-item tables. A generated draft lives in the editor until saved.
- Put the database in `$XDG_DATA_HOME/jotcake/jotcake.sqlite3` or `~/.local/share/jotcake/jotcake.sqlite3` on Linux. Document how to copy it for backup with the app stopped.
- Cap imports and generation inputs. Show a clear error if the source is too large to send rather than truncating it silently. Keep generated text as plain Markdown in a textarea. Escape untrusted text in pages and validate same-origin requests for writes and model calls, even on localhost.
- Send only the source being summarized, not the whole entry or library. No keys or source text in default logs. Use only material you are allowed to send to an external service. Local storage does not imply encryption or control over copies already sent to a provider.

### Status key

- **Done:** implementation and the phase's acceptance checks are complete.
- **Ongoing:** implementation has started but the acceptance checks are not all complete.
- **Planned:** intended, but work has not started.
- **Deferred:** deliberately postponed; not on the current implementation path.

| Phase | Status | Build | Done when |
| --- | --- | --- | --- |
| **1. Offline notebook** | **Done** | Set up the `uv` project and localhost launcher, then build the SQLite library, import, Markdown editor, search, and export. Document setup and the data location. | Import a transcript and paste an article. Save, restart, find both by content, and export notes without a key or network. Tests cover persistence, import, export, and literal `%` and `_` searches. |
| **2. Direct summaries (first release)** | **Planned** | Smoke-test `summarize-1` with synthetic text, then add the opt-in Generate button and draft editor behavior. | A synthetic meeting and reading entry both complete the generate, edit, save, and export flow. Mocked tests cover missing key, auth/credit errors, oversized input, timeout, malformed JSON, and truncated output. No request happens on import or save, and a failed call preserves edits. |
| **3. Meeting extraction (optional)** | **Deferred** | Evaluate `extract-1` with samples covering several decisions and actions, ambiguous or unstated owners/dates, and a meeting with no actions. | Every proposed item can be checked against source text. Missing values stay blank. Leave these sections manual if the results are unreliable. This does not block audio transcription. |
| **4. Offline audio transcription** | **Deferred** | Benchmark `whisper.cpp` on a representative local clip, then add audio-file import that feeds the existing transcript workflow. Keep timestamps when available. | The laptop transcribes a clip within an acceptable time and memory budget. The transcript remains local unless the user explicitly requests ScaleDown processing. |

**After that:** Consider Toolcall only for a concrete feature worth adding. No live recording, speaker identification, URL fetching, OCR, cloud sync, or automatic sharing in the first release.

## Official references

- [Flask quickstart](https://flask.palletsprojects.com/en/stable/quickstart/), [Flask with Waitress](https://flask.palletsprojects.com/en/stable/deploying/waitress/), and [uv dotenv flag](https://docs.astral.sh/uv/reference/cli/#uv-run--env-file).
- [ScaleDown quickstart](https://docs.scaledown.ai/quickstart), [Summarize reference](https://docs.scaledown.ai/api-reference/summarize), [Extract reference](https://docs.scaledown.ai/api-reference/extract), and [whisper.cpp](https://github.com/ggml-org/whisper.cpp).
