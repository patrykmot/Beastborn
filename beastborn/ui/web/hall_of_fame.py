# SPDX-FileCopyrightText: 2026 Patryk Motyczyński
# SPDX-License-Identifier: GPL-3.0-or-later
"""Hall of Fame: the players who beat the bot on a hand-made map, best score first.

Kept in a small JSON file outside the code (default ``~/.beastborn/hof.json``, or the file named by the
``BEASTBORN_HOF_FILE`` environment variable), so installing a new version of the game never overwrites it. When the
file is missing it is created with one default record (``constant.HOF_DEFAULT_ENTRY``). File shape::

    {"entries": [{"name": "Capitan Pump", "points": 1, "date": "1999-05-05 12:00",
                  "map": "Król wzgórza", "map_key": "king_of_the_hill"}, ...]}

``map`` is the map's name as the winner saw it; ``map_key`` (its key in maps.json) lets the browser show the name
in the player's own language.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from beastborn import constant as C

log: logging.Logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HofEntry:
    name: str
    points: int
    date: str  # constant.HOF_DATE_FORMAT
    map: str
    map_key: str | None = None

    @classmethod
    def from_json(cls, data: Any) -> HofEntry | None:
        """One record of the file, or None when it is not a valid one (skipped, the rest still counts)."""
        if not isinstance(data, dict):
            return None
        name, points, date, map_name = data.get("name"), data.get("points"), data.get("date"), data.get("map")
        map_key: Any = data.get("map_key")
        if not (isinstance(name, str) and isinstance(points, int) and not isinstance(points, bool)
                and isinstance(date, str) and isinstance(map_name, str)):
            return None
        return cls(name, points, date, map_name, map_key if isinstance(map_key, str) else None)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def default_hof_file() -> Path:
    """``$BEASTBORN_HOF_FILE``, else ``~/.beastborn/hof.json`` (the current folder if there is no home folder)."""
    configured: str | None = os.environ.get(C.ENV_HOF_FILE)
    if configured:
        return Path(configured).expanduser()
    try:
        home: Path = Path.home()
    except RuntimeError:  # no home folder known (an unusual service account)
        home = Path.cwd()
    return home / C.HOF_DIR_NAME / C.HOF_FILE_NAME


def sort_key(entry: HofEntry) -> tuple[int, str]:
    """Most points first; on a tie the older record stays above."""
    return -entry.points, entry.date


class HallOfFame:
    """The records in ``path``; thread-safe, every change is written at once (a whole new file, then a rename)."""

    def __init__(self, path: Path, clock: Callable[[], datetime] = datetime.now):
        self.path: Path = path
        self._clock: Callable[[], datetime] = clock
        self._lock: threading.Lock = threading.Lock()

    def ensure(self) -> None:
        """Creates the file with the default record when it does not exist yet (called when the server starts)."""
        with self._lock:
            if not self.path.exists():
                default: HofEntry | None = HofEntry.from_json(dict(C.HOF_DEFAULT_ENTRY))
                self._write([default] if default is not None else [])
                log.info("Hall of Fame created: %s", self.path)

    def entries(self) -> list[HofEntry]:
        """Every record, best first."""
        with self._lock:
            return sorted(self._read(), key=sort_key)

    def add(self, name: str, points: int, map_name: str, map_key: str | None) -> tuple[HofEntry, int]:
        """Saves a new record; returns it and its place in ``entries()`` (0 = the best)."""
        entry: HofEntry = HofEntry(name, points, self._clock().strftime(C.HOF_DATE_FORMAT), map_name, map_key)
        with self._lock:
            records: list[HofEntry] = [*self._read(), entry]
            self._write(records)
        ranked: list[HofEntry] = sorted(records, key=sort_key)
        return entry, next(i for i, e in enumerate(ranked) if e is entry)

    # ------------------------------------------------------------------ file
    def _read(self) -> list[HofEntry]:
        """The records in the file; [] when it is missing. A broken file is kept aside (hof.json.broken) and the
        Hall of Fame starts again, so a game never fails because of it."""
        if not self.path.exists():
            return []
        try:
            data: Any = json.loads(self.path.read_text(encoding="utf-8"))
            items: Any = data.get("entries") if isinstance(data, dict) else data
            if not isinstance(items, list):
                raise ValueError("no list of entries")
        except (OSError, ValueError) as exc:
            broken: Path = self.path.with_name(self.path.name + ".broken")
            log.warning("Hall of Fame %s cannot be read (%s): moved to %s", self.path, exc, broken)
            try:
                os.replace(self.path, broken)
            except OSError:
                pass
            return []
        return [entry for entry in map(HofEntry.from_json, items) if entry is not None]

    def _write(self, records: list[HofEntry]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp: Path = self.path.with_name(self.path.name + ".tmp")
        body: dict[str, Any] = {"entries": [e.to_json() for e in sorted(records, key=sort_key)]}
        tmp.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)  # never a half-written file
