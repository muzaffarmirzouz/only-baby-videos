#!/bin/zsh
# Haftalik epizod — Mac'da har juma 10:00 da launchd ishga tushiradi (~/Library/LaunchAgents/uz.onlybaby.weekly.plist).
# Mac o'sha paytda uxlab yotgan bo'lsa, uyg'onganda ishga tushadi. Qo'lda ham ishga tushirsa bo'ladi: scripts/weekly_mac.sh
# Uyg'ongandan keyin Wi-Fi darhol ulanmaydi: avval internetni kutadi, xato bo'lsa 3 martagacha qayta urinadi
# (tayyor kliplar saqlanadi, qayta pul ketmaydi).
# Log: output/weekly.log
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
cd "$(dirname "$0")/.." || exit 1
mkdir -p output

online() { curl -s -m 10 -o /dev/null https://api.telegram.org && curl -s -m 10 -o /dev/null https://github.com; }

wait_online() {
  for i in {1..90}; do   # 90 × 10 s = 15 daqiqa
    online && return 0
    sleep 10
  done
  return 1
}

{
  echo "=== $(date) ==="
  code=1
  for attempt in 1 2 3; do
    if wait_online; then
      git pull -q --rebase --autostash origin main
      caffeinate -i .venv/bin/python -u -W ignore main.py --weekly
      code=$?
      [ $code -eq 0 ] && break
      echo "--- urinish $attempt xato ($code), 20 daqiqadan keyin qayta ---"
    else
      echo "--- urinish $attempt: internet yo'q, 20 daqiqadan keyin qayta ---"
    fi
    [ $attempt -lt 3 ] && caffeinate -i sleep 1200
  done
  echo "=== tugadi: $code ==="
} >> output/weekly.log 2>&1
