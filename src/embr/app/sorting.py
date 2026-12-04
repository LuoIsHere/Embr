"""How the sidebar orders projects, groups and firmware.

One setting (settings.ini [ui] sort) orders all of them. In the manual order, projects follow
[ui] project_order, groups the order stored in their project and firmware [ui]
firmware_order; whatever those lists do not name comes after them by name. The other orders
are by name (A to Z, numbers by value, case ignored) or by a time, newest first: a project or
group takes the newest time of its firmware, things without a time come last, and equal times
go by name. Ungrouped is always last in its project.

The times are passed in as a snapshot (SortTimes) instead of being read on every rebuild of
the tree: a click on a firmware records a time, and the row must not move away from under
the pointer.
"""

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from embr.core.history import History

SORT_KEY = "sort"
"""settings.ini [ui] sort: a SortMode value; absent or unknown is manual."""
FIRMWARE_ORDER_KEY = "firmware_order"
"""settings.ini [ui] firmware_order: firmware ids, comma-separated, as dragged in the sidebar.
Order within each group (and among standalone firmware) is this list filtered to its
members."""


class SortMode(StrEnum):
    MANUAL = "manual"
    NAME = "name"
    USED = "used"
    """Latest flash attempt or click in the sidebar, whichever is later."""
    FLASHED = "flashed"
    """Latest successful flash."""
    ADDED = "added"
    """When the firmware or project was created (imported, copied)."""


def parse_mode(text: str | None) -> SortMode:
    try:
        return SortMode(text or SortMode.MANUAL)
    except ValueError:
        return SortMode.MANUAL


_NUMBER = re.compile(r"([0-9]+)")


def name_key(name: str) -> tuple[tuple[int, int, str], ...]:
    """Sort key of a name: case ignored, runs of digits by value ("fw 2" before "fw 10")."""
    parts = _NUMBER.split(name.casefold())
    key = tuple((0, int(p), p) if p.isascii() and p.isdigit() else (1, 0, p) for p in parts if p)
    return (*key, (2, 0, name))  # equal keys (case only): a stable, deterministic order


@dataclass(frozen=True)
class SortTimes:
    """Per firmware id, the times the time orders sort by: local ISO text without a time zone,
    as records and documents write it, so times compare as text. A firmware missing here
    has no time (it comes last)."""

    used: Mapping[str, str] = field(default_factory=dict[str, str])
    flashed: Mapping[str, str] = field(default_factory=dict[str, str])

    def get(self, mode: SortMode, firmware_id: str) -> str:
        if mode is SortMode.USED:
            return self.used.get(firmware_id, "")
        if mode is SortMode.FLASHED:
            return self.flashed.get(firmware_id, "")
        return ""

    def with_firmware(self, firmware_id: str, used: str = "", flashed: str = "") -> "SortTimes":
        """A copy where the firmware has these times (empty keeps what it had)."""
        new_used = dict(self.used)
        new_flashed = dict(self.flashed)
        if used:
            new_used[firmware_id] = used
        if flashed:
            new_flashed[firmware_id] = flashed
        return SortTimes(new_used, new_flashed)


def load_times(history: History) -> SortTimes:
    """The times as the records database has them now."""
    used: dict[str, str] = {}
    flashed: dict[str, str] = {}
    for firmware_id, (attempt, success) in history.latest_flashes().items():
        used[firmware_id] = attempt
        if success is not None:
            flashed[firmware_id] = success
    for firmware_id, selected in history.selections().items():
        used[firmware_id] = max(used.get(firmware_id, ""), selected)
    return SortTimes(used, flashed)


def parse_ids(text: str | None) -> list[str]:
    """A comma-separated id list as settings.ini stores it: blanks dropped, repeats once."""
    ids = [part.strip() for part in (text or "").split(",") if part.strip()]
    return list(dict.fromkeys(ids))


def arrange[T](
    items: Iterable[T],
    name: Callable[[T], str],
    *,
    manual: Sequence[str] | None = None,
    ident: Callable[[T], str] | None = None,
    time: Callable[[T], str] | None = None,
) -> list[T]:
    """`items` by name; then, when `time` is given, newest first (no time last); else, when
    `manual` is given, the ids it lists first in its order (`ident` gives an item's id)."""
    ordered = sorted(items, key=lambda item: name_key(name(item)))
    if time is not None:
        return sorted(ordered, key=time, reverse=True)  # stable: equal times stay by name
    if manual is not None and ident is not None:
        rank = {item_id: i for i, item_id in enumerate(manual)}
        return sorted(ordered, key=lambda item: rank.get(ident(item), len(rank)))
    return ordered
