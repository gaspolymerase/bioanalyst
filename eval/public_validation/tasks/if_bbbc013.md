# Immunofluorescence analysis task (public data: BBBC013, FKHR-GFP translocation)

U2OS cells stably expressing FKHR-EGFP, fixed 1 h after drug addition and stained with DRAQ5;
one 640 x 640 field per well of a 96-well plate (IN Cell Analyzer 3000, 8-bit). `Channel1-*`
is FKHR-GFP, `Channel2-*` is DRAQ5 (file names `Channel<k>-<index>-<row>-<column>.BMP`).
Rows A-D: wortmannin, 0.98-250 nM in columns 3-11; column 1 no drug (negative control),
column 12 150 nM wortmannin (positive control). Rows E-H: LY294002, 0.31-80 uM in columns 3-11;
column 1 80 uM LY294002 (positive control), column 12 no drug (negative). Column 2: no drug.
PI3K inhibition moves FKHR from the cytoplasm into the nucleus.

Segment nuclei on DRAQ5, measure nuclear and cytoplasmic FKHR-GFP per cell, and report per well the
% of cells with nuclear FKHR and the nuclear/cytoplasmic ratio; give the assay Z'-factor for each
drug and both together, and the EC50 of each drug.
