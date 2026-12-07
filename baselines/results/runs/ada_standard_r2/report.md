

I have completed the flow cytometry analysis. Here are the results:

## Output Files

### predictions.csv
Contains 39,128 events (9,637 + 9,783 + 9,780 + 9,928) with columns `subject`, `event_index`, `population`. Each event is classified into one of seven populations:
- `Dead` (PI ≥ 200)
- `Live_Donor_Mac1_Pos` (CD45.1+, CD45.2-, Mac1+)
- `Live_Donor_Mac1_Neg` (CD45.1+, CD45.2-, Mac1-)
- `Live_Host_Mac1_Pos` (CD45.1-, CD45.2+, Mac1+)
- `Live_Host_Mac1_Neg` (CD45.1-, CD45.2+, Mac1-)
- `Live_Double_Mac1_Pos` (CD45.1+, CD45.2+, Mac1+)
- `Live_Double_Mac1_Neg` (CD45.1+, CD45.2+, Mac1-)

### summary.csv

| subject | pct_donor_of_live | pct_mac1_of_donor | pct_mac1_of_host |
|---------|-------------------|--------------------|-------------------|
| subject_05 | 92.7 | 9.1 | 9.7 |
| subject_06 | 94.7 | 12.9 | 13.7 |
| subject_09 | 60.3 | 42.5 | 52.1 |
| subject_12 | 56.7 | 37.1 | 52.9 |

### gating_explanation.txt
Contains the detailed gating strategy and data quality assessment.

## Gating Strategy Summary

1. **Live cell gate**: PI < 200 (dead cells excluded based on GMM analysis)
2. **Donor cells**: CD45.1 > 100 (FITC channel)
3. **Host cells**: CD45.2 > 100 (APC channel)
4. **Mac1+ gate**: Ly65/Mac1 > 400 (PE channel)

## Key Biological Interpretation

- **Subjects 05/06**: ~93-95% donor-derived cells with low myeloid content (~9-13%). This suggests successful engraftment of donor hematopoietic stem cells.
- **Subjects 09/12**: ~57-60% donor-derived cells with moderate-to-high myeloid content (37-53% in donor, 52-53% in host). This suggests mixed chimerism with myeloid-biased hematopoiesis in the host compartment.

## Data Quality Concerns

1. **High dead cell rates in subjects 05/06**: ~41% dead cells vs ~23-24% in subjects 09/12
2. **Many zero-valued events**: 16-40% of events have zero values in multiple channels
3. **CD45.1/CD45.2 overlap**: 50-83% of live cells express both markers (expected in post-transplant samples)
4. **No FSC/SSC data**: Limits standard cell/debris discrimination
5. **Moderate event counts**: ~9,600-9,900 events per file (low for flow cytometry)