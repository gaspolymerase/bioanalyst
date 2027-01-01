# BioAnalyst desktop

A macOS app (Tauri v2, Rust) around the BioAnalyst analysis server. The Python package still
computes every number; the app starts and supervises it, and gives it a proper interface:
a sidebar of analyses, a run view (live agent steps, the agent's questions answered inline,
findings and refused samples, the report with clickable citations, figures, files), one floating AI
window (questions about the page you are on; on Home, questions across the lab answered from the knowledge base with
clickable citations; a review checkpoint as a proposal card), conflicts across experiments, and settings.
The window's text, attachment and proposal-card drawing is shared with BioManager's AI panel (`biofamily-ai`, in the
`vendor/biomanager` submodule, served at `/app/ai/`).

Everything stays on the machine: the interface is local files (no CDN, fonts or analytics) under
a strict Content-Security-Policy, the server binds 127.0.0.1 only, and the local model must be on this machine or the
lab network (other endpoints and port 30000 are refused). The one exception is the scientist's own choice: with Claude
Code or Codex picked in Settings › Model, the analysis is sent to Anthropic or OpenAI through that CLI's own sign-in,
and the app says so beside the choice.

## Build and run

Once, from the repository's root:

```sh
uv sync --frozen --all-extras          # .venv with exactly the locked versions (or deploy/setup_env.sh)
cargo install tauri-cli --version "^2" --locked
```

For an environment outside the repository, where the app also looks (`~/.bioanalyst/venv`):

```sh
UV_PROJECT_ENVIRONMENT=~/.bioanalyst/venv uv sync --frozen --all-extras    # from the repository's root
```

Settings › About › Environment shows Python and BioAnalyst, the lock's sha256 and whether the installed packages
match it (with the differences), the extras and backends present, the CellTypist models found, and the `uv sync`
command that fixes a mismatch (shown to copy; the app installs nothing).

Then, from `desktop/src-tauri/`:

```sh
cargo tauri build      # -> target/release/bundle/macos/BioAnalyst.app
cargo tauri dev        # a debug build with the same interface
cargo clippy --all-targets -- -D warnings
cargo test             # path checks, zip export, settings, log tail, health probe
```

No Node and no build step for the interface: `ui/` (`index.html`, twelve stylesheets from `tokens.css` to `home.css`, `app.js`) is served
as it is.

### The installer

```sh
desktop/package.sh     # -> src-tauri/target/release/bundle/macos/BioAnalyst.app and bundle/dmg/BioAnalyst-macOS-AppleSilicon.dmg
```

`package.sh` checks that `uv.lock` matches `pyproject.toml` and that the app's version is the package's, then puts a
kit in the app's resources (`tauri.installer.conf.json` adds it; `src-tauri/target/installer-kit/env/`): the `uv`
binary (`UV_BIN`, default the one on PATH), the project as git lists it (`pyproject.toml`, `uv.lock`, `LICENSE`,
`benchanalyst/`), `BUILD_COMMIT.json` (the commit, its ref, and whether those files had uncommitted changes) and
`manifest.json` (version, the lock's sha256, the Python version: `BIOANALYST_PYTHON`, default 3.13.7). The app is
signed ad hoc; the disk image is made with `hdiutil` (Tauri's own DMG step drives Finder with AppleScript, which
needs an Automation permission).

The disk image's name has no version (`BioAnalyst-macOS-AppleSilicon.dmg`, `-Intel` on an Intel Mac), so
`releases/latest/download/BioAnalyst-macOS-AppleSilicon.dmg` always gets the newest; biomanager.org/bioanalyst links
to it. Release it from the tag's clean checkout (the kit records the commit): `gh release create v<version>
--verify-tag --notes-file <CHANGELOG's section> <the dmg>`.

On a start with no environment of the scientist's own (BENCHANALYST_VENV, the setting, a `.venv` above the app), an
installer build (`src/setup.rs`) compares `~/.bioanalyst/venv/setup.json` with its kit. When they differ it copies uv
to `~/.bioanalyst/bin` (without the download's quarantine flag) and the project to `~/.bioanalyst/app/<version>-<lock>/`
(uv builds the package there, so it must be writable; it is installed editable, so `environment.find_lock` finds the
lock beside it), then runs `uv python install --no-bin <python>` and
`uv sync --frozen --all-extras --python <python> --project …` with `UV_PROJECT_ENVIRONMENT=~/.bioanalyst/venv`,
`UV_PYTHON_INSTALL_DIR=~/.bioanalyst/python`, `UV_PYTHON_PREFERENCE=only-managed`, `UV_NO_CONFIG=1` and uv's cache in
`~/Library/Caches/org.biomanager.bioanalyst/uv`. Meanwhile the backend's status is `installing`, with the step and
uv's latest line (`setup` in `backend_info`), which the interface shows (`renderSetup` in `ui/app.js`); every uv line
goes to the backend log. `setup.json` is written last, so an interrupted setup runs again. Quitting the app stops uv.

Checked (2026-12-16) by copying the app out of the disk image and starting it with `HOME` set to an empty folder:
setup and first server answer in 22 s with uv's cache warm; a second start 5 s with no setup; a changed kit
re-synced in 2 s and removed the old project copy; with the network blocked (a dead proxy) the setup stopped at
Python with the offline sentence; Settings' environment check reported the installed set equal to `uv.lock`
(107 packages).

The app finds the Python environment in this order: `BENCHANALYST_VENV`, the path set in
Settings, `.venv` in the repository (where the app was built, or above the .app), `~/.bioanalyst/venv`.
Its data folder is `BENCHANALYST_HOME`, the Settings value, or `~/.bioanalyst`, the same
default as `bioanalyst web`, so both see the same runs and lab knowledge base. Settings are in
`~/Library/Application Support/org.biomanager.bioanalyst/settings.json`; the server's log is
`~/Library/Logs/org.biomanager.bioanalyst/backend.log` (Settings shows its tail).

## Architecture

```
BioAnalyst.app (Rust, Tauri v2)                         Python (.venv)       
+-------------------------------------------+          +-------------------------------------+
| webview: ui/ (HTML/CSS/JS, CSP 'self')    |  fetch   | benchanalyst web --port P            |
|   fetch http://127.0.0.1:P/api/...  ------+--------->|   FastAPI (web.py), 127.0.0.1 only   |
|   invoke(...) for dialogs, folders        |  token   |   agent threads, verifier, KB, chat  |
|   listen("runs-changed", "backend-state") |          |   writes runs/<id>/... files         |
+-------------------------------------------+          +-------------------------------------+
| backend.rs  supervisor: spawn, health,    |  spawn/  |                 ^
|             restart, stop (process group) |  signals |                 | file events
| watch.rs    FSEvents on <home>/runs ------+----------+-----------------+
| commands.rs dialogs, open folder, export  |
+-------------------------------------------+
```

What Rust does, and why it is there rather than in Python or JavaScript:

- **Process supervision** (`backend.rs`). Picks a free 127.0.0.1 port, starts
  `python -m benchanalyst.cli web` from the venv in its own process group with its output appended
  to the log file (no copying through the app), probes `/api/health` until it answers, then sleeps.
  A waiter thread blocks in `wait()` on the child, so a crash is seen at once; the server is
  restarted with backoff (0.5 s doubling), and five crashes in a minute stop the retries and show the
  log's last line in the interface. On quit the group gets SIGTERM, then SIGKILL after 4 s. The
  server is started with `--parent-pid`, so if the app is killed outright the server exits by
  itself within a second: no orphans either way.
- **Watching the runs folder** (`watch.rs`). A running analysis writes `trajectory.jsonl` each turn,
  `job.json` on every status change (including when the agent is waiting for an answer) and
  `report.md`/`meta.json` at the end. The watcher debounces those events (250 ms), maps them to run
  IDs and emits `runs-changed`; the interface refetches only the run on screen and the sidebar. In
  the app there is no polling; in a plain browser the same page falls back to polling.
- **Native file handling** (`commands.rs`). File and folder dialogs for new analyses (the paths go
  to `POST /api/runs/local`, which hard-links the files into a staging folder instead of uploading
  gigabytes through HTTP; a folder without a separate sheet is analyzed in place), "Open folder"
  in Finder, export of a run folder as a .zip written in Rust, and "Save reproduce.py". Every path
  the interface names is checked to stay inside a run folder.
- **A per-launch token.** Rust makes a random token and gives it to the server in the environment
  (not on the command line, which `ps` shows) and to the interface over IPC. Every
  state-changing API call must carry it; CORS allows only the app's own origin; the server rejects
  Host headers other than 127.0.0.1/localhost (DNS rebinding).
- **Getting attention** (`attention.rs`). When an analysis the scientist is not looking at needs an answer,
  finishes or stops (`ui/attention.js` decides, from the `runs-changed` refreshes), `request_attention` bounces the
  Dock icon once (flashes the taskbar button on Windows; nothing while the window is in front),
  `set_attention_badge` puts the number of analyses waiting for an answer on the Dock icon, and `bring_to_front`
  raises the window when Settings › Notifications says "Notify and bring to front" (the default is "Notify").
  Core window APIs only.

  Native notifications are not in this build: they need the official notification plugin, which is not a
  dependency yet. To add it: `tauri-plugin-notification = "2"` in `Cargo.toml`,
  `.plugin(tauri_plugin_notification::init())` in `lib.rs`, and `"notification:default"` in
  `capabilities/default.json`. `withGlobalTauri` then exposes `window.__TAURI__.notification`, which `ui/attention.js`
  already uses (`isPermissionGranted`, `requestPermission`, `sendNotification`). The plugin reports no clicks on
  desktop; clicking a notification brings the app forward, and the interface opens the analysis the notification
  named when the window gains focus within two minutes of it.

The numerics (FlowKit/flowio, scanpy, the ELISA fit, IHC) and the agent loop are untouched.

## Links (`src/links.rs`, `Info.plist`)

`Info.plist` (merged into the bundle's by the Tauri bundler) registers the `bioanalyst` URL scheme. A notebook page sent
back to BioManager carries `bioanalyst://run/<id>?experiment=<BioManager id>&server=<address>`; macOS hands it to the
app as `RunEvent::Opened`, also when it starts the app for it. `links.rs` keeps the link (state managed before setup, so
one that arrives first is not lost), emits `open-link` and brings the window forward; the interface takes the links
with `take_links` once its server answers and opens each (`openLink` in `ui/biomanager.js`): the run when it was made
here from that experiment of that BioManager (run ids are only unique on one computer), otherwise the experiment's
folder here, or the experiment in the BioManager list. Checked with the bundled debug app: a link that started it
opened the run; one sent to it while open, for a run made elsewhere, opened the experiment's folder.

The window opens no second window (no new-window handler), so links with `target="_blank"` did nothing; `ui/app.js`
now sends every http(s) link to `open_external`, which opens it in the default browser (http and https only).

## Backend changes (`benchanalyst/web.py`, `cli.py`)

The existing API and the browser page at `/` are unchanged and still work (`benchanalyst web`).
Added, with tests in `tests/test_web.py`:

| Endpoint | For |
| --- | --- |
| `GET /api/health`, `GET/PUT /api/config` | supervisor probe; default model endpoint (checked like any endpoint) |
| `GET /api/check-endpoint` | Settings: does the model answer (same check as `benchanalyst check-endpoint`; refusals reported) |
| `POST /api/runs/local` | start a run on local files/folders (desktop dialogs); optional per-run `base_url`/`model` |
| `GET /api/runs` → `runs` | every run folder with title, status, open/blocking findings (survives restarts via `job.json`) |
| `GET /api/runs/{id}` → extra fields | `report_cited_html` (citations as buttons), `findings`, `excluded`, `critic`, `messages`, step `args`, `files`, ... |
| `GET /api/runs/{id}/artifacts/{artifact_id}` | a cited value with its provenance |
| `GET /api/runs/{id}/archive` | the run folder as a zip (browser) |
| `GET /api/kb/result?cite=` | a cited knowledge-base result with its experiment |
| `POST /api/chat` → `answer_cited_html` | chat answers with clickable `[[kb:...]]` citations |
| `/app/` | this interface, served for browser use and testing, with a CSP |

`benchanalyst web` gained `--cors-origin`, `--parent-pid` and `--ui-dir`, and reads the token from
`BENCHANALYST_WEB_TOKEN`. Clickable citations come from the report as the model wrote it (the
accepted `finish` call in `trajectory.jsonl`), rendered with the same rule as `report.py` and used
only if it matches `report.md` exactly; otherwise the plain report is shown. `md_to_html` no longer
double-escapes code spans (`<LLOQ` showed as `&lt;LLOQ`).

## Checking the interface without a model

```sh
cd project
.venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8790 &
uv run --with playwright playwright install chromium   # once
uv run --with playwright python desktop/dev/screenshots.py --url http://127.0.0.1:8790
```

`demo_server.py` writes synthetic flow data (a planted duplicate file) and an ELISA plate (a bad
replicate), runs scripted analyses through the real tools, verifier and citation checker, files
them in the knowledge base (two cohorts disagree on one mouse, so there is a conflict), and leaves
one run waiting for the scientist's answer. `screenshots.py` drives every view in Chromium,
answers that question, asks both chats, opens citations, checks the endpoint (including a refused
port 30000), fails on any page error or CSP violation, and writes `screenshots/`.

## Design

Design system 2 (`docs/redesign/DESIGN-SYSTEM-2.md`) is the contract. The palette comes from the
app icon (navy enzyme, cerulean ground, pale strands) and lives as tokens in `ui/tokens.css`, light and
dark; Instrument Sans for the interface, Source Serif 4 for reports, Geist Mono only for code, paths
and IDs (all bundled in `ui/fonts/` with their OFL licences). The workspace is the title and the
stage strand (`ui/stagestrand.js`), the stage content with its own scroll, and the docked composer
(`ui/composer.js`: `registerStageHandler`, `setContext`, `onAttachmentsChange`; attachments through
`/api/runs/{id}/attachments`). Raw data is a grid of file previews (`ui/rawdata.js`, previews from
`/api/runs/{id}/rawdata`). The brand marks and the Tauri icons come from `ui/brand/source/` through
`dev/brand_marks.py`. `dev/shell_v2_walkthrough.py` checks the shell against the demo server.

Status lights (`ui/status.js`, styles in `ui/shell.css`) show, in the sidebar, the project and experiment lists and the run
header, what is working (a breathing `--strand` dot; queued: a hollow ring breathing slower), what needs an answer
(an amber bullseye whose ring ripples, with a count on the Inbox or project header), what finished and was not
opened yet (a green check, remembered per run in localStorage), and what stopped (a red square, hollow when it
stopped without an error). A run waiting at a review card, a decide card or an `ask_user` question reports
`needs: {kind, id, title}` in `/api/runs` and `/api/tree`. Alerts (`ui/attention.js`): a toast stack at the top
right, "(n) BioAnalyst" and an amber dot on the favicon, a browser notification while the tab is in the
background (permission asked once, from an in-app prompt), and in the app the Dock bounce and badge above.
`dev/status_walkthrough.py` checks all of it on its own scripted server (`--serve`, port 8824).

Folders (`ui/treefolders.js`, styles in `ui/shell.css`): the Inbox and each project hold folders, with one level of subfolders.
The folder button on a group header makes one; a folder's ⋯ menu renames it, makes a subfolder or deletes it (its
analyses move to its parent, never deleted); an analysis is dragged onto a folder or moved with "Move to folder…" in
its ⋯ menu. Each folder counts its analyses (subfolders included) and shows, amber, how many need an answer. Folders
are names in `<home>/projects.json` (`benchanalyst/projects.py`; `POST/PUT/DELETE /api/tree/folders`,
`PUT /api/tree/move` with `folder_id`): run folders never move. An analysis's files are listed in four collapsible
groups, Tables, Figures, Report and methods, Data and environment (`ui/outputs.js`, in Run details, the Results stage
and the Figures stage), and the export zip, in the browser (`/api/runs/{id}/archive`, `benchanalyst/outputs.py`) and
in the app (`commands.rs`), uses the same folders; the run folder stays as it is.

## Network drives, compute servers and the file tool (`src/storage.rs`, `tunnel.rs`, `connections.rs`)

Settings › Storage and servers (`ui/connections.js`) lists both; settings.json keeps them (`shares`, `servers`).

- **Network drives.** A share is an address (`smb://nas/LabData`, `afp://…`, `nfs://…`, or `\\nas\LabData`). The
  shell lists the network volumes mounted now (`/proc/mounts` and GNOME's gvfs on Linux, `mount` on macOS), says which
  saved share is mounted where, and mounts one with the system's own tool (`osascript -e 'mount volume "…"'` on macOS,
  `gio mount` on Linux); the system asks for the password and keeps it in its keychain, so an address with a password
  in it is refused. Shares marked "At start" are mounted when the app starts. A share remembers where it was mounted, so
  an offline project folder under it (Projects table, experiment page) gets a **Mount** button (`mount_for`).
  Addresses are checked character by character before they reach AppleScript or `gio` (no quotes, no backslashes, no
  `..`, no leading `-`).
- **Compute servers.** A server is a name, an SSH host (`user@gpu01` or a `~/.ssh/config` alias) and the port its model
  server listens on there. **Connect** runs `ssh -N -L 127.0.0.1:LOCAL:127.0.0.1:REMOTE -- host` with
  `BatchMode=yes` (the user's own keys, agent and config; no password is asked for or kept); one thread per tunnel
  reports `connected` once the local port answers, restarts ssh with backoff when the connection drops, and stops on
  errors a retry cannot fix (refused key, unknown host). **Check** runs one fixed command there (`nvidia-smi`, `nproc`,
  memory, `sbatch`, and `curl` of the model port's `/v1/models`). **Use for analyses** points the model endpoint at
  `http://127.0.0.1:LOCAL/v1` (a local address, so the endpoint rules hold), keeps that local port and reconnects at
  start. Checked against a real `sshd` with `cargo test -- --ignored live_` (see `tunnel.rs`).
- **The file tool.** `native/` (`ba-native`, Rust) scans, hashes and copies with verification for the Python server.
  The shell sets `BIOANALYST_NATIVE` to the copy beside its executable (an installer build ships it as a Tauri
  sidecar: `package.sh` builds it and `tauri.installer.conf.json` lists it in `externalBin`), else to
  `native/target/release/ba-native` in a checkout; without it the server uses its Python code.

## Analyses on a lab server (`src/remote.rs`, `backend.rs`; `benchanalyst/web_remote.py`)

Settings › Storage and servers › **Where analyses run** chooses this computer or one of the compute servers
(`settings.engine`; `set_engine` restarts the backend). On a server the supervisor starts BioAnalyst there instead of
here, and everything else in the app stays the same: it talks to that server through one SSH connection.

- **Start.** `ssh` first asks for the remote `$HOME`, then runs one POSIX script (`engine_script`, wrapped as
  `sh -c '…'` so a tcsh or fish login shell runs it too) with
  `-L 127.0.0.1:LOCAL:<home>/.bioanalyst/run/web-<id>.sock`. The server listens on that Unix socket
  (`benchanalyst web --uds`), in a folder only the user can open: on a shared login node anyone can reach a
  `127.0.0.1` port, nobody else can reach that socket. The token goes over ssh's stdin, never on a command line
  (`ps` shows command lines to everyone there). Python is the one saved for the server, else
  `~/.bioanalyst/venv/bin/python`, else `python3`: the first that can `import benchanalyst`. **Check** says whether
  BioAnalyst is installed there and which version.
- **Stop.** `--exit-on-eof`: the server leaves when its stdin closes. The app holds that pipe (`Inner.lifeline`), so
  quitting the app, a dropped connection or a killed `ssh` stops the server and removes its socket; sshd sends no
  hangup to a command without a terminal, so without this the server would outlive the connection.
- **Files.** **Set up…** saves, per server, the Python, where its data goes, and pairs of folders both computers
  see (`/Volumes/LabShare = /mnt/labshare`). A dropped or picked file under such a folder is passed as its path on
  the server (`server_paths`, longest whole-folder match); any other is sent first (`upload_paths`:
  `POST /api/uploads`, then one `PUT /api/uploads/<id>?rel=…` per file, streamed to a `.part` file and renamed, with
  a progress toast) into `<data>/uploads/<id>/`. A project folder must be on a shared folder (or typed as the
  server's path). Exports, "Save reproduce.py" and file links download through the tunnel
  (`/api/runs/<id>/archive`, `/runs/<id>/files/…`); "Open run folder" is hidden. `job.json` and `/api/health`
  record the host an analysis ran on.
- **On a cluster.** When the server is a cluster's login node, Settings › Analysis › Cluster (Slurm) sends the
  heaviest steps (scRNA-seq processing from 150 000 cells, Cellpose and StarDist segmentation) to compute nodes as
  Slurm jobs (`benchanalyst/compute.py`): the job folder is `<run>/.compute/`, Stop cancels the job, and
  `compute.json`, `environment.json` and the methods say which job and node computed what.
- **Checked** with a real `sshd` (`cargo test -- --ignored live_engine_starts_takes_files_and_stops_with_ssh`: start,
  health over the socket, an upload, a request without the token refused, exit when the lifeline drops, a second
  start, a killed `ssh`; no server or socket is left), `tests/test_remote_backend.py`, and the interface with a
  stand-in for the shell (setup dialog, choosing the server, "on hpc" beside Settings, drop: one file mapped, one sent).

## Not done

- No screenshot of the native window here (the session had no screen-recording permission); the
  bundled app was run and checked through its server log: the webview loaded runs over CORS, a
  touched run file produced exactly one refetch of that run, a SIGKILLed server was restarted on a
  new port and the interface reconnected, quitting stopped the server, and killing the app made
  the server exit by itself.
- The app is unsigned (Gatekeeper asks on first open) and not notarized. Built and run on macOS
  only; the code has Linux/Windows branches that were not tried.
- Network drives and compute servers were checked on Linux (unit tests, a real `sshd` for the tunnel) and in the
  interface with a stand-in for the shell; the macOS `mount volume` path was not run here. A remote analysis server was checked against
  `sshd` on the same machine, not across a real network or a cluster login node; it starts no model server there
  (point it at one with the server's model port). Library folders on the server are added by their path there.
- The installer holds no Python: its first start needs the internet (about 1 GB). Apple silicon only (no Intel or
  universal build yet). Cellpose is not part of the installed environment.
