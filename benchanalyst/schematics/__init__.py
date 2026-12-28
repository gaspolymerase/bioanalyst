"""Scientific schematics: experiment designs, gene and protein maps, working models and concept figures, drawn from a
declarative spec (spec.py) by deterministic layouts, in any style (styles.py), from a parametric element library
(glyphs.py). The spec is the logic of the figure; the SVG it renders keeps every element apart and editable.

    render(spec, style=None) -> {"svg", "boxes", "problems", "checks", "spec"}      (render.py)
"""


# `render` here is the function, whichever of the package or its module of the same name is imported first
from .render import render  # noqa: E402,F401
