#!/bin/bash
# Take a full copy of the public record (the D1 database) to a dated SQL file, and keep the last 14.
#   server/tools/backup.sh [DIR]        (default: backups/ beside this server folder)
# Needs a Cloudflare token (Workers Scripts + D1): in CLOUDFLARE_API_TOKEN, or in the file named by TOKEN_FILE.
# The copy is everything needed to rebuild the record elsewhere: `wrangler d1 execute <db> --file <copy>`.
set -euo pipefail
cd "$(dirname "$0")/.."
DIR=${1:-$PWD/../backups}
mkdir -p "$DIR"
[ -n "${CLOUDFLARE_API_TOKEN:-}" ] || export CLOUDFLARE_API_TOKEN="$(tr -d '\n\r ' < "${TOKEN_FILE:?set CLOUDFLARE_API_TOKEN or TOKEN_FILE}")"
export CLOUDFLARE_ACCOUNT_ID=$(npx wrangler whoami 2>/dev/null | grep -oE '[0-9a-f]{32}' | head -1)
OUT="$DIR/openeve-$(date -u +%Y%m%d-%H%M).sql"
npx wrangler d1 export openeve --remote --output "$OUT" > /dev/null 2>&1
[ -s "$OUT" ] || { echo "backup failed: nothing written" >&2; exit 1; }
gzip -f "$OUT"
ls -1t "$DIR"/openeve-*.sql.gz | tail -n +15 | xargs -r rm -f
echo "$OUT.gz $(du -h "$OUT.gz" | cut -f1)"
