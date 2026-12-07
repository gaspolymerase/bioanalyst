"""Point the kit's finished analyses at wherever the kit now sits (start.sh and setup.sh run this; safe to rerun).

The analyses were made on another computer, so their records name that computer's kit folder. This replaces the old
folder (home/.kit_root) with this one in the text files of home/ and of each data folder's BenchAnalyst/ folder, and
re-points any link that used it. Data files are never touched.
"""
import os
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent
TEXT = {".json", ".jsonl", ".md", ".py", ".txt", ".csv", ".tsv", ".yaml", ".yml", ".html", ".log"}


def main():
    mark = KIT / "home/.kit_root"
    new = str(KIT)
    # the folder the kit was last moved from, and the folder it was built in (analyses added by a kit update still
    # name that one)
    olds = {mark.read_text().strip() if mark.exists() else "",
            (KIT / "BUILD_ROOT").read_text().strip() if (KIT / "BUILD_ROOT").exists() else ""} - {"", new}
    if not olds:
        return 0
    roots = [KIT / "home"] + [d / "BenchAnalyst" for d in (KIT / "data").iterdir() if (d / "BenchAnalyst").is_dir()]
    n = 0
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            for name in dirnames + filenames:
                p = Path(dirpath) / name
                if p.is_symlink():
                    t = os.readlink(p)
                    for old in olds:
                        if t.startswith(old):
                            p.unlink()
                            p.symlink_to(new + t[len(old):])
                            n += 1
                            break
                elif p.is_file() and p.suffix.lower() in TEXT:
                    try:
                        s = p.read_text()
                    except (UnicodeDecodeError, OSError):
                        continue
                    if any(old in s for old in olds):
                        for old in olds:
                            s = s.replace(old, new)
                        p.write_text(s)
                        n += 1
    mark.write_text(new)
    if n:
        print(f"kit analyses re-pointed to {new} (from {', '.join(sorted(olds))}): {n} files and links updated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
