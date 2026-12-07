"""matplotlib's first font-cache build on macOS 27 (benchanalyst/__init__.py): system_profiler's font listing has no
"_items" there, so a fresh install failed every figure with KeyError. The package answers that one listing with no
fonts; every other subprocess call passes through."""

import plistlib
import subprocess
import sys

import pytest

import benchanalyst  # noqa: F401  (installs the guard)


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")
def test_the_font_listing_has_items_and_other_calls_pass_through():
    d, = plistlib.loads(subprocess.check_output(["system_profiler", "-xml", "SPFontsDataType"]))
    assert d["_items"] == []
    assert subprocess.check_output(["echo", "ok"]).strip() == b"ok"


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS only")
def test_a_fresh_font_cache_builds(tmp_path):
    code = ("import benchanalyst, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt; "
            "plt.plot([1, 2]); plt.savefig(r'%s')" % (tmp_path / "x.png"))
    r = subprocess.run([sys.executable, "-c", code], env={"MPLCONFIGDIR": str(tmp_path), "PATH": "/usr/bin:/bin"},
                       capture_output=True, text=True, cwd=tmp_path, timeout=300)
    assert r.returncode == 0, r.stderr[-800:]
    assert (tmp_path / "x.png").exists() and list(tmp_path.glob("fontlist-*.json"))
