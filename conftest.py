"""Make the framework packages importable from a source checkout.

The framework lives under ``framework/`` so it can be released separately. The
monorepo test run puts its package roots on sys.path; installed users get the
same imports from the wheels.
"""

from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
for relative in ("framework/kernel", "framework/runtime", "framework/contracts"):
    path = str(ROOT / relative)
    if path not in sys.path:
        sys.path.insert(0, path)
