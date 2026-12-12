# Submitting a book to the Ashurbanipal library

The library lives in [Ashurbanipal](https://github.com/oehrasa/Ashurbanipal) and
is served by GitHub Pages from its `main` branch. In-game, the AutoBookshelf
addon's **BookImporter** reads `index.json`, lets the player pick a book, and
turns each `.txt` into one or more Minecraft written books (100 pages per book).

There are two ways a book gets in:

| Who | What they do | Can they write to `main`? |
|---|---|---|
| Maintainer | runs the normal pipeline, cleans and pushes `staging`, then promotes | only via promote (direct `main` push is an admin-only emergency bypass) |
| Contributor | opens a PR with **raw text + provenance** | no |

---

## Terminal UI (same app, two roles)

Launch the role you need:

```bash
awb tui --role contributor   # find books → prepare raw submission → open PR
awb tui --role maintainer    # find/process books, review submissions, publish, promote
awb tui                      # defaults to contributor
```

You can also switch role from the header dropdown. Switching to Maintainer asks
for confirmation and is **only a UI preference**: it grants no GitHub rights.
Publish/commit/promote/delete actions still require confirmation and your real
git/GitHub permissions; GitHub branch protection remains the security boundary.

The TUI needs at least an **80×24** terminal. Verify its layout at several sizes with:

```bash
python scripts/verify_tui.py
```

Screen meanings:

| Screen | What it does | What it does *not* do |
|---|---|---|
| **Home** | Shows role, branch, dirty files, queue/submission/library counts and the next recommended step | — |
| **Add books** | Multi-select PDFs, Gutenberg results or EPUB/MD/TXT files (`Space` toggles, select-all button); inspector shows suggested group/base | Does not download/process yet |
| **Processing** | “Process selected locally” downloads/extracts, cleans and writes local `.txt` files; progress bar + per-item stage (download/extract/clean/write), elapsed/heartbeat, and “Stop after current” show whether it is still working | Does not rebuild index, commit, push, open a PR, or publish |
| **Submissions** (contributor) | Prepare/validate a raw bundle and open its PR | Does not clean or publish |
| **Submissions** (maintainer) | Publish selected submissions (verify + clean), rebuild index, commit staging, promote to `main`; the publish-plan panel lists the selected bundle, problems and pending commit paths | Each step is separate and confirmed |
| **Library** | Search books; maintainer rename/renumber/delete (with backup + confirmation), restore missing files from TUI backups, or restore tracked files from git (confirmed, discards uncommitted tracked changes) | Delete/rename/restore are not contributor actions |

Suggested maintainer sequence for a submission:

```bash
# in the TUI: Submissions → select bundle(s) → Publish selected
#             → Rebuild index → Commit staging → Promote staging → main
```

Add your own book as maintainer (TUI):

1. Launch `awb tui --role maintainer` from a checkout whose Ashurbanipal clone is on `staging`.
2. **Add books**: pick PDF folder, Gutenberg or Import file. Click the table (or `Tab` to it), press `Space` to toggle rows, or **Select all** for every filtered row — the checkbox column stays pinned. Check the inspector for the suggested group/base and duplicate status (`on origin` / `local only`).
3. Click **Queue selected**. Duplicates ask for confirmation first.
4. **Processing**: select queued rows (`Space`), click **Process locally**, and watch the stage/progress/heartbeat. This only writes local `.txt` + sidecar files.
5. **Submissions**: click **Rebuild index**, review the publish plan and dirty paths, then **Commit staging**.
6. Click **Promote to main** and confirm. Pages redeploys from `main`.

Equivalent CLI for steps 3–6 is `awb queue …`, `awb library rebuild-index`, `awb publish … --commit --push` (submissions) and `awb promote --yes`.

Equivalent CLI:

```bash
awb publish --path submissions/<id> --yes --commit --push
awb promote --yes
```

### What “only staging” means

`staging` is the integration/quarantine branch: contributor PRs merge there and
the maintainer cleans/publishes there. GitHub Pages serves **`main`**, so
nothing becomes available in-game until `staging` is promoted to `main`.

---

## Contributor: submit a book (CLI)

### 0. One-time setup

```bash
pip install auto-written-book          # or: pip install -e . from this repo
gh auth login                          # so the tool can open the PR
gh repo fork oehrasa/Ashurbanipal --clone=false
```

### 1. Find a Gutenberg book

Use `awb gutenberg` (interactive) or just note the ID from
<https://www.gutenberg.org>.

### 2. Submit

```bash
# one book: validates, prepares the bundle, opens the PR
awb submit --gutenberg-id 158 --pr

# several books: one PR per book
awb submit --gutenberg-id 158 --gutenberg-id 1342 --pr

# text you already downloaded (single ID only)
awb submit --gutenberg-id 158 --file pg158.txt --pr
```

Without `--pr`, the tool prints the exact git/gh commands instead of running
them.

What `awb submit` does:

1. looks the ID up in the Gutenberg catalog;
2. downloads the raw text (or uses `--file`) and normalizes CRLF to LF;
3. checks size, UTF-8, control/bidi characters, HTML, hash and duplicates;
4. writes `submissions/<id>/raw.txt` + `submission.json` into your Ashurbanipal clone;
5. with `--pr`: checks that `origin` is *your* fork, creates or reuses the branch,
   commits with DCO sign-off, pushes, and opens a PR against **`staging`**
   (or reports the PR if one is already open).

You never touch `index.json` or `main`.

### 3. Respond to review

If asked for changes, update the branch (the same `awb submit ... --pr` reuses it)
and push. A maintainer merges when it's accepted.

---

## Maintainer: review, clean and publish (CLI)

### 1. Review the PR

Check content, provenance, duplicates and the policy below. CI has already
checked the technical shape.

### 2. Merge into `staging`

Merge the PR into **`staging`** (never served by Pages). Then:

```bash
cd Ashurbanipal
git checkout staging && git pull
```

### 3. Clean and publish

```bash
awb publish --path submissions/<id> --yes --commit --push
```

`awb publish`:

1. re-validates the bundle;
2. re-downloads the canonical Gutenberg text and compares similarity (rejects mismatches);
3. runs the **same** `clean_text` + `limit_blank_lines` as the direct pipeline;
4. assigns `Group/Base VnP.txt` using the next free volume number;
5. writes the sidecar with `gutenberg_id`, `source_url`, `license`,
   `raw_sha256`, `content_sha256`;
6. deletes the staging folder and rebuilds `index.json`;
7. with `--commit --push`, commits those exact paths and pushes `staging`.

Without `--commit/--push` it only writes the files.

### 4. Promote to the served branch

```bash
awb promote --yes
```

This merges `origin/staging` into `main` and pushes it. GitHub Pages redeploys
and the book appears in the in-game remote library.

---

## `submission.json` schema

```json
{
  "schema_version": 1,
  "source": "gutenberg",
  "source_id": "158",
  "source_url": "https://www.gutenberg.org/ebooks/158",
  "license": "public-domain-us",
  "public_domain_basis": "Published before 1929; public domain in the United States.",
  "attestation": true,
  "content_sha256": "<sha256 of raw.txt>"
}
```

## What CI checks (and does not)

The `validate-submission` workflow only inspects the PR:

- changes are limited to `submissions/**` (additions only);
- exactly `raw.txt` and `submission.json`, size cap, valid UTF-8;
- no NUL/control/bidi characters, no HTML page;
- JSON schema and allowed enum values;
- `content_sha256` matches `raw.txt`;
- no duplicate of an already-published book.

CI **never cleans text, never writes to the library and never publishes.**

## Policy (v1)

- Accepted: Project Gutenberg (public domain in the US).
- Later, after review: Standard Ebooks, Wikisource, HathiTrust PD.
- Not accepted: fan translations, in-copyright works, publisher freebies,
  binaries, archives, HTML/JS, or changes to `index.json`/workflows/scripts.
- By submitting, you dedicate the text to CC0-1.0 and confirm you have the right to do so.
- One book per PR.

## Why the maintainer cleans raw text

The cleaning code is identical either way (`booklib.text_clean.clean_text`).
The difference is trust: a contributor could submit uncleaned text, a forged
title, or a hand-edited manifest. Keeping the PR on `staging`, validating it, and
cleaning it in the maintainer's publish step means only reviewed,
provenance-checked content reaches the served branch.

## Troubleshooting

- **`origin` is the upstream repo, not your fork** – `gh repo fork oehrasa/Ashurbanipal --clone --remote`.
- **`gh auth login` required** – the tool needs GitHub CLI auth to open the PR.
- **Accidentally deleted library books** – if nothing was committed, use Library → **Restore tracked** (restores tracked files/index from git) and/or **Restore backups** (copies missing files from `~/.cache/awb/backups`, never overwrites), then Rebuild index. Do not commit the deletions.
- **Windows CRLF rejected as control characters** – normalizing to LF is handled by `awb submit`; use the latest version.
- **PyPI upload: `400 Non-user identities cannot create new projects`** – the trusted publisher's project name must match `[project] name` exactly.
