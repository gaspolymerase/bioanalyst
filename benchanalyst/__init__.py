"""BenchAnalyst: raw wet-lab data analysis on the lab's own machine.

A local model decides what to run; the assay modules compute every number;
the verifier and the citation checker keep the report tied to those numbers.
"""

__version__ = "0.1.2"


def _macos_font_listing():
    """matplotlib (3.11) builds its font cache, the first time it draws on a computer, from `system_profiler -xml
    SPFontsDataType`, and reads that plist's "_items". On macOS 27 the plist has no "_items", so the build raises
    KeyError and every figure fails on a fresh install (a laptop with an older cache never sees it). The listing is
    answered with no extra fonts instead: matplotlib still scans the macOS font folders, and its own fonts are bundled.
    It also skips system_profiler's ~20 s on that first figure. Every other subprocess call passes through unchanged."""
    import subprocess
    import sys
    if sys.platform != "darwin" or getattr(subprocess.check_output, "_ba_fonts", False):
        return
    real = subprocess.check_output

    def check_output(cmd, *args, **kwargs):
        if isinstance(cmd, (list, tuple)) and cmd[:1] == ["system_profiler"] and "SPFontsDataType" in cmd:
            import plistlib
            return plistlib.dumps([{"_items": []}])
        return real(cmd, *args, **kwargs)

    check_output._ba_fonts = True
    subprocess.check_output = check_output


_macos_font_listing()
