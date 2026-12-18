#!/usr/bin/env bash
# Installs skillcheck and every scanner it can drive, each in its own isolated environment.
# Usage: scripts/install-tools.sh
set -euo pipefail
cd "$(dirname "$0")/.."
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv tool install --force --python 3.13 .
uv tool install --upgrade cisco-ai-skill-scanner
uv tool install --upgrade --python 3.13 skillspector
uv tool install --upgrade skillguard-cli
uv tool install --upgrade skillscan
uv tool install --upgrade skills-ref
uv tool install --upgrade --python 3.13 skillevaluator
uv tool update-shell || true
echo; echo "Done. Open a new terminal and run: skillcheck tools"
