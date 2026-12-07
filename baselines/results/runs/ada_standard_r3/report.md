

## Summary

### Output Files

**`predictions.csv`**: Contains population assignments for all 39,128 events across 4 subjects.

| Subject | dead | donor | double_negative | host |
|---------|------|-------|-----------------|------|
| subject_05 | 3,943 | 4,395 | 9 | 1,290 |
| subject_06 | 3,962 | 4,686 | 9 | 1,126 |
| subject_09 | 2,394 | 1,298 | 9 | 6,079 |
| subject_12 | 2,298 | 891 | 19 | 6,720 |

**`summary.csv`**:

| subject | pct_donor_of_live | pct_mac1_of_donor | pct_mac1_of_host |
|---------|-------------------|-------------------|------------------|
| subject_05 | 77.4 | 43.4 | 25.1 |
| subject_06 | 80.8 | 49.3 | 28.2 |
| subject_09 | 18.0 | 78.6 | 57.5 |
| subject_12 | 12.1 | 66.4 | 60.0 |

---

### Gating Strategy

**1. Dead cell exclusion (PI gate):**  
A PI threshold of **200** was used to separate live from dead cells. PI is a membrane-impermeant DNA stain; dead cells with compromised membranes take up PI and fluoresce. The threshold of 200 was chosen based on the bimodal PI distributions in each file. This retained 59–60% of events in subjects 05/06 and 75–77% in subjects 09/12.

**2. Donor/Host separation (CD45.1 vs CD45.2):**  
A CD45 threshold of **300** was used to separate CD45.1-positive from CD45.2-positive cells. Analysis of the joint CD45.1/CD45.2 distributions revealed that:
- Cells with CD45.1 > 300 and CD45.2 ≤ 300 are classified as **donor** (CD45.1+ FITC)
- Cells with CD45.2 > 300 and CD45.1 ≤ 300 are classified as **host** (CD45.2+ APC)
- Cells exceeding both thresholds (double positive, 1–3% of live events) were assigned to the population of whichever marker was stronger
- Double-negative cells (≤300 for both markers) were labeled **double_negative**

The threshold of 300 was selected because it cleanly separates donor-dominant from host-dominant populations with minimal double-positive overlap, as confirmed by examining percentile distributions.

**3. Myeloid identification (Ly65/Mac1):**  
A Mac1 threshold of **200** was used to classify Ly65/Mac1-positive cells as myeloid. This threshold sits at the boundary between the low and high Mac1-expressing subpopulations.

---

### Data Quality Concerns

1. **High dead cell percentage in subjects 05/06 (~40%)**: Subjects 05 and 06 have significantly higher PI values overall (medians ~143–149) compared to subjects 09/12 (medians ~41–44), resulting in ~40% of events being classified as dead versus ~24–25%. This may reflect poorer sample preparation for the donor-predominant mice.

2. **No FSC/SSC data**: The panel did not record forward or side scatter, so no size/granularity-based gating could be performed to further refine cell populations.

3. **Double-positive events**: A small fraction (1–3%) of live events are positive for both CD45.1 and CD45.2. This is likely due to spectral spillover between the FITC (CD45.1) and APC (CD45.2) channels, or potentially autofluorescence. These were handled by assigning them to whichever marker was stronger.

4. **Zero values**: Substantial fractions of events have zero fluorescence in certain channels (e.g., 25% zero in FL2-H/Mac1 for subject_05). This is expected for negative populations but contributes to the spread in the distributions.

5. **Non-overlapping donor/host percentages**: The sum of pct_donor_of_live and pct_host_of_live does not equal 100% because some live cells fall into the double_negative category (~0.2% overall) and double_positive events are counted in both donor and host groups.