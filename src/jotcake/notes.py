"""Entry kinds and the Markdown note scaffolds used by Jotcake."""

from __future__ import annotations

KIND_LABELS = {
    "meeting": "Meeting",
    "lecture": "Lecture",
    "reading": "Reading",
}

KIND_DESCRIPTIONS = {
    "meeting": "Decisions and actions",
    "lecture": "Concepts and questions",
    "reading": "Summary and takeaways",
}

_NOTE_TEMPLATES = {
    "meeting": (
        "## Summary\n"
        "\n"
        "## Decisions\n"
        "\n"
        "## Action items\n"
        "\n"
        "## Open questions\n"
    ),
    "lecture": (
        "## Summary\n"
        "\n"
        "## Key concepts\n"
        "\n"
        "## Questions to revisit\n"
    ),
    "reading": (
        "## Summary\n"
        "\n"
        "## Key takeaways\n"
    ),
}


def note_template(kind: str) -> str:
    """Return the starter Markdown for a new entry of ``kind``."""
    return _NOTE_TEMPLATES[kind]


def normalize_tags(raw: str) -> str:
    """Return comma-separated tags with whitespace trimmed and duplicates removed."""
    seen: set[str] = set()
    tags: list[str] = []
    for part in raw.split(","):
        tag = " ".join(part.split())
        if not tag:
            continue
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        tags.append(tag)
    return ", ".join(tags)


def parse_tags(raw: str) -> list[str]:
    """Split stored tags into a display list."""
    return [tag.strip() for tag in raw.split(",") if tag.strip()]
