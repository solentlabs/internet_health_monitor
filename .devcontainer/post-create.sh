#!/bin/bash
# Post-create setup for dev container
# This runs once when the container is first created

set -e

echo "📦 Installing Python dependencies..."
pip install --root-user-action=ignore -r requirements-dev.txt

# No git hooks here: .git is shared with the host, whose hooks run tools
# from its .venv. Commit from Local mode (docs/GETTING_STARTED.md).
echo "✅ Dev environment ready! Ctrl+Shift+P → 'Tasks: Run Task' lists the tasks."
