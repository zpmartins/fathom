"""An MCP server that exits with status 3 at once (for failure-isolation tests)."""

import sys

sys.exit(3)
