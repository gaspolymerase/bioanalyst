

I've completed the flow cytometry analysis. Here's a summary:

## Output Files

### `predictions.csv`
- 39,128 total rows (one per event across all 4 files)
- 3 population categories: `live_donor`, `live_host`, `dead`

### `summary.csv`
| subject | pct_donor_of_live | pct_mac1_of_donor | pct_mac1_of_host |
|---------|-------------------|-------------------|------------------|
| subject_05 | 95.3% | 83.3% | 69.7% |
| subject_06 | 97.0% | 85.6% | 66.7% |
| subject_09 | 69.6% | 82.9% | 92.4% |
| subject_12 | 65.0% | 81.8% | 94.9% |

## Gating Strategy (thresholds set at 50 for all markers)

1. **Viability (PI)**: Live = PI < 50, Dead = PI ≥ 50
2. **Donor/Host**: 
   - Donor = CD45.1+ (regardless of CD45.2 status, to handle FITC-to-APC spillover)
   - Host = CD45.2+ AND NOT CD45.1+
3. **Myeloid (Ly65/Mac1)**: Positive = intensity ≥ 50

## Key Observations

- **Subjects 05/06**: Successful engraftment (>95% donor cells)
- **Subjects 09/12**: Partial engraftment (~65-70% donor cells)
- **Host myeloid cells** in subjects 09/12 show higher Mac1 expression (~93-95%) than donor cells (~82%), suggesting different myeloid activation states

## Data Quality Concerns

1. **High dead cell rates** (48-67%) across all samples
2. **FITC-to-APC spillover** between CD45.1 and CD45.2 channels (handled by hierarchical gating)
3. **No compensation matrix** applied to data
4. **No FSC/SSC channels** for size-based filtering
5. **Modest event counts** (~10K per file vs. recommended ≥50K)