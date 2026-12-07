"""Run SEA-AD once per donor and system, not three times (the user asked on 2026-12-06 at 15:35 to trim runs so the
Qwen4 matrix finishes sooner; eval/QWEN4-MATRIX.md, amendment 3).

The running driver holds its queue in memory. Its order is every scRNA run, then the flow and ELISA runs (not
CPU-heavy), then SEA-AD rep 1 for all donors, then reps 2 and 3. Every 2 s this loop sets the driver's live CPU-heavy cap
(OUT/heavy_slots) to min(6, heavy runs in flight + wanted heavy runs not started yet), so the driver can start the wanted
runs and nothing past them. It also applies the disk guard's limits (below 12 GB free, at most 2 heavy; below 8 GB, 0).
Once every wanted run has a score and nothing is in flight for 3 minutes, it ends the driver, and the completion chain
goes on to the table, the figures and the GPU release.
    python eval/trim_seaad.py <driver pid>
"""

import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import qwen4_matrix as m  # noqa: E402


def wanted(j):
    return not (j["set"] == "seaad" and j["rep"] > 1)


def free_gb():
    out = subprocess.run(["diskutil", "info", "/"], capture_output=True, text=True).stdout
    hit = re.search(r"Container Free Space:\s+([\d.]+)\s+(\w+)", out)
    v, u = float(hit[1]), hit[2]
    return v * 1000 if u == "TB" else v / 1000 if u == "MB" else v if u == "GB" else 0


def key(j):
    return (j["arm"], j["set"], j["task"], j["rep"])


def main():
    pid = int(sys.argv[1])
    m.log("TRIM: SEA-AD runs once per donor and system (rep 1); reps 2 and 3 are not started (amendment 3)")
    idle, last = 0, None
    while True:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        busy = m.in_flight()
        todo = [j for j in m.jobs() if wanted(j) and not (m.run_dir(*key(j)[:2], j["task"], j["rep"]) / "score.json").exists()]
        heavy_busy = sum(1 for j in m.jobs() if j["heavy"] and key(j) in busy)
        heavy_left = sum(1 for j in todo if j["heavy"] and key(j) not in busy)
        # 2026-12-06: this was min(6, heavy_busy + heavy_left) alone, and it did not hold: the driver takes its next run
        # the moment one ends, before this loop sees the end, so once heavy_left was 0 every finished run let a rep 2 or 3
        # start, and all 54 SEA-AD runs ran. With nothing wanted left, the cap must be 0.
        cap = min(6, heavy_busy + heavy_left) if heavy_left else 0
        gb = free_gb()
        cap = 0 if gb < 8 else min(cap, 2) if gb < 12 else cap
        if cap != last:
            (m.OUT / "heavy_slots").write_text(str(cap))
            last = cap
        unwanted = [k for k in busy if k[1] == "seaad" and k[3] > 1]
        if unwanted:
            print(time.strftime("%T"), "unwanted run started (a race):", unwanted, flush=True)
        if not todo and not busy:
            idle += 1
            if idle >= 90:
                m.log("TRIM: every wanted run is scored and none is in flight; ending the driver so the chain collects")
                os.kill(pid, 15)
                return
        else:
            idle = 0
        time.sleep(2)


if __name__ == "__main__":
    main()
