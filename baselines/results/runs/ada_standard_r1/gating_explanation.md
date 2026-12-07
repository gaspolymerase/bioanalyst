# Gating Strategy and Data Quality Analysis

## Gating Strategy

### Overview
Four FCS files from mouse bone marrow after hematopoietic stem cell transplant were analyzed using a hierarchical gating approach. The panel stained for:
- FL1-H (FITC): CD45.1 - donor-derived leukocytes
- FL2-H (PE): Ly65/Mac1 - myeloid cells
- FL3-H: PI - dead cells (propidium iodide)
- FL4-H (APC): CD45.2 - host (recipient) leukocytes

### Gating Thresholds

**1. Viability Gate (PI)**
- Threshold: 50 (arbitrary units, raw instrument values)
- Live cells: PI intensity < 50
- Dead cells: PI intensity ≥ 50
- Rationale: PI is a membrane-impermeant DNA dye that fluoresces when bound to DNA in dead cells. The bimodal distribution shows a clear separation between live and dead populations. Threshold of 50 captures the transition between the low-fluorescence live peak and the high-fluorescence dead population.

**2. Donor/Host Determination (CD45.1 and CD45.2)**
- CD45.1 threshold: 50 (FL1-H)
- CD45.2 threshold: 50 (FL4-H)
- Assignment logic:
  - **Live donor cells**: PI- AND CD45.1+ (regardless of CD45.2 status)
  - **Live host cells**: PI- AND CD45.1- AND CD45.2+
  - **Dead cells**: PI+ (regardless of CD45 status)
- Rationale: CD45.1 and CD45.2 are alleles of the same gene (Cd45), so biologically a cell should express only one or the other. The assignment uses CD45.1 as the primary marker to avoid double-counting due to fluorescence spillover.

**3. Myeloid Marker (Ly65/Mac1)**
- Threshold: 50 (FL2-H)
- Ly65/Mac1+: intensity ≥ 50
- Ly65/Mac1-: intensity < 50
- Rationale: The bimodal distribution shows ~25-35% negative (non-myeloid) and ~65-75% positive (myeloid) populations.

### Population Definitions
- **live_donor**: Live cells (PI-) that are CD45.1+ (donor-derived)
- **live_host**: Live cells (PI-) that are CD45.2+ but NOT CD45.1+ (host-derived)
- **dead**: All PI+ cells (dead, regardless of other markers)

Note: No cells were found in a "live_neither" category (CD45.1- and CD45.2- and PI-), indicating all live leukocytes express either donor or host CD45.

## Summary of Results

| Subject | % Donor of Live | % Mac1+ of Donor | % Mac1+ of Host |
|---------|-----------------|------------------|-----------------|
| 05      | 95.3%           | 83.3%            | 69.7%           |
| 06      | 97.0%            | 85.6%            | 66.7%           |
| 09      | 69.6%            | 82.9%            | 92.4%           |
| 12      | 65.0%            | 81.8%            | 94.9%           |

### Biological Interpretation
- **Subjects 05 and 06**: Show strong donor engraftment (>95% donor cells), consistent with successful HSC transplant.
- **Subjects 09 and 12**: Show partial engraftment (65-70% donor), with substantial host population remaining.
- **Myeloid differentiation**: High Mac1 expression across all populations (80-95%), indicating active myeloid cell production in the bone marrow.

## Data Quality Concerns

1. **High Cell Death Rate**: All samples show significant dead cell percentages:
   - Subjects 05-06: ~66% dead (PI+)
   - Subjects 09-12: ~48-52% dead
   This may reflect sample processing issues or post-transplant bone marrow stress.

2. **CD45.1/CD45.2 Spillover**: A significant "both positive" population exists when using simple thresholds on both markers simultaneously. This is likely due to FITC-to-APC spectral spillover. The gating strategy handles this by using CD45.1 status as the primary determinant.

3. **No Compensation Matrix**: The data appears to be uncompensated. In a properly processed experiment, a single-stain compensation control would be used to correct for spectral overlap. However, the hierarchical gating approach minimizes the impact of spillover.

4. **No FSC/SSC Data**: No forward or side scatter channels were recorded, so size/granularity-based gating was not possible. All events are assumed to be leukocytes based on the staining pattern.

5. **Bimodal Distributions**: All marker channels show clear bimodal distributions with low-background negative peaks, indicating good signal-to-noise ratio.

6. **No Zero Events**: No events had all-zero values across all channels, suggesting no major instrument artifacts or empty events.

7. **Small Number of Events**: Each file contains ~10K events, which is a modest sample size. For clinical or publication-quality analysis, ≥50K events per sample is typically recommended.
