"""Test package marker.

Do not add a ``sys.path`` shim here: ``python -m unittest discover -s tests``
does not execute this file. The suite instead relies on the per-checkout
virtualenv documented in AGENTS.md so that ``forktree`` resolves inside the
checkout under test. The import-root guard lives in ``test_import_root.py``.
"""
