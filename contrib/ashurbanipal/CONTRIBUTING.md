# Contributing books

This repo is the public library served at
<https://oehrasa.github.io/Ashurbanipal>. `main` is publish-only; open PRs
against **`staging`**.

## Accepted sources (v1)

- **Project Gutenberg** (public domain in the US) — the only source accepted
  in v1.
- Later, after manual review: Standard Ebooks, Wikisource, HathiTrust PD.

Not accepted: fan translations, in-copyright works, publisher freebies,
binaries, archives, HTML/JS, or changes to `index.json`/workflows/scripts.

## Contributor steps

### 1. One-time setup

```bash
pip install auto-written-book
gh auth login
gh repo fork oehrasa/Ashurbanipal --clone=false
```

### 2. Submit

Either use the terminal UI:

```bash
awb tui --role contributor
# Add books → Gutenberg → Space to multi-select → Prepare submission(s)
# Submissions → Validate selected bundle → Open pull request
```

or the CLI, from a clone of your fork:

```bash
awb submit --gutenberg-id 158 --pr
# several books: one PR each
awb submit --gutenberg-id 158 --gutenberg-id 1342 --pr
```

`awb submit` validates the text, writes
`submissions/<id>/raw.txt` + `submission.json`, and (with `--pr`) opens the PR
against `staging`. Without `--pr` it prints the git/gh commands instead.
Rerunning it reuses the branch or reports the already-open PR.

### 3. Review

Respond to review comments and push updates. A maintainer merges it when
accepted.

## Maintainer steps

In the TUI (`awb tui --role maintainer`, Submissions tab), publish, rebuild,
commit staging and promote are separate confirmed steps. Equivalent CLI:

```bash
# after merging the PR into staging
cd Ashurbanipal && git checkout staging && git pull
awb publish --path submissions/<id> --yes --commit --push
awb promote --yes
```

- `awb publish` verifies provenance, cleans the raw text, writes
  `Group/Base VnP.txt` + sidecar, removes the staging folder and rebuilds
  `index.json`. `--commit --push` commits exactly those paths to `staging`.
- `awb promote` merges `origin/staging` into `main` and pushes it, so GitHub
  Pages redeploys.

## `submission.json`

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

## CI

The `validate-submission` workflow checks only the PR: `submissions/**`
additions, allowed file types and sizes, UTF-8, no control/bidi characters, the
schema, the hash, and duplicates. It never cleans or publishes.

By submitting you dedicate the text to CC0-1.0 and confirm you have the right to
do so.

## Library layout

`Group/Base VnP.txt` plus a `.meta.json` sidecar. `index.json` is generated and
never edited by hand.
