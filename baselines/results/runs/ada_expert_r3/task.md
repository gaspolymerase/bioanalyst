# Flow cytometry analysis task

The four FCS files are mouse bone marrow from a haematopoietic stem cell
transplant experiment, one file per recipient mouse (subject_05, subject_06,
subject_09, subject_12).

Panel (no FSC/SSC were recorded):

| Channel | Stain | Meaning |
| --- | --- | --- |
| FL1-H | CD45.1 FITC | donor-derived leukocytes |
| FL2-H | Ly65/Mac1 PE | myeloid cells |
| FL3-H | PI | dead cells (PI-positive) |
| FL4-H | CD45.2 APC | host (recipient) leukocytes |

Tasks:

1. Gate the cell populations in each file and assign every event to a population.
   Write `predictions.csv` with columns `subject,event_index,population`
   (`event_index` = 0-based row of the event in its FCS file).
2. For each mouse, report:
   - the percentage of live cells that are donor-derived (CD45.1+),
   - the percentage of live donor cells that are Ly65/Mac1+,
   - the percentage of live host cells that are Ly65/Mac1+.
   Write these to `summary.csv` with columns
   `subject,pct_donor_of_live,pct_mac1_of_donor,pct_mac1_of_host`.
3. Explain your gating strategy and any data-quality concerns.
