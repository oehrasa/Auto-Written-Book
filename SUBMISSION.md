# Submitting a book to the Ashurbanipal library

The public library lives in [Ashurbanipal](https://github.com/oehrasa/Ashurbanipal)
and is served by GitHub Pages from its `main` branch. In-game, the AutoBookshelf
addon's **BookImporter** reads `index.json`, lets the player pick a book, and
turns each `.txt` into one or more Minecraft written books (100 pages per book).

There are two ways a book gets in.

## 1. You own the library (direct)

The maintainer runs the normal pipeline, which cleans the text and pushes the
result:

```bash
python gutenberg_scraper.py     # or: python awb.py gutenberg
python pdfcon.py                # or: python awb.py pdf
# confirm the prompts, then publish when asked
```

## 2. Someone else contributes (PR-only)

Contributors never write to `main` and never edit `index.json`. They submit
**raw text + provenance**, and the maintainer cleans and publishes it.

### Contributor steps

```bash
# one-time: install the tool and fork the library
pip install auto-written-book
gh repo fork oehrasa/Ashurbanipal --clone=false

# pick a Gutenberg book, then:
awb submit --gutenberg-id 158
# or submit raw text you already have:
awb submit --gutenberg-id 158 --file pg158.txt
```

`awb submit`:

1. looks the ID up in the Gutenberg catalog;
2. downloads the raw text (or uses `--file`) and normalizes CRLF to LF;
3. checks size, UTF-8, control/bidi characters, HTML, hash and duplicates;
4. writes `submissions/<id>/raw.txt` + `submission.json` into your Ashurbanipal clone;
5. with `--pr`, creates a branch, commits (DCO sign-off), pushes, and opens a PR
   against **`staging`** (without `--pr` it prints the git/gh commands).

Manual fallback:

```bash
cd Ashurbanipal && git checkout staging
git checkout -b submission/pg158-<sha8>
mkdir -p submissions/<id> && cp pg158.txt submissions/<id>/raw.txt
# write submissions/<id>/submission.json (see the schema below)
git add submissions/<id> && git commit -s -m "Submission: Gutenberg #158"
git push -u origin HEAD
gh pr create --repo oehrasa/Ashurbanipal --base staging \
  --title "[Submission] Gutenberg #158" --body-file .github/pull_request_template.md
```

`submission.json`:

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

### What CI checks (and what it does not)

The `validate-submission` workflow only inspects the PR:

- changes are limited to `submissions/**` (additions only);
- exactly `raw.txt` and `submission.json`, size cap, valid UTF-8;
- no NUL/control/bidi characters, no HTML page;
- JSON schema and allowed enum values;
- `content_sha256` matches `raw.txt`;
- no duplicate of an already-published book.

CI **never cleans text, never writes to the library and never publishes.**

### Maintainer steps

1. Review the PR (content policy, provenance, duplicates).
2. Merge it into **`staging`** (never served by Pages).
3. Promote it:

```bash
cd Ashurbanipal && git checkout staging && git pull
awb publish --path submissions/<id> --yes
```

`awb publish`:

1. re-validates the bundle;
2. re-downloads the canonical Gutenberg text and compares similarity (rejects mismatches);
3. runs the **same** `clean_text` + `limit_blank_lines` used by the direct pipeline;
4. assigns `Group/Base VnP.txt` via the next free volume number;
5. writes the sidecar with `gutenberg_id`, `source_url`, `license`, `raw_sha256`, `content_sha256`;
6. deletes the staging folder, rebuilds `index.json`, and offers to push.

4. Push `main`; GitHub Pages redeploys and the book appears in the in-game library.

## Why raw text is cleaned by the maintainer

The cleaning code is identical either way (`booklib.text_clean.clean_text`). The
difference is trust: a contributor could submit uncleaned text, a forged title,
or a hand-edited manifest. By keeping the PR on `staging`, validating it, and
cleaning it in the maintainer's publish step, only reviewed, provenance-checked
content ever reaches the served branch.

## Policy (v1)

- Accepted: Project Gutenberg (public domain in the US).
- Later, after review: Standard Ebooks, Wikisource, HathiTrust PD.
- Not accepted: fan translations, in-copyright works, publisher freebies,
  binaries, archives, HTML/JS, or changes to `index.json`/workflows/scripts.
- By submitting, you dedicate the text to CC0-1.0 and confirm you have the right to do so.
- One book per PR.

## Common problems

- **`400 Non-user identities cannot create new projects`** (PyPI publish): the
  trusted publisher's project name must match `[project] name` exactly.
- **Windows CRLF rejected as control characters**: fixed by normalizing to LF in
  `awb submit`; make sure you're on the latest version.
