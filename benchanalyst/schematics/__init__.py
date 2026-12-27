"""Scientific schematics: experiment designs, gene and protein maps, working models and concept figures, drawn from a
declarative spec (spec.py) by deterministic layouts, in any style (styles.py), from a parametric element library
(glyphs.py). The spec is the logic of the figure; the SVG it renders keeps every element apart and editable.

    render(spec, style=None) -> {"svg", "boxes", "problems", "checks", "spec"}      (render.py)
"""


def render(spec, style=None, **kw):
    from .render import render as _render
    return _render(spec, style, **kw)
