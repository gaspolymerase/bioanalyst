# BenchAnalyst demo kit

Five published datasets, each with a finished analysis, plus the app. The analyses were made on the developer laptop
with the local model. Nobody answered their review cards, so each is marked **not reviewed** (the app goes on after
15 minutes). It runs on any Mac (Apple silicon or Intel)
without this repository.

| Folder | Data (published) | What the analysis shows |
|---|---|---|
| `data/1-flow-cytometry` | FlowCAP-I HSCT (Aghaeepour et al., *Nat Methods* 2013): mouse bone marrow after a transplant, 4 mice | Donor vs host chimerism and myeloid share per mouse. Drag a gate and everything updates. `subject_13.fcs` is a planted copy of `subject_06.fcs` (two files that are one acquisition), which the app should catch. |
| `data/2-dose-response` | GDSC2 CellTiter-Glo plate 2956, DEL cells (Sanger drug screen) | Normalization to blank and DMSO, dose-response fits, absolute IC50s, and the drugs that never reach 50% |
| `data/3-qpcr` | Yuan et al. 2006, *BMC Bioinformatics*: MT7 vs UBQ in Arabidopsis | ΔΔCt with amplification efficiency from the dilution series, fold change with its CI |
| `data/4-western-blot` | LI-COR Odyssey scans: cleaved PARP (800 nm) with REVERT total protein (700 nm) | Lane finding, background, total-protein normalization, groups compared |
| `data/5-scrna` | CELLxGENE: paediatric bronchoalveolar lavage, cystic fibrosis (28 children) vs controls (8), 13,687 cells, 10x v3 | QC, clustering, cell types with their marker genes, proportions per child, CF vs control |

Each folder's `SOURCE.md` gives the source, licence and citation, and says what was converted.

## 1. Set up the demo laptop (once, the night before; needs internet)

1. Copy `benchanalyst-demo.zip` to the laptop (AirDrop, USB or Drive) and unzip it in your home folder, so you get
   `~/benchanalyst-demo`. Use a path without spaces.
2. Open Terminal and run:

   ```sh
   cd ~/benchanalyst-demo
   xattr -dr com.apple.quarantine . 2>/dev/null   # macOS marks downloaded scripts; this lets them run
   bash setup.sh
   ```

   - **Installs:** `uv` (it asks first) and Python 3.13, then the exact package versions from `uv.lock`.
   - **Size and time:** about 600 MB, a few minutes.
   - **Check:** the last lines show `Matches lock True`.
3. Start the app:

   ```sh
   bash start.sh
   ```

   The browser opens `http://127.0.0.1:8765/app/`.
   - **Project:** "BenchAnalyst demo (published data)", with five experiments.
   - **Analyses:** each experiment has one finished analysis. To show a reviewed one, run it again with the model
     (section 2) and approve its card yourself.
   - **Stop:** Ctrl-C in the Terminal window.

Without the model, everything that is already computed works:
- reports, figures and raw-data previews;
- clicking a number to see its source;
- dragging a gate and applying it, which re-runs the tools without the model;
- versions and methods text.

Only a **new** analysis needs the model.

## 2. Live analyses (the model on the course cluster)

The model runs on one cluster GPU, as job `ba-qwen4`. Check that it is still running with `ssh cs2680 'squeue -u $USER'`.

1. **VPN.** Connect to the Harvard VPN with Cisco Secure Client (`vpn.harvard.edu`, HarvardKey and Duo).
   - The developer laptop instead uses `openconnect` with `ocproxy` (`assignment5/tools/vpn.sh`), which needs
     `brew install openconnect ocproxy`.
2. **SSH key.** Copy your cluster SSH key and the `Host cs2680` block of `~/.ssh/config` from the developer laptop.
   - Keep the key file at `chmod 600`.
   - Test with `ssh cs2680 hostname`.
3. **Model key.** Copy `~/.benchanalyst_cluster_key` to the same place on the demo laptop, also at `chmod 600`. It is
   the model server's key, so never share or commit it.
4. **Tunnel.** Double-click **Open cluster tunnel.command** in the OneDrive folder and leave its window open. It finds
   the GPU node, opens the tunnel and reopens it if it drops. Or, in a second Terminal window, run:

   ```sh
   bash ~/benchanalyst-demo/benchanalyst/project/deploy/cluster/tunnel.sh
   ```

   - It finds the server's node and forwards `127.0.0.1:31800` to it.
   - Leave the window open.
5. **Restart the app** with `bash start.sh`. It should print `model: reachable (cs2680-model)`.
6. **Start an analysis.** In the app, open an experiment and start a new analysis.
   - qPCR and dose-response take about 3–6 minutes; flow and the blot take longer.

**If the job has ended:**
- Start a new one with `ssh cs2680 'sbatch ~/benchanalyst/serve_qwen4_job.sh'`.
- Run only one at a time.
- Allow about 10 minutes for the model to load.

## 2b. Or: a model on this laptop (Ollama)

This needs no VPN and no keys, but it does need a Mac with **at least 32 GB of memory** (48 GB or more is better). The
model is about 22–36 GB, and the analyses need a long context on top of that. Check under  → About This Mac. With
16 GB, use the cluster instead (section 2).

1. Install Ollama from <https://ollama.com/download> and open it once.
2. Give it a long context: in Ollama's **Settings**, set the context length to **64k**. On an older Ollama, quit it
   and run `OLLAMA_CONTEXT_LENGTH=65536 ollama serve` in a Terminal window that you leave open.
3. Download the model, once, about 20–36 GB:

   ```sh
   ollama pull qwen4:35b-a3b      # the poster's model family; see ollama.com/library/qwen4 for smaller (q4) tags
   ```

4. Run `bash start.sh`. With no cluster model reachable, it finds Ollama and prints
   `model: Ollama on this laptop (qwen4:35b-a3b)`. To choose a tag, run
   `OLLAMA_MODEL=<tag> bash start.sh`.

Expect it to be slower than the cluster GPU. The poster's results come from the 4-bit version on a 32 GB GPU, so a
different quantization can behave a little differently.

## What the included analyses found (checked against the published values)

- **Flow:** donor share per mouse of 79.5, 82.6, 19.3 and 13.4% (the FlowCAP manual gates give 81.3, 84.4, 19.4 and
  13.5%). `subject_13` was excluded as byte-identical to `subject_06`.
- **qPCR:** ΔΔCt is −0.6848, exactly the published value (Yuan 2006).
  - In `ddct.csv`, `ci_low`/`ci_high` (1.33–1.94) are on the fold-change scale, not ΔΔCt.
  - Efficiency is pooled per gene (98.9% / 98.2%).
- **Dose-response:** absolute IC50s where a curve reaches 50%; "> max dose", "step" or "no curve" otherwise.
- **Western blot:** samples 1–8 normalized (about 1, 1.85 and 3.1 by group). Sample 9 was refused with a blocking
  finding: its lane is cut off in the REVERT scan. That is the app declining to report a number it cannot support,
  which is worth showing.

- **scRNA:** 12 cell types in the 12,287 cells kept after QC, with an adjusted Rand index of 0.59 against the authors'
  labels.
  - B cells, conventional and plasmacytoid dendritic cells, plasma cells and ciliated cells each match 90% or more.
  - The authors' single "monocyte" type is split here into classical and non-classical monocytes and macrophages.
  - Its report says the review card was not answered.

## 3. Five-minute demo

1. **Flow (the main one).**
   - Open the finished analysis.
   - Show the finding about `subject_13` / `subject_06` (one acquisition under two names).
   - Show the gating board: drag a gate, and every number and test updates before and after. Press Apply to make a
     new version, without the model.
   - Click a number in the report to see the tool, inputs and version behind it.
2. **Dose-response.** The curves, the IC50s with CIs, and which drugs never reach 50%.
3. **qPCR.** Efficiency from the dilution series, then ΔΔCt and fold change.
4. **Western blot.** The two scans, the lanes found, and normalization to total protein.
5. **scRNA.** The UMAP coloured by cell type, the marker genes behind each type, and cell-type proportions per child,
   CF vs control.
   - **Ask in your own words (needs the model):** in Adjust, type *compare the DE genes in each population between CF
     and control*. The app proposes 7 per-population tests (children as replicates) and lists the populations with
     too few children to test. **Run as new version** replays the recorded steps without the model and adds the tests
     (about 2 minutes). Macrophages show 34 genes higher in CF; the other six show none at FDR 0.05.
   - Don't ask for a group test on the flow data: all four mice are transplant recipients with no groups, so the app
     declines and asks which samples are in which group.
6. **Live (if the model is up).** Start a new analysis on `3-qpcr` (the fastest) and let people watch the steps
   appear.

## Troubleshooting

- **"Internal Server Error" on Run as new version or Apply:** an older kit (before version 7d7b1a96). Close the app and
  double-click the installer again; it updates the code and keeps your analyses.
- **"port 8765 is busy":** run `PORT=8766 bash start.sh`.
- **"model: not reachable":** check the VPN, the tunnel window and `~/.benchanalyst_cluster_key`.
- **The kit folder moved:** `start.sh` re-points the analyses on every start (`relocate.py`).
- **Nothing in the project:** in the app, use Projects → **+** → the folder `~/benchanalyst-demo/data` → Scan.
