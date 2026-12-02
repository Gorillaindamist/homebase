"""Central workflow definitions for the board.

The spec requires workflow statuses to live in one place so that adding a
column later (e.g. "blocked" or "testing") only touches this module; the
frontend renders its columns from GET /api/workflow, so it picks new columns
up automatically.
"""

DEFAULT_STATUS = "todo"
# Moving a card into this column fills in an empty start date with today.
STARTED_STATUS = "in_progress"

# Ordered list of columns: (status value, display label)
WORKFLOWS = (
    ("todo", "To Do"),
    ("in_progress", "In Progress"),
    ("done", "Done"),
)

_VALID_STATUSES = frozenset(status for status, _ in WORKFLOWS)
_STATUS_LABELS = dict(WORKFLOWS)


def ordered_statuses():
    """Status values in column order."""
    return [status for status, _ in WORKFLOWS]


def done_status() -> str:
    """The last column counts as done."""
    return ordered_statuses()[-1]


def is_valid_status(status) -> bool:
    return status in _VALID_STATUSES


def label_for(status: str) -> str:
    return _STATUS_LABELS[status]


def api_representation():
    """JSON-serializable workflow payload for the frontend."""
    return [{"status": status, "label": label} for status, label in WORKFLOWS]
