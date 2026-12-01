"""Routes for importing, editing, searching, and exporting entries."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)

from . import db
from .notes import KIND_LABELS, note_template, normalize_tags

bp = Blueprint("main", __name__)

MAX_TITLE_CHARS = 300
MAX_TAGS_CHARS = 500
MAX_URL_CHARS = 2000


def _normalize_newlines(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _is_http_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _get_entry_or_404(entry_id: int):
    entry = db.get_entry(db.get_db(), entry_id)
    if entry is None:
        abort(404)
    return entry


def _validate_details(form: dict) -> list[str]:
    """Validate and normalize the fields shared by import and save."""
    errors: list[str] = []

    if not form["title"]:
        errors.append("Give the entry a title.")
    elif len(form["title"]) > MAX_TITLE_CHARS:
        errors.append(f"Titles are limited to {MAX_TITLE_CHARS} characters.")
    elif "\n" in form["title"] or "\r" in form["title"]:
        errors.append("Titles must be a single line.")

    form["tags"] = normalize_tags(form["tags"])
    if len(form["tags"]) > MAX_TAGS_CHARS:
        errors.append(f"Tags are limited to {MAX_TAGS_CHARS} characters.")

    if form["source_url"]:
        if len(form["source_url"]) > MAX_URL_CHARS:
            errors.append(f"Source URLs are limited to {MAX_URL_CHARS} characters.")
        elif not _is_http_url(form["source_url"]):
            errors.append("Source URL must start with http:// or https://.")

    return errors


def _render_errors(template: str, form: dict, errors: list[str], **context):
    for message in errors:
        flash(message, "error")
    return render_template(template, form=form, **context), 400


@bp.get("/")
def index():
    query = request.args.get("q", "").strip()
    entries = db.list_entries(db.get_db(), query)
    return render_template("index.html", entries=entries, query=query)


@bp.get("/entries/new")
def new_entry():
    form = {
        "kind": "meeting",
        "title": "",
        "tags": "",
        "source_url": "",
        "source_text": "",
    }
    return render_template(
        "new.html",
        form=form,
        kinds=KIND_LABELS,
        max_source_chars=current_app.config["MAX_SOURCE_CHARS"],
    )


@bp.post("/entries")
def create_entry():
    form = {
        "kind": request.form.get("kind", "meeting"),
        "title": request.form.get("title", "").strip(),
        "tags": request.form.get("tags", "").strip(),
        "source_url": request.form.get("source_url", "").strip(),
        "source_text": request.form.get("source_text", ""),
    }
    errors: list[str] = []

    if form["kind"] not in KIND_LABELS:
        errors.append("Choose Meeting, Lecture, or Reading.")

    upload = request.files.get("source_file")
    filename = Path(upload.filename).name if upload and upload.filename else ""
    source_text = _normalize_newlines(form["source_text"])

    if filename and source_text.strip():
        errors.append("Provide either pasted text or a file, not both.")
    elif not filename and not source_text.strip():
        errors.append("Paste some text or choose a .txt or .md file.")

    if filename:
        suffix = Path(filename).suffix.lower()
        if suffix not in {".txt", ".md"}:
            errors.append("Upload a UTF-8 .txt or .md file.")
        else:
            raw = upload.read()
            try:
                source_text = _normalize_newlines(raw.decode("utf-8"))
            except UnicodeDecodeError:
                errors.append("That file is not valid UTF-8 text.")
            else:
                if not source_text.strip():
                    errors.append("That file is empty.")
                if not form["title"]:
                    form["title"] = Path(filename).stem.strip()

    errors.extend(_validate_details(form))

    max_chars = int(current_app.config["MAX_SOURCE_CHARS"])
    if source_text.strip() and len(source_text) > max_chars:
        errors.append(
            f"That source is too long. The limit is {max_chars:,} characters; "
            "split it or trim it."
        )

    if errors:
        return _render_errors(
            "new.html",
            form,
            errors,
            kinds=KIND_LABELS,
            max_source_chars=max_chars,
        )

    entry_id = db.create_entry(
        db.get_db(),
        kind=form["kind"],
        title=form["title"],
        tags=form["tags"],
        source_url=form["source_url"],
        source_text=source_text,
        notes=note_template(form["kind"]),
    )
    flash("Entry saved. Add your notes below, then use Save notes.", "success")
    return redirect(url_for("main.view_entry", entry_id=entry_id))


@bp.get("/entries/<int:entry_id>")
def view_entry(entry_id: int):
    entry = _get_entry_or_404(entry_id)
    form = {
        "title": entry["title"],
        "tags": entry["tags"],
        "source_url": entry["source_url"],
        "notes": entry["notes"],
    }
    return render_template("entry.html", entry=entry, form=form)


@bp.post("/entries/<int:entry_id>")
def save_entry(entry_id: int):
    entry = _get_entry_or_404(entry_id)
    form = {
        "title": request.form.get("title", "").strip(),
        "tags": request.form.get("tags", "").strip(),
        "source_url": request.form.get("source_url", "").strip(),
        "notes": _normalize_newlines(request.form.get("notes", "")),
    }
    errors = _validate_details(form)

    max_notes = int(current_app.config["MAX_NOTES_CHARS"])
    if len(form["notes"]) > max_notes:
        errors.append(
            f"Notes are limited to {max_notes:,} characters; trim them before saving."
        )

    if errors:
        return _render_errors("entry.html", form, errors, entry=entry)

    db.update_entry(
        db.get_db(),
        entry_id,
        title=form["title"],
        tags=form["tags"],
        source_url=form["source_url"],
        notes=form["notes"],
    )
    flash("Notes saved.", "success")
    return redirect(url_for("main.view_entry", entry_id=entry_id))


def _export_markdown(entry) -> str:
    updated_at = entry["updated_at"]
    try:
        parsed = datetime.fromisoformat(updated_at)
    except (TypeError, ValueError):
        updated_date = updated_at[:10]
    else:
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        updated_date = parsed.astimezone().date().isoformat()

    meta = [f"**{KIND_LABELS[entry['kind']]}**"]
    if entry["tags"]:
        meta.append(f"tags: {entry['tags']}")
    if entry["source_url"]:
        meta.append(f"source: <{entry['source_url']}>")

    lines = [
        f"# {entry['title']}",
        "",
        " · ".join(meta),
        "",
        f"Updated: {updated_date}",
        "",
        "---",
        "",
    ]
    notes = entry["notes"].strip()
    lines.append(notes if notes else "_No notes saved._")
    return "\n".join(lines).rstrip() + "\n"


def _export_filename(entry) -> str:
    ascii_title = (
        unicodedata.normalize("NFKD", entry["title"])
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    slug = re.sub(r"[^A-Za-z0-9]+", "-", ascii_title).strip("-").lower()
    slug = slug[:60].strip("-") or "notes"
    return f"jotcake-{entry['id']}-{slug}.md"


@bp.get("/entries/<int:entry_id>/export.md")
def export_entry(entry_id: int):
    entry = _get_entry_or_404(entry_id)
    response = Response(_export_markdown(entry), mimetype="text/markdown")
    response.headers["Content-Disposition"] = (
        f'attachment; filename="{_export_filename(entry)}"'
    )
    return response


@bp.app_errorhandler(400)
def bad_request(error):
    return (
        render_template(
            "error.html",
            code=400,
            heading="Request blocked",
            message=getattr(error, "description", "The request could not be processed."),
        ),
        400,
    )


@bp.app_errorhandler(404)
def not_found(_error):
    return (
        render_template(
            "error.html",
            code=404,
            heading="Not found",
            message="That page or entry does not exist.",
        ),
        404,
    )


@bp.app_errorhandler(413)
def too_large(_error):
    limit = int(current_app.config["MAX_CONTENT_LENGTH"]) // (1024 * 1024)
    return (
        render_template(
            "error.html",
            code=413,
            heading="Upload too large",
            message=f"That upload is larger than the {limit} MB limit.",
        ),
        413,
    )


@bp.app_errorhandler(500)
def server_error(_error):
    return (
        render_template(
            "error.html",
            code=500,
            heading="Something went wrong",
            message="Jotcake hit an unexpected error. Your saved entries were not changed.",
        ),
        500,
    )
