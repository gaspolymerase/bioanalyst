"""Data-quality findings raised by intake, the assay modules and the verifier."""

import re
from dataclasses import asdict, dataclass, field

SEVERITIES = ("info", "warn", "block")

# Problems with the data files themselves (raised deterministically by intake and the flow file QC, whatever the model
# does): at warn or block, each must be acknowledged before finish AND mentioned in the report's own text (finish
# checks it once; the harness's findings section is appended either way). Code -> words a report uses for it. Other
# assays' file-level codes (ihc.duplicate_image, scrna.duplicate_sample, ...) can be added by their modules.
DATA_QUALITY = {
    "flow.duplicate_file": ("duplicate", "identical", "same events", "same file", "copy", "same acquisition",
                            "checksum", "mix-up", "one acquisition"),
    "intake.duplicate_file": ("duplicate", "identical", "same file", "copy", "checksum", "same data"),
    "flow.dead_channel": ("no signal", "dead", "flat", "constant", "zero", "failed", "empty", "missing signal",
                          "not recorded", "no events above"),
    "flow.background_only": ("background", "no signal", "failed", "noise", "dead", "did not stain", "unstained",
                             "flat"),
    "flow.panel_mismatch": ("stain name", "label", "swap", "mismatch", "metadata", "header", "keyword", "disagree",
                            "panel", "$pns"),
    "flow.channels_swapped": ("swap", "exchanged", "mis-wired", "miswired", "switched", "reversed"),
    "flow.acquisition_differs": ("voltage", "gain", "setting", "cytometer", "instrument", "acquired"),
    "flow.channel_set_differs": ("channel",),
    "flow.few_events": ("events", "few", "low count", "small number", "too small"),
    "flow.saturated_channel": ("saturat", "clip", "top of the", "off-scale", "off scale", "maximum"),
    "intake.missing_file": ("missing", "not provided", "absent", "not among", "without", "not uploaded",
                            "not available", "no fmo", "not included"),
}


def is_data_quality(f) -> bool:
    return f.code in DATA_QUALITY and f.severity in ("warn", "block")


def mentioned(f, report) -> bool:
    """Does the report's own text name this data problem: a line that names an affected sample (or file) and uses a
    word for the problem? For findings about no sample in particular, a word for the problem (or a file the finding
    names) anywhere."""
    text = str(report or "")
    words = DATA_QUALITY.get(f.code) or tuple(w for w in re.split(r"[._]", f.code)[1:] if len(w) > 3)
    names = {str(s) for s in f.samples} | {str(s).rsplit(".", 1)[0] for s in f.samples}
    files = [str(x) for x in (f.evidence or {}).get("files", [])]
    for line in text.splitlines():
        low = line.lower()
        if not any(w in low for w in words):
            continue
        if not names or any(re.search(r"(?<![\w.])" + re.escape(n.lower()) + r"(?![\w])", low) for n in names if n):
            return True
    return bool(files) and any(x.lower() in text.lower() for x in files)


@dataclass
class Finding:
    code: str                 # stable machine name, e.g. flow.duplicate_file
    severity: str             # info | warn | block
    message: str              # one or two sentences a scientist can act on
    samples: list = field(default_factory=list)
    evidence: dict = field(default_factory=dict)   # numbers behind the finding

    def to_dict(self):
        return asdict(self)


class FindingLog:
    """Every finding raised in a run, deduplicated on (code, samples)."""

    def __init__(self):
        self.items: list[Finding] = []
        self.acknowledged: dict[str, str] = {}   # key -> how the report handles it

    @staticmethod
    def key(f: Finding) -> str:
        return f.code + ":" + ",".join(sorted(map(str, f.samples)))

    def add(self, f: Finding) -> Finding:
        if f.severity not in SEVERITIES:
            raise ValueError(f"bad severity {f.severity!r}")
        k = self.key(f)
        for i, old in enumerate(self.items):
            if self.key(old) == k:
                self.items[i] = f
                return f
        self.items.append(f)
        return f

    def extend(self, fs):
        for f in fs:
            self.add(f)

    def open_items(self, min_severity="warn"):
        lvl = SEVERITIES.index(min_severity)
        return [f for f in self.items
                if SEVERITIES.index(f.severity) >= lvl and self.key(f) not in self.acknowledged]

    def to_list(self):
        return [{**f.to_dict(), "key": self.key(f),
                 "acknowledged": self.acknowledged.get(self.key(f))} for f in self.items]
