# Export HDCytoData flow benchmarks (expert-gated rare populations) to CSV for make_rare_task.py.
#   Rscript eval/hdcyto_export.R RDA_DIR OUT_DIR [Nilsson_rare Mosmann_rare]
# RDA_DIR holds <name>_SE.rda, fetched from ExperimentHub (Nilsson_rare_SE = EH2248,
# Mosmann_rare_SE = EH2250: https://experimenthub.bioconductor.org/fetch/<number>). Loading the
# files directly avoids the HDCytoData/ExperimentHub packages, whose AnnotationHub dependency
# did not build here (png fails to load against Homebrew libpng).
# Writes OUT_DIR/<name>/{events.csv, labels.csv, channels.csv}; values are untransformed.
suppressPackageStartupMessages(library(SummarizedExperiment))
args <- commandArgs(trailingOnly = TRUE)
rda <- args[1]
out <- args[2]
sets <- if (length(args) > 2) args[-(1:2)] else c("Nilsson_rare", "Mosmann_rare")
for (nm in sets) {
  env <- new.env()
  load(file.path(rda, paste0(nm, "_SE.rda")), envir = env)
  se <- get(ls(env)[1], envir = env)
  d <- file.path(out, nm)
  dir.create(d, recursive = TRUE, showWarnings = FALSE)
  x <- assay(se, "exprs")
  write.csv(x, file.path(d, "events.csv"), row.names = FALSE)
  write.csv(as.data.frame(rowData(se)), file.path(d, "labels.csv"), row.names = FALSE)
  write.csv(as.data.frame(colData(se)), file.path(d, "channels.csv"), row.names = FALSE)
  cat(nm, nrow(x), "events,", ncol(x), "channels\n")
  print(table(rowData(se)$population_id))
  print(as.data.frame(colData(se)))
}
