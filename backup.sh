#!/usr/bin/env bash
# پشتیبان‌گیری روزانه از فایل‌های داده ربات «لولو خرخره» (@KarVaZendegiBot)
# هر اجرا یک فایل tar.gz تاریخ‌دار در پوشه backups/ می‌سازد و فقط ۱۴ نسخه آخر را نگه می‌دارد.
# اجرا دستی:  ./backup.sh
# اجرای خودکار: تایمر systemd به نام karvazendegi-backup.timer (هر روز ساعت ۰۴:۳۰)
set -euo pipefail

BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="$BASE/backups"
mkdir -p "$DEST"

STAMP="$(date +%Y-%m-%d_%H%M%S)"
OUT="$DEST/backup-$STAMP.tar.gz"

cd "$BASE"
FILES=()
for f in settings.json state.json pending.json published.json users.json; do
  [ -f "$f" ] && FILES+=("$f")
done

if [ "${#FILES[@]}" -eq 0 ]; then
  echo "no data files found, nothing to back up" >&2
  exit 1
fi

tar -czf "$OUT" "${FILES[@]}"

# نگه‌داشتن فقط ۱۴ نسخه آخر (بر اساس زمان تغییر، تازه‌ترین‌ها می‌مانند)
ls -1t "$DEST"/backup-*.tar.gz 2>/dev/null | tail -n +15 | while read -r old; do
  rm -f "$old"
done

echo "backup written: $OUT (${FILES[*]})"
