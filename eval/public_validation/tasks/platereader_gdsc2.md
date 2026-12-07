# Plate-reader analysis task (public data: GDSC2 screening plates)

Each `gdsc_<scan>_reads.csv` is one 1536-well plate of one cancer cell line, CellTiter-Glo
luminescence read 72 h after drug addition (GDSC2 screen, Sanger). `gdsc_<scan>_map.csv` gives each
well's role: blank (medium only), vehicle (DMSO), compound (drug D<id> at a concentration in uM,
7 doses, half-log or 4-fold dilutions), sample (untreated, positive-control and seeding-control wells,
not used for normalization).

For every drug on each plate, normalize to the blank (0%) and DMSO (100%) wells, fit a
dose-response curve and report the IC50 in uM (or that it lies outside the tested doses).
Report plate quality.
