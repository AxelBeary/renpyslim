#!/usr/bin/env bash
set -euo pipefail
python3 -m PyInstaller --noconfirm RenPySlim.spec
tar -czf dist/RenPySlim-linux-x86_64.tar.gz -C dist RenPySlim RenPySlim-cli
echo "Built dist/RenPySlim-linux-x86_64.tar.gz"
