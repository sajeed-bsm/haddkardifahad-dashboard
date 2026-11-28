#!/usr/bin/env bash
set -euo pipefail
cd /home/sajeed/projects/haddkardifahad-dashboard
export PATH="/home/sajeed/.claude-personal/skills/stream-clips/.venv/bin:/home/sajeed/.nvm/versions/node/v26.1.0/bin:$PATH"
git pull --rebase --autostash >/dev/null 2>&1 || true
python3 scripts/update_yt_data.py
if ! git diff --quiet data.json; then
  git add data.json
  git commit -m "chore: manual instant YouTube stats refresh"
  git push
  echo "Pushed fresh data.json to GitHub Pages!"
else
  echo "No changes in data.json."
fi
