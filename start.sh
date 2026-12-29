#!/bin/sh
# Opens unhand on macOS and Linux. The first run installs uv (https://docs.astral.sh/uv) if it is missing,
# and uv brings Python and the packages into its own folder. Nothing else has to be installed.
set -e
command -v uvx >/dev/null 2>&1 || PATH="$HOME/.local/bin:$PATH"
command -v uvx >/dev/null 2>&1 || curl -LsSf https://astral.sh/uv/install.sh | sh
exec uvx --python 3.12 --from "unhand[pdf] @ https://github.com/smhndz/unhand/archive/refs/heads/main.zip" unhand "$@"
