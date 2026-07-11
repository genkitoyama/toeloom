"""toeloom — weave TouchDesigner .toe files from declarative JSON specs.

The spec (a plain dict / JSON file) is the stable interface; everything that
knows about the undocumented `.toe.dir` text format lives behind it. TD is
needed only for expand/collapse (official CLIs) and for verification runs.
"""
__version__ = "0.1.0"
