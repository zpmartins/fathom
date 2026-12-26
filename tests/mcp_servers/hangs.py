"""An MCP server that never answers: it records its pid, then reads stdin until EOF."""

import os
import sys

with open(os.environ["FAKE_LOG"], "w", encoding="utf-8") as fh:
    fh.write(str(os.getpid()))

for _ in sys.stdin:
    pass
