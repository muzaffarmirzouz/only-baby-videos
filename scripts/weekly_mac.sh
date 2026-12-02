#!/bin/zsh
# Haftalik epizod — Mac'da har dushanba 10:00 da launchd ishga tushiradi (~/Library/LaunchAgents/uz.onlybaby.weekly.plist).
# Mac o'sha paytda uxlab yotgan bo'lsa, uyg'onganda ishga tushadi. Qo'lda ham ishga tushirsa bo'ladi: scripts/weekly_mac.sh
# Log: output/weekly.log
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
cd "$(dirname "$0")/.." || exit 1
mkdir -p output
{
  echo "=== $(date) ==="
  git pull -q --rebase --autostash origin main
  caffeinate -i .venv/bin/python -W ignore main.py --weekly
  echo "=== tugadi: $? ==="
} >> output/weekly.log 2>&1
