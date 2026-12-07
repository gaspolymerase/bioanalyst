# Running NotebookLM and a Claude project on the lab (by hand, in the browser)

Both baselines get the same 23 documents (`D/kb_lab/docs/*.md`, D = `~/Code/cs2680-scratch/benchanalyst-data`;
one per analysis: experiment sheet, report, output tables), the same instructions as BenchAnalyst's
chat, and the same 109 questions (`eval/kb/questions.jsonl`), one question per fresh conversation.
Do not upload anything from `D/kb_private/`, `raw_seaad*`, `labels/`, or this repo.

Before starting, make the answer sheets (one per system and run):

```sh
cd ~/Code/cs2680/project
mkdir -p eval/results/2026-11-kb
python3 eval/kb/score_chat.py template --out eval/results/2026-11-kb/notebooklm_r1.csv
python3 eval/kb/score_chat.py template --out eval/results/2026-11-kb/claude_project_r1.csv
```

Each row has `qid, question, answer, sources_cited, asked_at, notes`. Paste the question text
exactly as written (copy it from the CSV); do not rephrase, add context, or ask follow-ups.

## Instructions given to both (same content as BenchAnalyst's chat system prompt)

```
You answer questions about a lab's experiments from the documents provided. Each document is one
finished analysis: its experiment sheet (date, assay, samples, donor conditions), its report, and
its output tables. Use only these documents; never answer from memory or invent a number. Every
number in your answer must come from a document: cite the document it comes from. Say which
analysis, samples and conditions each result comes from. If results disagree, say so plainly. If
the documents have nothing on the question, say that, and suggest the analysis that would answer it.
```

## NotebookLM

1. Open https://notebooklm.google.com (record the account type: free or Plus) and create a new
   notebook, "BenchAnalyst lab KB".
2. Add sources -> Upload -> select all 23 files in `D/kb_lab/docs/`. If `.md` is not accepted, make
   text copies and upload those instead:
   `mkdir -p ~/kb_docs_txt && for f in D/kb_lab/docs/*.md; do cp "$f" ~/kb_docs_txt/$(basename "${f%.md}").txt; done`
   Check the source list shows 23 sources, all ticked.
3. Chat settings (the slider icon in the chat panel, "Configure chat"): conversational style
   Custom, paste the instructions above; response length Default. Save.
4. For each question in order:
   - clear the conversation first (chat panel menu -> "Delete chat history"), so no earlier answer is
     in context;
   - paste the question, send, wait for the full answer;
   - copy the answer (copy button under it) into `answer`;
   - in `sources_cited`, list the documents its citation markers point to (hover a marker to see the
     source name; e.g. `ihc_neun_H20.33.011; elisa_ptau_ripa`), or `none`;
   - fill `asked_at` (date and time) and, in `notes`, anything unusual (an error and retry, a
     refusal, a truncated answer).
5. When done, note at the top of `notes` for Q001 the date, the NotebookLM model if shown, and
   whether the 23 sources were Markdown or text.

## Claude project

1. Open https://claude.ai -> Projects -> Create project, "BenchAnalyst lab KB".
2. Set the project instructions to the text above.
3. Add the 23 files from `D/kb_lab/docs/` to the project knowledge. Check all 23 are listed.
4. Turn off anything that would carry answers between conversations: in Settings, memory and
   "search and reference past chats" off for the duration (switch them back afterwards). Do not
   enable web search or other connectors in these chats.
5. Pick the model once and keep it for all 109 questions (record the exact model name shown in the
   model picker, and whether extended thinking is on; recommended: the default model, extended
   thinking off).
6. For each question: start a new chat inside the project, paste the question, send, copy the
   whole answer into `answer`, list the file names it cites in `sources_cited` (or `none`), fill
   `asked_at`, and note anything unusual.

## Runs

The protocol asks for at least 3 runs per system. By hand that is 654 questions for the two
baselines; one run each (218 questions, about 4-6 hours) is what fits before Nov 30. If one run is
all that is done, report it as one run and say so. Extra runs go in `notebooklm_r2.csv`, etc.

## Scoring

```sh
R=eval/results/2026-11-kb
python3 eval/kb/score_chat.py sheet --truth ~/Code/cs2680-scratch/benchanalyst-data/kb_private/truth.jsonl \
  --answers benchanalyst:1:$R/benchanalyst_r1.jsonl --answers benchanalyst:2:$R/benchanalyst_r2.jsonl \
  --answers benchanalyst:3:$R/benchanalyst_r3.jsonl \
  --answers notebooklm:1:$R/notebooklm_r1.csv --answers claude_project:1:$R/claude_project_r1.csv \
  --out $R/grading.csv --fill-auto --blind 1
# open grading.csv, grade the empty grade_* cells by reading (DESIGN.md: tolerances and the 1 / 0.5 / 0 rule)
python3 eval/kb/score_chat.py summary $R/grading.csv
```

For the baselines, `grade_numbers_cited` = y when every number in the answer carries a citation to
a document that contains that number (check the document), n when any number has none or cites a
document without it, na when the answer has no numbers.
