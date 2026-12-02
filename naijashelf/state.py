"""Run state — resume a stopped batch and remember what was uploaded.

State lives in ``<csv-stem>.state.json`` next to the CSV (git-ignored).
It records completed row numbers and the remote id of each uploaded
product, so a re-run with --resume skips finished rows instead of
duplicating them.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class RunState:
    csv_path: str
    store: str
    done_rows: set[int] = field(default_factory=set)
    remote_ids: dict[str, str] = field(default_factory=dict)  # row -> remote id

    @classmethod
    def path_for(cls, csv_path: str | Path) -> Path:
        p = Path(csv_path)
        return p.with_name(p.stem + ".state.json")

    @classmethod
    def load(cls, csv_path: str | Path, store: str) -> "RunState":
        p = cls.path_for(csv_path)
        if not p.exists():
            return cls(csv_path=str(csv_path), store=store)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return cls(csv_path=str(csv_path), store=store)
        if data.get("store") != store or data.get("csv_path") != str(csv_path):
            return cls(csv_path=str(csv_path), store=store)
        return cls(
            csv_path=str(csv_path),
            store=store,
            done_rows=set(data.get("done_rows", [])),
            remote_ids=data.get("remote_ids", {}),
        )

    def save(self) -> Path:
        p = self.path_for(self.csv_path)
        p.write_text(json.dumps({
            "csv_path": self.csv_path,
            "store": self.store,
            "done_rows": sorted(self.done_rows),
            "remote_ids": self.remote_ids,
        }, indent=2), encoding="utf-8")
        return p

    def mark_done(self, row_number: int, remote_id: str = "") -> None:
        self.done_rows.add(row_number)
        if remote_id:
            self.remote_ids[str(row_number)] = remote_id

    def is_done(self, row_number: int) -> bool:
        return row_number in self.done_rows

    def clear(self) -> None:
        self.path_for(self.csv_path).unlink(missing_ok=True)
        self.done_rows.clear()
        self.remote_ids.clear()
