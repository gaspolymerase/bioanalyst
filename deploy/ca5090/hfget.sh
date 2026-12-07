#!/bin/bash
# hfget.sh REPO SHA DEST: download every file of a Hugging Face repo at one revision with curl, check each size against
# the API's, and make the folder readable by the grading account (umask 022, no group/world write), as a5-models asks.
set -euo pipefail
umask 022
repo=$1 sha=$2 dest=$3
mkdir -p "$dest"
curl -sf "https://huggingface.co/api/models/$repo/revision/$sha?blobs=true" | python3 -c '
import json,sys
for s in json.load(sys.stdin)["siblings"]:
    f=s["rfilename"]
    if f.startswith("assets/") or f.endswith((".png",".jpg")): continue
    print(f, s.get("size") or 0)' > "$dest/.files"
while read -r f size; do
  mkdir -p "$dest/$(dirname "$f")"
  have=$(stat -c %s "$dest/$f" 2>/dev/null || echo -1)
  [ "$have" = "$size" ] && continue
  for try in 1 2 3 4; do
    curl -sfL -C - -o "$dest/$f" "https://huggingface.co/$repo/resolve/$sha/$f" && break
    echo "retry $try: $f"; sleep 10
  done
  have=$(stat -c %s "$dest/$f" 2>/dev/null || echo -1)
  [ "$have" = "$size" ] || { echo "SIZE MISMATCH $f: $have != $size"; exit 1; }
done < "$dest/.files"
rm -f "$dest/.files"
echo "$repo@$sha" > "$dest/.source"
chmod -R go-w "$dest"; chmod -R a+rX "$dest"
echo "DONE $repo -> $dest ($(du -sh "$dest" | cut -f1))"
