#!/usr/bin/env bash
# Mac mode installer (spec 11.5). Works out the repository folder from this script's location.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LABEL="uk.co.webstudiolab.racepred.tick"
PLIST_SRC="$REPO/mac/$LABEL.plist"
PLIST_DST="$HOME/Library/LaunchAgents/$LABEL.plist"

echo "Repository: $REPO"

PY="$(command -v python3.12 || true)"
if [ -z "$PY" ]; then
  echo "Python 3.12 is required. Install it with: brew install python@3.12" >&2
  exit 1
fi
if command -v brew >/dev/null 2>&1 && ! brew list libomp >/dev/null 2>&1; then
  echo "Installing libomp (needed by LightGBM)..."
  brew install libomp
fi

"$PY" -m venv "$REPO/.venv"
"$REPO/.venv/bin/pip" install --quiet --upgrade pip
"$REPO/.venv/bin/pip" install --quiet -r "$REPO/requirements.txt"

mkdir -p "$HOME/Library/Logs/racepred" "$HOME/Library/LaunchAgents"
sed -e "s|__REPO__|$REPO|g" -e "s|__HOME__|$HOME|g" "$PLIST_SRC" > "$PLIST_DST"

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST_DST"

cat <<MSG

Mac mode is installed. It runs every 15 minutes and logs to ~/Library/Logs/racepred/.

Next steps:
1. Create $REPO/.env containing your R2 read and write keys:
     R2_ACCOUNT_ID=...
     R2_ACCESS_KEY_ID=...
     R2_SECRET_ACCESS_KEY=...
     R2_BUCKET=racepred
2. In System Settings, Battery (or Energy), stop the Mac sleeping on power adapter during racing hours.
3. In GitHub, Actions tab, disable the daily, prices and backfill workflows.

To remove Mac mode: launchctl bootout gui/$(id -u)/$LABEL && rm "$PLIST_DST"
MSG
