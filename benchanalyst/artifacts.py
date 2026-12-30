"""The artifact store: every computed number, table and figure, with a stable ID.

Tools write here and the model only ever sees IDs and values that came from
here. The report cites numbers as [[artifact_id]], and the citation checker
(report.py) resolves each citation against this store, so a number in the
report is either a stored value or it is rejected.

IDs are paths such as `flow/subject_05/live/pct_of_parent`: the same analysis
step on the same input always gets the same ID, so reruns and the knowledge
base can line results up.
"""

import json
import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pandas as pd

ID_RE = re.compile(r"^[A-Za-z0-9_.+\-]+(/[A-Za-z0-9_.+\-]+)*$")


def clean_id_part(s) -> str:
    """Make a string safe for one segment of an artifact ID."""
    s = re.sub(r"[^A-Za-z0-9_.+\-]+", "_", str(s)).strip("_")
    return s or "_"


@dataclass
class Artifact:
    id: str
    kind: str                     # number | table | figure | text
    value: object = None          # numbers: the value; tables/figures: None
    unit: str = ""
    label: str = ""
    path: str = ""                # tables and figures: file under the run dir
    provenance: dict = field(default_factory=dict)  # tool, arguments, inputs


class ArtifactStore:
    def __init__(self, run_dir):
        self.run_dir = Path(run_dir)
        self.dir = self.run_dir / "artifacts"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.items: dict[str, Artifact] = {}
        self._index = self.run_dir / "artifacts.json"
        self._ledger = None       # trace.Ledger: <run>/ledger.jsonl, one hash-chained line per write (opened lazily)

    # -- writing -----------------------------------------------------------
    def _put(self, a: Artifact) -> str:
        if not ID_RE.match(a.id):
            raise ValueError(f"bad artifact id {a.id!r}")
        self.items[a.id] = a
        self.save()
        self._log(a)
        return a.id

    def _log(self, a: Artifact):
        """Append the write to the run's ledger (trace.py). A ledger that cannot be written never stops a step: the
        audit reports the artifact as unlogged."""
        try:
            if self._ledger is None:
                from .trace import Ledger
                self._ledger = Ledger(self.run_dir)
            self._ledger.append(a, self.run_dir)
        except Exception:  # noqa: BLE001
            pass

    def number(self, id, value, unit="", label="", provenance=None) -> str:
        v = float(value) if value is not None else float("nan")
        return self._put(Artifact(id, "number", v, unit, label, "", provenance or {}))

    def table(self, id, df: pd.DataFrame, label="", provenance=None) -> str:
        path = self.dir / (id.replace("/", "__") + ".csv")
        df.to_csv(path, index=False)
        return self._put(Artifact(id, "table", None, "", label,
                                  str(path.relative_to(self.run_dir)), provenance or {}))

    def figure(self, id, fig, label="", provenance=None) -> str:
        path = self.dir / (id.replace("/", "__") + ".png")
        fig.savefig(path, dpi=110, bbox_inches="tight")
        return self._put(Artifact(id, "figure", None, "", label,
                                  str(path.relative_to(self.run_dir)), provenance or {}))

    def text(self, id, value: str, label="", provenance=None) -> str:
        return self._put(Artifact(id, "text", value, "", label, "", provenance or {}))

    # -- reading -----------------------------------------------------------
    def get(self, id) -> Artifact | None:
        return self.items.get(id)

    def numbers(self):
        return [a for a in self.items.values() if a.kind == "number"]

    def search(self, prefix="", contains="", limit=200):
        out = [a for a in self.items.values()
               if a.id.startswith(prefix) and contains in a.id]
        return out[:limit]

    def save(self):
        data = [asdict(a) for a in self.items.values()]
        for d in data:
            if isinstance(d["value"], float) and not math.isfinite(d["value"]):
                d["value"] = None
        self._index.write_text(json.dumps(data, indent=1, default=str))

    @classmethod
    def load(cls, run_dir):
        st = cls(run_dir)
        if st._index.exists():
            for d in json.loads(st._index.read_text()):
                if d["kind"] == "number" and d["value"] is None:
                    d["value"] = float("nan")
                st.items[d["id"]] = Artifact(**d)
        return st


def fmt_number(v, unit="") -> str:
    """How a stored number is printed in a report: 3 significant figures for
    small values, one decimal for percentages, integers as integers."""
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "n/a"
    if unit in ("%", "pct"):
        s = f"{v:.1f}"
    elif float(v).is_integer() and abs(v) < 1e9:
        s = f"{int(v)}"
    elif abs(v) >= 100:
        s = f"{v:.0f}"
    else:
        s = f"{v:.3g}"
    return s + ("%" if unit in ("%", "pct") else (f" {unit}" if unit else ""))
