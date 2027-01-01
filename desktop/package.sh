#!/bin/sh
# Build the BioAnalyst installer: BioAnalyst.app and a .dmg that hold no Python. Each holds a small kit in the app's
# resources (env/: uv, the project's pyproject.toml, uv.lock and benchanalyst package, manifest.json), from which
# the app sets up Python and exactly the locked packages on its first start (src-tauri/src/setup.rs).
#
#   desktop/package.sh            # -> desktop/src-tauri/target/release/bundle/{macos,dmg}/
#
# UV_BIN picks the uv that goes into the kit (default: the uv on PATH), BIOANALYST_PYTHON the Python version
# (default 3.13.7, the one the evaluated versions ran on). The app is signed ad hoc only: macOS asks before its first
# open (Privacy & Security > Open Anyway). Files are taken from the working tree as git lists them.
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
tauri="$root/desktop/src-tauri"
kit="$tauri/target/installer-kit/env"
uv_bin=${UV_BIN:-$(command -v uv)}
python=${BIOANALYST_PYTHON:-3.13.7}

echo "checking that uv.lock matches pyproject.toml"
(cd "$root" && "$uv_bin" lock --check --quiet)

rm -rf "$kit"
mkdir -p "$kit/project"
(cd "$root" && git ls-files -z -- pyproject.toml uv.lock LICENSE benchanalyst \
  | tar --null -T - -cf - | tar -xf - -C "$kit/project")
# BioManager's shared AI (the submodule vendor/biomanager: its packages/biofamily-ai only), which benchanalyst/shared_ai.py
# finds beside the package: Claude Code and Codex, and the AI window's shared scripts
test -f "$root/vendor/biomanager/packages/biofamily-ai/biofamily_ai/__init__.py" \
  || { echo "vendor/biomanager is missing: git submodule update --init"; exit 1; }
mkdir -p "$kit/project/vendor/biomanager"
(cd "$root/vendor/biomanager" && git ls-files -z -- packages/biofamily-ai \
  | tar --null -T - -cf - | tar -xf - -C "$kit/project/vendor/biomanager")
# the commit this kit is built from, so analyses made with the installed app record it (environment.build_stamp)
commit=$(git -C "$root" rev-parse HEAD)
ref=$(git -C "$root" symbolic-ref -q HEAD || git -C "$root" describe --tags --exact-match 2>/dev/null || true)
if git -C "$root" diff --quiet HEAD -- pyproject.toml uv.lock benchanalyst; then dirty=false; else dirty=true; fi
cat > "$kit/project/BUILD_COMMIT.json" <<JSON
{"commit": "$commit", "ref": "$ref", "dirty": $dirty}
JSON
[ "$dirty" = false ] || echo "note: the kit has uncommitted changes (recorded as dirty)"
cp "$uv_bin" "$kit/uv"
chmod 755 "$kit/uv"

version=$(python3 -c 'import sys,tomllib; print(tomllib.load(open(sys.argv[1],"rb"))["project"]["version"])' "$root/pyproject.toml")
lock_sha=$(shasum -a 256 "$root/uv.lock" | cut -d' ' -f1)
uv_version=$("$uv_bin" --version | cut -d' ' -f2)
app_version=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$tauri/tauri.conf.json")
if [ "$version" != "$app_version" ]; then
  echo "pyproject.toml says $version but tauri.conf.json says $app_version" >&2
  exit 1
fi
cat > "$kit/manifest.json" <<JSON
{"version": "$version", "lock_sha256": "$lock_sha", "python": "$python", "uv_version": "$uv_version"}
JSON
cat > "$kit/NOTICE.txt" <<TXT
uv $uv_version (https://github.com/astral-sh/uv), by Astral Software Inc., licensed under MIT or Apache-2.0.
It installs Python $python and the packages pinned in project/uv.lock on BioAnalyst's first start.
TXT
echo "kit: BioAnalyst $version, uv.lock ${lock_sha%"${lock_sha#????????????}"}, Python $python, uv $uv_version"

# the fast file tool (native/, Rust: scan, hash, verified copy and undo), shipped beside the app's executable where
# the shell tells the analysis server to find it (backend.rs native_tool); Tauri wants the target triple in its name
triple=$(rustc -vV | sed -n 's/^host: //p')
(cd "$root/native" && cargo build --release --quiet)
mkdir -p "$tauri/binaries"
cp "$root/native/target/release/ba-native" "$tauri/binaries/ba-native-$triple"

cd "$tauri"
cargo tauri build --config tauri.installer.conf.json
app="$tauri/target/release/bundle/macos/BioAnalyst.app"
test -f "$app/Contents/Resources/env/project/uv.lock"
test -x "$app/Contents/MacOS/ba-native"
codesign --verify --deep --strict "$app"

# the disk image: the app and a link to Applications (made here: Tauri's DMG step drives Finder with AppleScript,
# which needs a logged-in session and an Automation permission)
# one name for every version, so releases/latest/download/<name> always gets the newest (the website links to it)
case $(uname -m) in arm64) chip=AppleSilicon ;; *) chip=Intel ;; esac
dmg="$tauri/target/release/bundle/dmg/BioAnalyst-macOS-$chip.dmg"
stage="$tauri/target/installer-dmg"
rm -rf "$stage" "$dmg"
mkdir -p "$stage" "$(dirname "$dmg")"
cp -R "$app" "$stage/"
ln -s /Applications "$stage/Applications"
hdiutil create -quiet -volname "BioAnalyst $version" -srcfolder "$stage" -format UDZO -fs HFS+ "$dmg"
rm -rf "$stage"
ls -lh "$dmg"
