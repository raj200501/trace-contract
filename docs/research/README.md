# Research notes and reviews

Model-written literature notes and reviews, not reviewed by a person. Model agents of the build session (see the
glossary in [`docs/README.md`](../README.md)) wrote the nine notes in [`notes/`](notes/), which the research brief
([`docs/research_brief.md`](../research_brief.md)) synthesises, and then the reviews and the citation check in this
folder, which checked the brief. Their prompts are exported in
[`experiments/prompts/workflows/`](../../experiments/prompts/workflows/) (the research sweep for the notes, the brief
verification for the reviews and the bibliography). No person has reviewed any of these files.

Read them as dated records. Each file states the date on which its sources were read; the tables below give that date
as the file states it. A source may have changed since. Several files state their rule for quotations at the top
(verbatim, at most two sentences, with the section named); the downloaded copies are not in the repository
(`data/manifests/third_party_downloads.json` lists them).

Placeholders in these files stand for directories outside the repository on the build host:

* `<scratchpad>`: the build session's temporary scratch directory;
* `<download-dir>`: the directory that held the review steps' downloads;
* `<clone-dir>`: the directory that held the read-only reference clones.

The study's own checkout on that host is called "the study repository".

Reviewers who label candidates must not open this folder before their labels are merged (`docs/README.md`).

## Notes (`notes/`)

| File | Topic | Date as the file states it |
| --- | --- | --- |
| [`corrections.md`](notes/corrections.md) | user corrections and feedback in coding-agent interactions | access date 2026-11-13 (UTC) for every source |
| [`env_synthesis.md`](notes/env_synthesis.md) | executable software-engineering task and environment synthesis (SWE-smith, R2E-Gym, SWE-Hub, ScaleSWE and successors) | access date 2026-11-13 (UTC) for every source |
| [`harbor.md`](notes/harbor.md) | a version-pinned integration spec for Harbor 0.25.0 | access date 2026-11-13 (UTC) for every source |
| [`industry_essay.md`](notes/industry_essay.md) | the problem statement of an industry essay on production traces (Guo and Siddiqi, byline 2026-10-01), which the brief §1 and the paper cite; named `sfdata.md` until 2026-12-23 | access date 2026-11-13 (UTC); privacy and rights revision 2026-11-18; revised 2026-12-23 |
| [`newest_closest.md`](notes/newest_closest.md) | a search for the newest and closest work, 2025 to 2026 (focus August to November 2026) | access date 2026-11-13 (UTC) for every source |
| [`swechat.md`](notes/swechat.md) | SWE-chat as a candidate natural data source | access date 2026-11-13 (UTC) for every source |
| [`trace2eval.md`](notes/trace2eval.md) | a close reading of Trace2Eval (arXiv 2611.06506) | access date 2026-11-13 (UTC) for every source |
| [`training_and_datasets.md`](notes/training_and_datasets.md) | (A) TRACE disambiguation and failure-driven training; (B) alternative sources of agent traces | access date 2026-11-13 (UTC) for every source |
| [`verifier_fidelity.md`](notes/verifier_fidelity.md) | verifier inadequacy, reward hacking and task-review practice for coding tasks | access date 2026-11-13 (UTC) for every source |

## Reviews of the brief and the citation check

| File | What it is | Date as the file states it |
| --- | --- | --- |
| [`review_novelty_close.md`](review_novelty_close.md) | novelty review A: a close reading of the closest works' full texts against the claim of decision log D25 | access date 2026-11-13 (UTC) for every source |
| [`review_novelty_search.md`](review_novelty_search.md) | novelty review B: a fresh search for work not in the brief | access date 2026-11-18 (UTC) for every source |
| [`review_fact_check.md`](review_fact_check.md) | a fact check of 30 load-bearing statements of the brief | checks of 2026-11-18 (UTC); the brief's access date is 2026-11-13 |
| [`verified_bibliography.md`](verified_bibliography.md) | a citation check of every work cited in the brief §2 to §3 and in the paper draft, with the mismatches found | 2026-11-18 (UTC); its section "Added for the paper on 2026-11-21" was checked on 2026-11-21 |
| [`verified_bibliography.bib`](verified_bibliography.bib) | the companion BibTeX file: 181 entries whose metadata was taken from a primary page; most entries of `paper/references.bib` are copied from it (that file's header says which) | primary pages fetched on 2026-11-18 (UTC) |

The brief and these files describe the project as it stood when they were written: they name protocol versions,
decision-log entries and paper files of that time, and some of those files were later retired (the manuscript's
restructure, D79). For the current state, see [`STATUS.md`](../../STATUS.md) and the decision log.
