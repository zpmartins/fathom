#!/bin/sh
# Start `fathom serve` on a fresh `fathom demo` vault for the end-to-end checks.
# Everything lives in web/e2e/.home (deleted first). No model is called:
# search is set to keyword only, so not even an embedding model is asked.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
root="$here/.home"
rm -rf "$root"
mkdir -p "$root"
export FATHOM_HOME="$root/.fathom"
unset FATHOM_VAULT
cd "$here/../.."
uv run --locked fathom demo --vault "$root/FathomDemo" >/dev/null
sed -i.bak 's/^  embedding_profile: embedding$/  embedding_profile: null/' "$FATHOM_HOME/config.yaml"
grep -q '^  embedding_profile: null$' "$FATHOM_HOME/config.yaml"
exec uv run --locked fathom serve --port "${E2E_PORT:-8799}"
