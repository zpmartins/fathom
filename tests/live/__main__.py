"""``uv run python tests/live``: run the real-model checks (see README.md)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from live.runner import main

sys.exit(main())
