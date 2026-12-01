"""Clashes between scheduled classes (approved direction I, 30 Nov 2026; contract 409 `class_conflict`).

Two classes clash when their times overlap and they share a section, an instructor, or a room (a location label). The rules are
the timetable's (domain/conflicts.py), applied to classes: back-to-back classes do not overlap, a cancelled class occupies
nothing, and two spellings of one room that differ only in case or spacing are the same room (labels are free text, Q4).
A clash needs a real shared thing and a real overlap: classes of other sections, instructors and rooms are never refused for it.

Section and instructor clashes have always been blocking for timetable slots. A room is a warning there (room ownership is
open, Q4), and is blocking here because the approved direction names rooms; the difference is recorded in
docs/reviewer-decisions.md."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from .classes import CANCELLED
from .conflicts import location_key

SECTION, INSTRUCTOR, ROOM = "section", "instructor", "room"
KINDS = (SECTION, INSTRUCTOR, ROOM)


@dataclass(frozen=True)
class Window:
    """What a class would occupy."""

    section_id: str
    instructor_id: str
    location_label: str | None
    starts_at: datetime
    ends_at: datetime


@dataclass(frozen=True)
class Occupant:
    """A class that already exists."""

    id: str
    section_id: str
    instructor_id: str
    location_label: str | None
    starts_at: datetime
    ends_at: datetime
    status: str


@dataclass(frozen=True)
class ClassConflict:
    kind: str
    scheduled_class_id: str
    shared: str  # the section id, the instructor id or the room label the two classes share
    starts_at: datetime
    ends_at: datetime


def overlaps(first_start: datetime, first_end: datetime, second_start: datetime, second_end: datetime) -> bool:
    """Back-to-back classes (one ends when the next starts) do not overlap."""
    return first_start < second_end and second_start < first_end


def find(window: Window, others: Iterable[Occupant]) -> list[ClassConflict]:
    """The classes in `others` that clash with `window`, ordered by start, then kind, then id, so the answer is the same on every
    call. A class that is cancelled is ignored. One class sharing two things is reported once per thing."""
    place = location_key(window.location_label)
    found: list[ClassConflict] = []
    for other in others:
        if other.status == CANCELLED or not overlaps(window.starts_at, window.ends_at, other.starts_at, other.ends_at):
            continue
        shared = []
        if other.section_id == window.section_id:
            shared.append((SECTION, window.section_id))
        if other.instructor_id == window.instructor_id:
            shared.append((INSTRUCTOR, window.instructor_id))
        if place is not None and place == location_key(other.location_label):
            shared.append((ROOM, place))
        found.extend(ClassConflict(kind, other.id, value, other.starts_at, other.ends_at) for kind, value in shared)
    return sorted(found, key=lambda c: (c.starts_at, KINDS.index(c.kind), c.scheduled_class_id))
