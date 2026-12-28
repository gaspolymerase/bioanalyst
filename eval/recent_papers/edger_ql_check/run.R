suppressMessages(library(edgeR)); a <- commandArgs(TRUE); out <- a[1]; n <- as.integer(a[2])
C <- as.matrix(read.csv(file.path(out, "counts.csv")))
grp <- factor(rep(c(0, 1), each = n)); d <- DGEList(C, group = grp)
X <- model.matrix(~grp); d <- estimateDisp(d, X, robust = TRUE)
f <- glmQLFit(d, X, robust = TRUE, legacy = TRUE); q <- glmQLFTest(f, coef = 2)
tt <- topTags(q, n = Inf, sort.by = "none")$table
write.csv(data.frame(logFC = tt$logFC, F = tt$F, PValue = tt$PValue, FDR = tt$FDR, disp = d$trended.dispersion,
  df_prior = f$df.prior, s2_post = if (is.null(f$s2.post)) f$var.post else f$s2.post), file.path(out, "edger.csv"), row.names = FALSE)
cat("common", d$common.dispersion, "df.prior median", median(f$df.prior), "\n")
