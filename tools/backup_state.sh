#!/bin/bash
# Snapshot every outing's state.json and export.json into a separate local git repo, committing only on change.
# state.json holds the owner's review work (box corrections, species fixes, counts, eBird photo picks) and is in
# no other backup. Photos, previews, thumbs, zips and outings/_uploads are never copied.
# Usage: tools/backup_state.sh [backup repo dir]   (default: ../birdlist-state-backup next to this repo)
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$HERE/outings"
DEST="${1:-${BIRDLIST_BACKUP:-$(dirname "$HERE")/birdlist-state-backup}}"

mkdir -p "$DEST"
[ -d "$DEST/.git" ] || git -C "$DEST" init -q

mkdir -p "$DEST/outings"
for d in "$SRC"/*/; do
  id="$(basename "$d")"
  [ "$id" = "_uploads" ] && continue
  [ -f "$d/state.json" ] || continue
  mkdir -p "$DEST/outings/$id"
  for f in state.json export.json; do
    # cp to a temp name, then mv: a half-copied file never lands in the repo
    [ -f "$d/$f" ] && cp -p "$d/$f" "$DEST/outings/$id/.$f.tmp" && mv -f "$DEST/outings/$id/.$f.tmp" "$DEST/outings/$id/$f"
  done
done

cd "$DEST"
git add -A outings
if git diff --cached --quiet; then
  echo "backup: no changes"
else
  git -c user.name="birdlist backup" -c user.email="birdlist-backup@localhost" \
    commit -q -m "state snapshot $(date '+%Y-%m-%d %H:%M:%S')"
  echo "backup: committed $(git rev-parse --short HEAD) ($(git show --stat --format= HEAD | tail -1))"
fi
if git remote | grep -q .; then
  git push -q || echo "backup: push failed (committed locally)" >&2
fi
