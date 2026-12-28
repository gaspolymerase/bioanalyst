"""Built-in marker reference for naming scRNA-seq clusters (scrna_markers / scrna_annotate).

Major cell types across tissues, named with Cell Ontology labels, each with a few canonical positive markers
(and, where a close type shares them, negative markers). Curated from standard marker knowledge, not from any
evaluation data:

- PanglaoDB (Franzen et al. 2019, Database baz046) and CellMarker 2.0 (Hu et al. 2023, NAR 51:D870) for
  broad immune, stromal and vascular types;
- the Human Protein Atlas single cell type atlas (Karlsson et al. 2021, Sci Adv 7:eabh2169) and Tabula
  Sapiens (2022, Science 376:eabl4896) for cross-tissue types;
- Azimuth / HuBMAP references (Hao et al. 2021, Cell 184:3573) for blood lymphoid and myeloid subsets, Villani
  et al. 2017 (Science 356:eaah4573) for dendritic cells;
- tissue atlases for tissue epithelia and neural types: brain (Hodge et al. 2019, Nature 573:61), retina
  (Lukowski et al. 2019, EMBO J 38:e100811; Yan et al. 2020, Sci Rep 10:9802), lung (Travaglini et al. 2020,
  Nature 587:619), liver (MacParland et al. 2018, Nat Commun 9:4383), pancreas (Baron et al. 2016, Cell Syst
  3:346), intestine (Smillie et al. 2019, Cell 178:714; Elmentaite et al. 2021, Nature 597:250), kidney (Lake et
  al. 2023, Nature 619:585), skin (Reynolds et al. 2021, Science 371:eaba6500).

Types are kept at the granularity atlases commonly report (e.g. CD4 and CD8 T cells, classical and
non-classical monocytes, oligodendrocytes and their precursors), not at the level of states (activation,
cycling) or fine subtypes. `tissues` limits a type to data from matching tissues (when the tissue is known);
`not_tissues` drops it there. Cell-cycle genes are a state, reported separately (CYCLING).
"""

import os

REFERENCE_VERSION = "2026-12-13"

# tissue words -> tag used in `tissues` / `not_tissues` below (matched as substrings of the tissue text)
TISSUE_WORDS = {
    "brain": ("brain", "cerebral cortex", "neocortex", "prefrontal", "frontal lobe", "temporal lobe",
              "parietal lobe", "occipital lobe", "motor cortex", "visual cortex", "cingulate", "insula", "hippocamp",
              "cerebell", "cerebr", "striatum", "caudate", "putamen", "thalam", "hypothal", "amygdala",
              "nucleus accumbens", "spinal cord", "white matter", "gray matter", "grey matter", "dentate gyrus",
              "entorhinal", "substantia nigra", "midbrain", "pons", "medulla oblongata"),
    "retina": ("retina", "fovea", "macula", "eye"),
    "lung": ("lung", "bronch", "alveol", "airway", "trachea", "bronchoalveolar", "pleura"),
    "intestine": ("intestin", "colon", "duoden", "jejun", "ileum", "ileal", "cecum", "caecum", "rectum", "gut",
                  "bowel", "colorectal", "appendix"),
    "liver": ("liver", "hepat"),
    "pancreas": ("pancrea", "islet"),
    "kidney": ("kidney", "renal", "nephron", "glomerul"),
    "skin": ("skin", "epiderm", "dermis", "scalp"),
    # no reference types of their own; used for the CNS check, tissue-aware QC and the CellTypist model choice
    "heart": ("heart", "cardiac", "ventricle", "atrium", "atrial", "myocard"),
    "muscle": ("skeletal muscle", "intercostal", "quadriceps", "gastrocnemius", "vastus", "diaphragm", "deltoid",
               "biceps", "psoas", "tibialis", "muscle tissue", "muscle of"),
    # blood and lymphoid organs: no types of their own; they drop the solid-tissue types (HEME_ONLY below). Round 1 of
    # the recent-papers evaluation (RA PBMC, CELLxGENE tissue 'blood'): with no tag, 1,234 B and T cells were suggested
    # 'skeletal muscle fiber' / 'slow muscle cell'
    "blood": ("blood", "pbmc", "mononuclear cell", "buffy coat", "leukapheresis", "apheresis"),
    "lymphoid": ("bone marrow", "spleen", "splen", "lymph node"),
}
# phrases that contain a tag's word but are not that tissue (removed from the text before matching that tag)
TISSUE_NOT_WORDS = {"blood": ("blood vessel", "blood-brain", "blood brain")}
# blood (PBMC, whole blood): only hematopoietic types; lymphoid organs keep their stroma and vessels but no muscle,
# neural, glial or epithelial types. Applied only when no solid tissue is named next to them (a mixed-tissue dataset
# keeps everything).
HEME_GROUPS = ("lymphoid", "myeloid", "erythroid", "progenitor")
LYMPHOID_ORGAN_DROP = ("muscle", "neural", "glial", "epithelial", "neural crest", "nephrogenic")

CYCLING = ["MKI67", "TOP2A", "CENPF", "NUSAP1", "UBE2C", "BIRC5", "TPX2", "CDK1"]

T_CORE = ["CD3D", "CD3E", "CD3G", "CD2"]

REFERENCE = {
    # ---------------------------------------------------------------- lymphoid
    "T cell": dict(markers=T_CORE + ["TRAC", "CD247", "LCK", "CD6"], group="lymphoid"),
    "CD4-positive, alpha-beta T cell": dict(markers=T_CORE + ["CD4", "IL7R", "CD40LG", "LTB", "MAL", "CCR7"],
                                            neg=["CD8A", "CD8B", "FOXP3"], group="lymphoid", parent="T cell"),
    "CD8-positive, alpha-beta T cell": dict(markers=T_CORE + ["CD8A", "CD8B"],
                                            neg=["CD4", "CD40LG", "FOXP3"], group="lymphoid", parent="T cell"),
    "regulatory T cell": dict(markers=T_CORE + ["FOXP3", "IL2RA", "CTLA4", "IKZF2", "TIGIT"],
                              neg=["CD8A", "CD8B"], group="lymphoid", parent="T cell"),
    "gamma-delta T cell": dict(markers=T_CORE + ["TRDC", "TRGC1", "TRGC2", "TRDV2", "TRGV9"],
                               neg=["CD4", "CD8B", "KLRF1"], group="lymphoid", parent="T cell"),
    "natural killer cell": dict(markers=["GNLY", "NKG7", "KLRD1", "KLRF1", "PRF1", "NCAM1", "FCGR3A", "KLRC1"],
                                neg=["CD3D", "CD3E", "CD3G", "CD8B"], group="lymphoid"),
    "innate lymphoid cell": dict(markers=["IL7R", "KIT", "RORC", "IL1R1", "IL23R", "PTGDR2", "IL4I1", "TNFRSF25"],
                                 neg=["CD3D", "CD3E", "TPSAB1", "CPA3"], group="lymphoid"),
    "B cell": dict(markers=["MS4A1", "CD79A", "CD79B", "CD19", "BANK1", "CD22", "PAX5", "FCRL1"],
                   neg=["JCHAIN", "MZB1"], group="lymphoid"),
    "plasma cell": dict(markers=["JCHAIN", "MZB1", "TNFRSF17", "DERL3", "PRDM1", "SDC1", "IGHG1", "IGHA1"],
                        neg=["MS4A1"], group="lymphoid"),
    # ---------------------------------------------------------------- myeloid
    "classical monocyte": dict(markers=["CD14", "LYZ", "S100A8", "S100A9", "VCAN", "FCN1", "S100A12", "SELL"],
                               neg=["FCGR3B", "CXCR2", "C1QA", "C1QB", "C1QC"], group="myeloid"),
    "non-classical monocyte": dict(markers=["FCGR3A", "MS4A7", "CDKN1C", "LST1", "LYPD2", "RHOC", "LILRB2"],
                                   neg=["NKG7", "GNLY", "KLRF1", "C1QA", "C1QB", "C1QC"], group="myeloid"),
    "macrophage": dict(markers=["C1QA", "C1QB", "C1QC", "CD68", "CD163", "MRC1", "MS4A4A", "MSR1", "F13A1",
                                "SELENOP"], neg=["P2RY12", "TMEM119"], group="myeloid"),
    "Kupffer cell": dict(markers=["CD5L", "VSIG4", "MARCO", "TIMD4", "CLEC4F", "C1QA", "CD163"], group="myeloid",
                         tissues=("liver",)),
    "microglial cell": dict(markers=["P2RY12", "TMEM119", "CX3CR1", "SALL1", "GPR34", "OLFML3", "CSF1R", "HEXB"],
                            group="myeloid", tissues=("brain", "retina")),
    "conventional dendritic cell": dict(markers=["CD1C", "FCER1A", "CLEC10A", "CLEC9A", "XCR1", "CD1E", "IRF8"],
                                        neg=["CD14", "C1QA", "MS4A1"], group="myeloid"),
    "mature dendritic cell": dict(markers=["LAMP3", "CCR7", "FSCN1", "CCL19", "CCL22", "IDO1", "BIRC3", "CD83"],
                                  neg=["CD3E", "MS4A1"], group="myeloid"),
    "plasmacytoid dendritic cell": dict(markers=["LILRA4", "CLEC4C", "IL3RA", "PTCRA", "SERPINF1", "SCT", "PLD4",
                                                 "IRF7"], group="myeloid"),
    "Langerhans cell": dict(markers=["CD207", "CD1A", "CD1E", "FCGBP"], group="myeloid", tissues=("skin",)),
    "mast cell": dict(markers=["TPSAB1", "TPSB2", "CPA3", "MS4A2", "HDC", "KIT", "GATA2", "HPGDS"],
                      group="myeloid"),
    "neutrophil": dict(markers=["FCGR3B", "CXCR2", "CXCR1", "CSF3R", "FPR1", "CMTM2", "PROK2", "G0S2"],
                       group="myeloid"),
    "erythrocyte": dict(markers=["HBB", "HBA1", "HBA2", "HBD", "ALAS2", "AHSP", "GYPA"], group="erythroid"),
    "platelet": dict(markers=["PPBP", "PF4", "GP9", "ITGA2B", "TUBB1", "GP1BB"], group="erythroid"),
    "hematopoietic precursor cell": dict(markers=["CD34", "SPINK2", "CRHBP", "PROM1", "AVP", "HLF", "MLLT3"],
                                         neg=["PECAM1", "VWF", "CDH5", "COL1A1"], group="progenitor"),
    # ---------------------------------------------------------------- vascular and stromal
    "endothelial cell": dict(markers=["PECAM1", "VWF", "CDH5", "CLDN5", "FLT1", "KDR", "EMCN", "EGFL7", "ERG"],
                             group="endothelial"),
    "endothelial cell of lymphatic vessel": dict(markers=["CCL21", "MMRN1", "PROX1", "TFF3", "PDPN", "FLT4",
                                                          "LYVE1", "PECAM1"], group="endothelial"),
    "endothelial cell of hepatic sinusoid": dict(markers=["CLEC4G", "CLEC4M", "STAB2", "FCN2", "FCN3", "CRHBP",
                                                          "OIT3", "DNASE1L3"], group="endothelial",
                                                 tissues=("liver",)),
    "fibroblast": dict(markers=["COL1A1", "COL1A2", "COL3A1", "DCN", "LUM", "PDGFRA", "FBLN1", "MMP2"],
                       group="stromal"),
    "smooth muscle cell": dict(markers=["ACTA2", "MYH11", "DES", "CNN1", "TAGLN", "ACTG2", "LMOD1", "SYNPO2"],
                               group="stromal"),
    "pericyte": dict(markers=["RGS5", "PDGFRB", "KCNJ8", "ABCC9", "HIGD1B", "NOTCH3", "NDUFA4L2"], group="stromal"),
    "adipocyte": dict(markers=["ADIPOQ", "PLIN1", "PLIN4", "LEP", "CIDEC", "GPAM"], group="stromal"),
    # striated muscle: the reference had no muscle-fibre type, so myonuclei were suggested 'basal cell' (round 2's
    # hamstring tendon, v1.7 real-model check) and cardiomyocytes 'visceral smooth muscle cell'. Rubenstein et al. 2020,
    # Sci Rep 10:229 and De Micheli et al. 2020, Cell Rep 30:3583 (human skeletal muscle single-nucleus / single-cell:
    # type I (slow) MYH7, TNNT1, TNNI1, TNNC1; type II (fast) MYH2, MYH1, ACTN3, TNNT3, MYLPF; satellite cells PAX7,
    # MYF5, CALCR); Litvinukova et al. 2020, Nature 588:466 (cardiomyocytes TNNT2, MYH6, NPPA, MYL7).
    "skeletal muscle fiber": dict(markers=["ACTA1", "CKM", "MB", "TTN", "NEB", "MYLPF", "TCAP", "DES"],
                                  neg=["PECAM1", "PTPRC", "COL1A1"], group="muscle", not_tissues=("heart",)),
    "fast muscle cell": dict(markers=["MYH2", "MYH1", "ACTN3", "TNNT3", "TNNI2", "TNNC2", "MYBPC2", "ATP2A1"],
                             neg=["MYH7", "TNNT1", "TNNI1"], group="muscle", parent="skeletal muscle fiber",
                             not_tissues=("heart",)),
    "slow muscle cell": dict(markers=["MYH7", "TNNT1", "TNNI1", "TNNC1", "MYL3", "MYL2", "ATP2A2", "MYOZ2"],
                             neg=["MYH2", "ACTN3", "TNNT3"], group="muscle", parent="skeletal muscle fiber",
                             not_tissues=("heart",)),
    "skeletal muscle satellite cell": dict(markers=["PAX7", "MYF5", "CALCR", "CDH15", "CHODL", "MEGF10", "SPRY1"],
                                           neg=["ACTA1", "CKM", "PECAM1"], group="muscle", not_tissues=("heart",)),
    "cardiac muscle cell": dict(markers=["TNNT2", "MYH6", "MYH7", "ACTC1", "NPPA", "MYL7", "MYL4", "RYR2", "MYL2"],
                                neg=["PECAM1", "PTPRC", "COL1A1"], group="muscle", tissues=("heart",)),
    "Schwann cell": dict(markers=["MPZ", "PMP22", "S100B", "SOX10", "NGFR", "CDH19", "PRX", "SCN7A"],
                         neg=["MOG", "MOBP"], group="glial"),
    "melanocyte": dict(markers=["PMEL", "MLANA", "TYRP1", "DCT", "TYR"], group="neural crest"),
    # ---------------------------------------------------------------- epithelial (any tissue)
    "epithelial cell": dict(markers=["EPCAM", "KRT8", "KRT18", "KRT19", "CDH1", "CLDN4", "CLDN7", "ELF3"],
                            group="epithelial"),
    "basal cell": dict(markers=["KRT5", "KRT14", "TP63", "KRT15", "KRT17", "S100A2"], group="epithelial",
                       not_tissues=("skin",)),
    "ciliated epithelial cell": dict(markers=["FOXJ1", "CAPS", "TPPP3", "PIFO", "RSPH1", "SNTN", "CDHR3",
                                              "TMEM190"], group="epithelial"),
    # skin
    "keratinocyte": dict(markers=["KRT5", "KRT14", "KRT1", "KRT10", "KRTDAP", "DMKN", "SBSN", "KRT15"],
                         group="epithelial", tissues=("skin",)),
    # lung
    "club cell": dict(markers=["SCGB1A1", "SCGB3A1", "SCGB3A2", "CYP2F1", "BPIFA1"], group="epithelial",
                      tissues=("lung",)),
    "type I pneumocyte": dict(markers=["AGER", "RTKN2", "CLIC5", "SPOCK2", "EMP2"], group="epithelial",
                              tissues=("lung",)),
    "type II pneumocyte": dict(markers=["SFTPC", "SFTPB", "SFTPA1", "SFTPA2", "NAPSA", "ABCA3", "SLC34A2", "PGC"],
                               group="epithelial", tissues=("lung",)),
    # fetal distal tip progenitors (Nikolic et al. 2017, eLife 6:e26575; Lim et al. 2023, Cell Stem Cell): SFTPC as
    # in type II cells but without the mature type II genes, and SOX9, ETV5, TESC, ID2. A child of type II
    # pneumocyte, so it applies only where a cluster already looks type II and lacks PGC, SFTPA1/2, CEACAM6, HOPX
    "lung tip progenitor cell": dict(markers=["SOX9", "ETV5", "TESC", "ID2", "SOX11", "SFTPC"],
                                     neg=["PGC", "SFTPA1", "SFTPA2", "CEACAM6", "HOPX", "LAMP3"], group="epithelial",
                                     tissues=("lung",), parent="type II pneumocyte"),
    # intestine
    "enterocyte": dict(markers=["FABP2", "RBP2", "ALPI", "SI", "APOA4", "APOB", "MTTP", "FABP6"],
                       group="epithelial", tissues=("intestine",)),
    "colonocyte": dict(markers=["CA1", "AQP8", "SLC26A2", "CEACAM7", "CA4", "SATB2", "GUCA2B"],
                       group="epithelial", tissues=("intestine",)),
    "BEST4+ enterocyte": dict(markers=["BEST4", "OTOP2", "CA7", "SPIB", "MEIS1"], group="epithelial",
                              tissues=("intestine",)),
    "goblet cell": dict(markers=["MUC2", "CLCA1", "FCGBP", "ZG16", "SPINK4", "TFF3", "REG4", "MUC5AC", "MUC5B"],
                        group="epithelial", tissues=("intestine", "lung")),
    "tuft cell": dict(markers=["POU2F3", "TRPM5", "AVIL", "SH2D6", "LRMP", "BMX"], group="epithelial",
                      tissues=("intestine", "lung")),
    "enteroendocrine cell": dict(markers=["CHGA", "CHGB", "SCG3", "SCG5", "PCSK1N", "NEUROD1", "INSM1"],
                                 group="epithelial", tissues=("intestine", "lung")),
    "paneth cell": dict(markers=["DEFA5", "DEFA6", "REG3A", "ITLN2"], group="epithelial", tissues=("intestine",)),
    "intestinal crypt stem cell": dict(markers=["LGR5", "OLFM4", "ASCL2", "SMOC2", "RGMB"], group="epithelial",
                                       tissues=("intestine",)),
    # liver
    "hepatocyte": dict(markers=["ALB", "APOA1", "APOC3", "HP", "FGB", "SERPINA1", "AHSG", "CYP3A4", "APOH"],
                       group="epithelial", tissues=("liver",)),
    "cholangiocyte": dict(markers=["KRT7", "KRT19", "SOX9", "SPP1", "TACSTD2", "ANXA4", "CFTR", "DEFB1"],
                          group="epithelial", tissues=("liver",)),
    # pancreas
    "pancreatic acinar cell": dict(markers=["PRSS1", "CPA1", "CPA2", "CELA3A", "CTRB1", "PNLIP", "CPB1", "CEL"],
                                   group="epithelial", tissues=("pancreas",)),
    "pancreatic ductal cell": dict(markers=["KRT19", "CFTR", "SPP1", "SOX9", "MMP7", "KRT7", "SLC4A4", "CA2"],
                                   group="epithelial", tissues=("pancreas",)),
    "type B pancreatic cell": dict(markers=["INS", "IAPP", "HADH", "MAFA", "NPTX2"], group="epithelial",
                                   tissues=("pancreas",)),
    "pancreatic A cell": dict(markers=["GCG", "IRX2", "ARX", "GC", "TTR"], group="epithelial",
                              tissues=("pancreas",)),
    "pancreatic D cell": dict(markers=["SST", "HHEX", "LEPR", "RBP4"], group="epithelial", tissues=("pancreas",)),
    "pancreatic PP cell": dict(markers=["PPY", "SERTM1", "ETV1"], group="epithelial", tissues=("pancreas",)),
    # kidney
    "kidney proximal tubule epithelial cell": dict(markers=["LRP2", "CUBN", "SLC34A1", "GPX3", "MIOX", "SLC5A12",
                                                            "ALDOB"], group="epithelial", tissues=("kidney",)),
    "kidney loop of Henle epithelial cell": dict(markers=["UMOD", "SLC12A1", "CLDN16", "KCNJ1"],
                                                 group="epithelial", tissues=("kidney",)),
    "kidney distal convoluted tubule epithelial cell": dict(markers=["SLC12A3", "CALB1", "TRPM6", "PVALB"],
                                                            group="epithelial", tissues=("kidney",)),
    "kidney collecting duct principal cell": dict(markers=["AQP2", "SCNN1G", "SCNN1B", "FXYD4"],
                                                  group="epithelial", tissues=("kidney",)),
    "kidney collecting duct intercalated cell": dict(markers=["ATP6V1G3", "ATP6V0D2", "FOXI1", "SLC4A1",
                                                              "SLC26A4"], group="epithelial", tissues=("kidney",)),
    "podocyte": dict(markers=["NPHS1", "NPHS2", "PODXL", "PTPRO", "CLIC5", "WT1"], group="epithelial",
                     tissues=("kidney",)),
    # developing kidney (fetal stage in the metadata only): the nephrogenic lineage and the ureteric bud, which no
    # adult type covers (round 1's fetal kidney: 2,400 cap-mesenchyme cells were suggested 'fibroblast', 'epithelial
    # cell' or 'erythrocyte' at scores < 0.1). Lindstrom et al. 2018, J Am Soc Nephrol 29:806 (SIX2, CITED1, MEOX1,
    # TMEM100 nephron progenitors; LHX1, WNT4, JAG1, FGF8 pretubular aggregate / renal vesicle; MAFB, OLFM3 early
    # podocytes); Menon et al. 2018, Development 145:dev164038 and Hochane et al. 2019, PLoS Biol 17:e3000152 (fetal
    # kidney single-cell atlases; RET, WNT11, GATA3, CALB1 ureteric bud).
    "nephron progenitor cell": dict(markers=["SIX2", "CITED1", "MEOX1", "TMEM100", "EYA1", "CRYM", "DAPL1"],
                                    neg=["LHX1", "PAX8"], group="nephrogenic", tissues=("kidney",), developing=True),
    "renal vesicle cell": dict(markers=["LHX1", "WNT4", "JAG1", "FGF8", "PAX8", "CCND1", "LEF1"],
                               neg=["SIX2", "CITED1", "NPHS2"], group="nephrogenic", tissues=("kidney",),
                               developing=True),
    "ureteric bud cell": dict(markers=["RET", "WNT11", "GATA3", "CALB1", "ELF5", "WNT9B", "KRT7"],
                              neg=["SIX2", "LHX1"], group="nephrogenic", tissues=("kidney",), developing=True),
    # ---------------------------------------------------------------- central nervous system
    "neuron": dict(markers=["SNAP25", "SYT1", "RBFOX3", "STMN2", "GAP43", "RBFOX1", "CELF4"], group="neural",
                   tissues=("brain",)),
    "glutamatergic neuron": dict(markers=["SLC17A7", "SLC17A6", "SATB2", "NRGN", "CAMK2A", "TBR1", "NEUROD6",
                                          "SNAP25"], neg=["GAD1", "GAD2"], group="neural", parent="neuron",
                                 tissues=("brain",)),
    "GABAergic neuron": dict(markers=["GAD1", "GAD2", "SLC32A1", "DLX6-AS1", "DLX1", "DLX5", "SNAP25"],
                             neg=["SLC17A7"], group="neural", parent="neuron", tissues=("brain",)),
    "oligodendrocyte": dict(markers=["MBP", "PLP1", "MOBP", "MOG", "MAG", "ST18", "OPALIN", "CLDN11"],
                            group="glial", tissues=("brain",)),
    "oligodendrocyte precursor cell": dict(markers=["PDGFRA", "VCAN", "CSPG4", "OLIG1", "OLIG2", "PCDH15",
                                                    "LHFPL3", "TNR"], neg=["MOBP", "COL1A1"], group="glial",
                                           tissues=("brain",)),
    "astrocyte": dict(markers=["GFAP", "AQP4", "SLC1A2", "SLC1A3", "ALDH1L1", "GJA1", "ALDOC", "GPC5"],
                      group="glial", tissues=("brain", "retina")),
    "ependymal cell": dict(markers=["FOXJ1", "CFAP43", "DNAH11", "CCDC153", "RARRES2", "SPAG17"], group="glial",
                           tissues=("brain",)),
    # round 2's medulla (v1.7 scripted): granule cells were suggested 'glutamatergic neuron' with the other
    # glutamatergic neurons and choroid plexus cells 'ependymal cell'. Lake et al. 2018, Nat Biotechnol 36:70 and
    # Aldinger et al. 2021, Nat Neurosci 24:1163 (cerebellar granule cells GABRA6, CBLN3, CBLN1, ZIC1/2, PAX6); Dani et
    # al. 2021, Cell 184:3056 (choroid plexus epithelium TTR, HTR2C, KCNE2, CLIC6, OTX2, FOLR1).
    "cerebellar granule cell": dict(markers=["GABRA6", "CBLN3", "CBLN1", "ZIC1", "ZIC2", "PAX6", "NEUROD1", "RELN"],
                                    neg=["GAD1", "GAD2"], group="neural", tissues=("brain",)),
    "choroid plexus epithelial cell": dict(markers=["TTR", "HTR2C", "KCNE2", "CLIC6", "OTX2", "FOLR1", "SLC4A5", "KL"],
                                           neg=["FOXJ1"], group="glial", tissues=("brain",)),
    # ---------------------------------------------------------------- retina
    "retinal rod cell": dict(markers=["RHO", "GNAT1", "NRL", "PDE6A", "CNGA1", "GNGT1", "NR2E3"], group="neural",
                             tissues=("retina",)),
    "retinal cone cell": dict(markers=["ARR3", "GNAT2", "OPN1MW", "OPN1LW", "OPN1SW", "PDE6H", "GNGT2", "CNGB3"],
                              group="neural", tissues=("retina",)),
    "retinal bipolar neuron": dict(markers=["VSX2", "OTX2", "CABP5", "TRPM1", "GRM6", "VSX1", "GRIK1", "PCP2"],
                                   neg=["RLBP1"], group="neural", tissues=("retina",)),
    "rod bipolar cell": dict(markers=["PRKCA", "CAR8", "GRAMD1B", "VSX2", "TRPM1", "GRM6"], group="neural",
                             parent="retinal bipolar neuron", tissues=("retina",)),
    "retinal ganglion cell": dict(markers=["RBPMS", "SNCG", "POU4F1", "POU4F2", "NEFL", "NEFM", "THY1"],
                                  group="neural", tissues=("retina",)),
    "amacrine cell": dict(markers=["TFAP2A", "TFAP2B", "GAD1", "GAD2", "SLC6A9", "C1QL1"], group="neural",
                          tissues=("retina",)),
    "retina horizontal cell": dict(markers=["ONECUT1", "ONECUT2", "LHX1", "CALB1"], group="neural",
                                   tissues=("retina",)),
    "Mueller cell": dict(markers=["RLBP1", "GLUL", "SLC1A3", "DKK3", "CRABP1", "CLU"], group="glial",
                         tissues=("retina",)),
    "retinal pigment epithelial cell": dict(markers=["RPE65", "BEST1", "RGR", "LRAT", "TTR", "PMEL"],
                                            group="epithelial", tissues=("retina",)),
}


V18_TYPES = ("nephron progenitor cell", "renal vesicle cell", "ureteric bud cell", "skeletal muscle fiber",
             "fast muscle cell", "slow muscle cell", "skeletal muscle satellite cell", "cardiac muscle cell",
             "cerebellar granule cell", "choroid plexus epithelial cell")   # added for v1.8
LEVEL_FLOOR = 0.5     # log-expression a marker's best cluster must reach to count as fully expressed
NEG_WEIGHT = 0.5      # weight of negative markers
SPEC_MIN = 0.02       # a child type replaces its parent when its own markers reach this
LOW_SCORE = 0.2       # suggestion below this score: low confidence
LOW_MARGIN = 0.05     # or less than this ahead of the best type of another family
LEUKOCYTE_GENE = "PTPRC"   # CD45, on all nucleated blood cells: a group where most cells have it gets an immune type
LEUKOCYTE_MIN = 0.5
LEUKOCYTE_MARGIN = 0.15
IMMUNE_GROUPS = ("lymphoid", "myeloid", "progenitor")


def tissue_tags(text):
    """Tags (TISSUE_WORDS keys) whose words occur in a tissue description."""
    low = str(text or "").lower()
    out = set()
    for tag, words in TISSUE_WORDS.items():
        t = low
        for nw in TISSUE_NOT_WORDS.get(tag, ()):
            t = t.replace(nw, " ")
        if any(w in t for w in words):
            out.add(tag)
    return out


def heme_restriction(tags):
    """The lineage groups dropped for these tags: everything non-hematopoietic for blood, solid-organ parenchyma for
    lymphoid organs; nothing when a solid tissue is tagged too."""
    tags = set(tags or ()) - {"developing", "no_new_types"}
    if not tags or not tags <= {"blood", "lymphoid"}:
        return None
    if "blood" in tags and "lymphoid" not in tags:
        return lambda group: group not in HEME_GROUPS
    return lambda group: group in LYMPHOID_ORGAN_DROP


def family_parents(ref):
    """type -> parent type: explicit parents, and the generic 'epithelial cell' for the tissue epithelia."""
    par = {}
    for t, e in ref.items():
        if e.get("parent") in ref:
            par[t] = e["parent"]
        elif e.get("group") == "epithelial" and t != "epithelial cell" and "epithelial cell" in ref:
            par[t] = "epithelial cell"
    return par


def group_stats(X, codes, n_groups):
    """Per group: fraction of cells detecting each gene (P), the same outside the group (PR) and mean
    expression (M). X: cells x genes (log-normalized, sparse or dense); codes: group index per cell."""
    import numpy as np
    from scipy import sparse
    X = sparse.csr_matrix(X)
    n = X.shape[0]
    G = sparse.csr_matrix((np.ones(n), (codes, np.arange(n))), shape=(n_groups, n))
    size = np.asarray(G.sum(1)).ravel()
    det = (X > 0).astype(np.float64)
    D = np.asarray((G @ det).todense())
    S = np.asarray((G @ X).todense())
    P = D / np.maximum(size, 1)[:, None]
    PR = (D.sum(0)[None, :] - D) / np.maximum(n - size, 1)[:, None]
    M = S / np.maximum(size, 1)[:, None]
    return P, PR, M


def evidence(P, PR, M):
    """Per group and gene, in [0, 1]: half how much more often the group detects the gene than the other cells,
    half its mean expression relative to the gene's best group (floored, so an unexpressed gene scores ~0)."""
    import numpy as np
    det = np.clip(P - PR, 0, 1)
    lvl = np.clip(M / np.maximum(M.max(0), LEVEL_FLOOR)[None, :], 0, 1)
    return 0.5 * det + 0.5 * lvl


def score_groups(X, var_names, groups, ref):
    """Score each group against each reference type. Returns a dict with the score table (groups x types), the
    per-gene evidence and detection (groups x genes, DataFrames), the markers present per type, and per group the
    suggested type (a child replaces its parent when its own markers are up), the best type of another family,
    the margin and the supporting markers."""
    import numpy as np
    import pandas as pd
    upper = {}
    for g in var_names:
        upper.setdefault(str(g).upper(), g)
    sets = {t: list(dict.fromkeys(upper[g] for g in e["markers"] if g in upper)) for t, e in ref.items()}
    negs = {t: [upper[g] for g in e.get("neg", ()) if g in upper] for t, e in ref.items()}
    sets = {t: v for t, v in sets.items() if len(v) >= 2}
    if not sets:
        raise ValueError("none of the reference marker genes are in the data (gene names look like "
                         f"{list(var_names[:5])}; the reference uses gene symbols)")
    gate = upper.get(LEUKOCYTE_GENE)
    genes = sorted({g for v in sets.values() for g in v} | {g for t in sets for g in negs[t]} | ({gate} - {None}))
    groups = pd.Series(np.asarray(groups).astype(str))
    names = sorted(groups.unique(), key=_natural)
    codes = groups.map({g: i for i, g in enumerate(names)}).to_numpy()
    col = {g: i for i, g in enumerate(var_names)}
    P, PR, M = group_stats(X[:, [col[g] for g in genes]], codes, len(names))
    E = pd.DataFrame(evidence(P, PR, M), index=names, columns=genes)
    Pd = pd.DataFrame(P, index=names, columns=genes)
    leuko = set(Pd.index[Pd[gate] >= LEUKOCYTE_MIN]) if gate is not None else set()
    non_immune = [t for t in sets if ref[t].get("group") not in IMMUNE_GROUPS]

    def sc(v, neg):
        s = E[v].mean(axis=1)
        return s - NEG_WEIGHT * E[neg].mean(axis=1) if neg else s
    S = pd.DataFrame({t: sc(v, negs[t]) for t, v in sets.items()})
    par = family_parents({t: ref[t] for t in S.columns})
    kids = {}
    for c, p in par.items():
        kids.setdefault(p, []).append(c)
    spec = {}
    for p, ks in kids.items():
        own = set(sets[p])
        for k in ks:
            spec[k] = sc([g for g in sets[k] if g not in own] or sets[k], negs[k])
    fam = {t: par.get(t, t) for t in S.columns}
    out = {}
    for g in names:
        s = S.loc[g]
        if g in leuko and non_immune:
            # most cells carry the pan-leukocyte marker: an immune type wins unless a non-immune type is clearly
            # better (CD45+ fibrocytes have strong collagen genes; ambient tubule RNA in immune cells does not)
            imm = s.drop(non_immune)
            if len(imm) and imm.max() >= s[non_immune].max() - LEUKOCYTE_MARGIN:
                s = s.copy()
                s[non_immune] = -np.inf
        best = s.idxmax()
        while best in kids:              # down the family while a child's own markers are up (epithelial cell ->
            sp = pd.Series({k: spec[k][g] for k in kids[best]}).sort_values(ascending=False)   # type II -> tip)
            if sp.iloc[0] < SPEC_MIN:
                break
            best = sp.index[0]
        other = s[[t for t in s.index if fam[t] != fam[best]]]
        other = other[np.isfinite(other)]
        nxt = other.idxmax() if len(other) else None
        score = float(max(s[best], s[fam[best]]) if fam[best] in s.index else s[best])
        nscore = float(other.max()) if nxt is not None else None
        ev = E.loc[g, sets[best]].sort_values(ascending=False)
        out[g] = {"label": best, "score": score, "next": nxt, "next_score": nscore,
                  "margin": None if nscore is None else score - nscore,
                  "markers": [(m, float(Pd.loc[g, m])) for m in ev.index[:3]],
                  "low_confidence": bool(score < LOW_SCORE or (nscore is not None and score - nscore < LOW_MARGIN))}
    return {"scores": S, "evidence": E, "detection": Pd, "sets": sets, "parents": par, "kids": kids,
            "spec": spec, "suggested": out}


def unsupported(v, ref=None):
    """A suggestion the markers do not support: its score is below LOW_SCORE, or the best type of another lineage
    group (lymphoid, myeloid, stromal, endothelial, epithelial, ...) is within LOW_MARGIN of it. A close call between
    two types of one group (CD4 vs CD8 T cell, conventional vs mature dendritic cell) is a question of subtype, not of
    identity, and does not count. v: one entry of score_groups' `suggested`."""
    ref = REFERENCE if ref is None else ref
    if v["score"] < LOW_SCORE:
        return True
    if v.get("margin") is None or v["margin"] >= LOW_MARGIN:
        return False
    # a subtype named by the panel families (scrna_subtypes) is judged by the reference type it refined
    label = v.get("refined_from") or v["label"]
    g1, g2 = (ref.get(label) or {}).get("group"), (ref.get(v.get("next")) or {}).get("group")
    return g1 != g2


def _natural(s):
    import re
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", str(s)) if t]


def reference_for(tags=None):
    """The reference entries usable for data from tissues with these tags: the cross-tissue types, plus the
    tissue-specific types of those tissues (none when the tissue is unknown)."""
    tags = set(tags or ())
    drop = heme_restriction(tags)
    out = {}
    for name, e in REFERENCE.items():
        if drop is not None and drop(e.get("group")):
            continue
        t = set(e.get("tissues", ()))
        if t and not (t & tags):
            continue
        if e.get("developing") and "developing" not in tags:
            continue          # developing-tissue types: only with a fetal / embryonic stage in the metadata
        if name in V18_TYPES and "no_new_types" in os.environ.get("BA_SCRNA_ABLATE", ""):
            continue          # evaluation switch (eval/SCRNA-DIAGNOSIS-4.md ablations)
        if tags & set(e.get("not_tissues", ())):
            continue
        out[name] = e
    return out
