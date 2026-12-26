"""Fathom's core. Importing any part of it turns LangChain's own monitoring
switch off for the process, so ``LANGSMITH_TRACING=true`` left in a shell never
sends a vault anywhere: only the owner's ``tracing:`` setting does
(``fathom.core.tracing``, F-051). It is here because many modules call tools
and models, and forgetting one would leak."""

import langsmith

langsmith.configure(enabled=False)
