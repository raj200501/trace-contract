# Releasing

The maintainer's checklist: the repository's settings on GitHub, the release `v0.1.0` and the full privacy scan of the
commits pushed after the release audit. The author does these steps: the build session could not change the
repository's settings, publish a release or push a tag (decision log D90, D94, D95), and the scan needs files kept
outside the repository. The steps moved here from [`STATUS.md`](STATUS.md) on 2026-12-23; when one is done, replace it
with a line that gives its date.

## Repository settings

* Make `main` the default branch (the repository's Settings, General, Default branch).
* Set the repository's description and topics (the About panel of the repository's page), for example the
  description in `pyproject.toml` and the keywords of `CITATION.cff`, hyphenated.
* Upload [`docs/figures/social_preview.png`](docs/figures/social_preview.png) as the social preview image (Settings,
  General, Social preview); `scripts/render_readme_figures.py` makes it from paper Figure 1.

## Release `v0.1.0`

The release that the paper's Section 10 names, with its tag. Its notes are in [`CHANGELOG.md`](CHANGELOG.md), and
its PDF is [`paper/TraceContract-v0.1.0.pdf`](paper/TraceContract-v0.1.0.pdf), which carries the paper's date,
December 23, 2026, the release's date (`\date` in `paper/main.tex`; fixed in D84, moved in D86, D94 and D96), which
`date-released` in `CITATION.cff` also gives.

1. Check that the files the build reads (`paper/main.tex`, `paper/sections/`, `paper/generated/` and
   `paper/references.bib`) are unchanged since the commit that built the PDF, so that the attached PDF is still their
   build; a change to a ledger, a script or `paper/README.md` does not change the PDF:

   ```bash
   git diff --quiet "$(git log -1 --format=%H -- paper/TraceContract-v0.1.0.pdf)" HEAD -- \
     paper/main.tex paper/sections paper/generated paper/references.bib && echo "paper sources unchanged"
   ```

   If it does not print `paper sources unchanged`, rebuild the PDF from the tracked files under `paper/` at the newest
   commit of `main`, as [`docs/reproduce.md`](docs/reproduce.md) says (with the commit in place of the tag, which does
   not exist yet), replace `paper/TraceContract-v0.1.0.pdf` with it, update its sha256 where `docs/reproduce.md` and
   `RELEASE_PDF_SHA256` in `scripts/check_all.py` give it, record the rebuild in the decision log, and push that
   commit first. Where the release's TeX is installed, `.venv/bin/python scripts/check_all.py --only pdf` rebuilds the
   PDF from `HEAD` and compares it with the committed file and the recorded sha256.
2. On the repository's Releases page, draft a new release and create the tag `v0.1.0` on publish, with the newest
   commit of `main` as its target.
3. Attach `paper/TraceContract-v0.1.0.pdf`.
4. Take the release notes from [`CHANGELOG.md`](CHANGELOG.md), with each link made absolute: the path after
   `https://github.com/raj200501/trace-contract/blob/v0.1.0/`.

## The full scan of the commits after D86

The commits after D86 (`f636f94` onwards) were pushed after a scan with the generic rules only: the private markers,
the AIDev files and the natural data were not available to the build session (D87 onwards). Run the pre-push scan of
[`paper/README.md`](paper/README.md), with the private markers and the natural checks, after `git fetch origin`, on a
branch made from `origin/main` whose upstream is a branch at `04682b5` (D86), so that it scans exactly those commits:
`git log --oneline @{upstream}..HEAD` must list `f636f94` (D87) up to the newest commit of `main`, and the scan must
exit 0. The scan prints no commit count, so an empty or a shorter range, from a stale `origin/main`, would also pass.
Afterwards, `git switch main && git branch -D scan-after-d86 scan-base` removes the two branches. With
`--all-history` the scan would also report the findings in the earlier, disclosed history (D44, D46).

```bash
git fetch origin && git branch scan-base 04682b5 && git switch -c scan-after-d86 origin/main && git branch --set-upstream-to=scan-base
git log --oneline @{upstream}..HEAD   # must list f636f94 (D87) up to the newest commit of main; an empty or shorter list means a stale origin/main
.venv/bin/python -I scripts/scan_tracked_files.py --private-markers <file kept outside the repository> --aidev-logins <AIDev directory> --natural-texts data/natural/tasks
```
