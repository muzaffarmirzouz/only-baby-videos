#!/bin/zsh
# Har kuni: YouTube'da ochilgan haftalik epizod va Shorts'larni Instagram'ga Reel qilib joylaydi.
# launchd: ~/Library/LaunchAgents/uz.onlybaby.instagram.plist. Log: output/instagram.log
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
cd "$(dirname "$0")/.." || exit 1
mkdir -p output
{
  echo "=== $(date) ==="
  for i in {1..90}; do curl -s -m 10 -o /dev/null https://graph.facebook.com && break; sleep 10; done  # Wi-Fi kutamiz
  git pull -q --rebase --autostash origin main
  caffeinate -i .venv/bin/python -u -W ignore main.py --instagram-due
  echo "=== tugadi: $? ==="
} >> output/instagram.log 2>&1
