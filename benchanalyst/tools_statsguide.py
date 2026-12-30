"""stats_advice: the statistics guide (stats_guide.py, docs/STATISTICS-GUIDE.md) as a tool the agent calls before it
chooses a test. It reads the guide and computes nothing from the data; it stores nothing."""

from . import stats_guide
from .tools import ToolError, tool


@tool("Look up which statistics fit an experiment before choosing a test: the unit of replication (animals, donors, "
      "independent cultures; never cells, wells or events), the recommended test for a design and how to run it in "
      "BioAnalyst, warnings for small n (e.g. a rank test with 3 vs 3 cannot reach p < 0.05), common mistakes, known "
      "gaps and the sources. assay: flow, scrna, bulkrna, proteomics, elisa, multiplex, platereader, qpcr, "
      "westernblot, gel, ihc, ihc3d, calcium, survival, tumour or general (a tool prefix such as wb or bulk works "
      "too). question: optional, in words (e.g. 'percent positive cells, 4 mice per group, SEM or SD?').",
      {"assay": {"type": "string"}, "question": {"type": "string"},
       "design": {"type": "string", "description": "a compare_groups design (two_group, paired, multi_group, repeated, "
                                                   "two_group_rank, paired_rank, multi_group_rank) or an assay's own "
                                                   "(e.g. pseudobulk_de, km_logrank, mixed_model)"},
       "n_per_group": {"type": "integer", "description": "biological replicates in the smallest group (pairs if "
                                                         "paired)"},
       "paired": {"type": "boolean", "description": "each subject measured under every condition"},
       "groups": {"type": "integer", "description": "number of groups compared"}},
      ["assay"])
def stats_advice(ws, assay, question=None, design=None, n_per_group=None, paired=None, groups=None):
    try:
        return stats_guide.advice(assay, design=design, n=n_per_group, paired=paired, groups=groups,
                                  question=question)
    except ValueError as e:
        raise ToolError(str(e)) from None
