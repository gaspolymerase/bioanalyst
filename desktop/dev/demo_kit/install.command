#!/bin/bash
# Double-click in Finder. First time: unzips the kit to ~/benchanalyst-demo and installs it (needs internet, a few
# minutes). When this OneDrive copy is newer than the one installed: updates the code and scripts in place (the data
# and every analysis stay). Every time: starts BenchAnalyst and opens it in the browser. Close this window to stop it.
cd "$(dirname "$0")"
SRC="$PWD/benchanalyst-demo.zip"
DEST="$HOME/benchanalyst-demo"
new=$(unzip -p "$SRC" benchanalyst-demo/VERSION 2>/dev/null)
if [ ! -d "$DEST" ]; then
  echo "Unzipping the kit to ~/benchanalyst-demo ..."
  (cd "$HOME" && unzip -q "$SRC") || { echo "Could not unzip $SRC (is it downloaded from OneDrive?)"; read -r -p "Press Return to close"; exit 1; }
elif [ -n "$new" ] && [ "$new" != "$(cat "$DEST/VERSION" 2>/dev/null)" ]; then
  echo "Updating the kit's code and scripts to $new (data and analyses kept) ..."
  (cd "$HOME" && unzip -q -o "$SRC" 'benchanalyst-demo/VERSION' 'benchanalyst-demo/BUILD_ROOT' 'benchanalyst-demo/*.sh' \
     'benchanalyst-demo/*.py' 'benchanalyst-demo/README.md' 'benchanalyst-demo/benchanalyst-code.tar.gz')
  # new datasets and their analyses; nothing already on this laptop is overwritten
  (cd "$HOME" && unzip -q -n "$SRC" 'benchanalyst-demo/data/*' 'benchanalyst-demo/home/*' 2>/dev/null)
  rm -f "$DEST/benchanalyst/project/.venv/bin/benchanalyst"      # makes setup.sh run again below
fi
cd "$DEST" || exit 1
xattr -dr com.apple.quarantine . 2>/dev/null
if [ ! -x benchanalyst/project/.venv/bin/benchanalyst ]; then
  bash setup.sh || { read -r -p "Setup failed (see above). Press Return to close"; exit 1; }
fi
bash start.sh
