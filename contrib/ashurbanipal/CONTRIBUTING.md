# Contributing books

This repo is the public library served at
https://oehrasa.github.io/Ashurbanipal. `main` is publish-only: open PRs
against **`staging`**.

## Accepted sources

- **Project Gutenberg** (public domain in the US) - the only source accepted
  in v1.
- Later, after manual review: Standard Ebooks, Wikisource, HathiTrust PD.

Not accepted: fan translations, in-copyright works, publisher freebies,
binaries, archives, HTML/JS, or changes to `index.json`/workflows.

## Submitting

1. Fork this repo and open a PR against `staging`.
2. Add exactly one folder:
   ```
   submissions/<id>/raw.txt
   submissions/<id>/submission.json
   ```
3. `submission.json`:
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
4. CI checks file types, size, UTF-8, control/bidi characters, the schema,
   the hash, and that nothing outside `submissions/` changed.
5. A maintainer verifies the Gutenberg provenance, cleans the text and
   publishes it to `main` with `awb publish`.

`raw.txt` is the unmodified Gutenberg text. Do not clean it yourself.

By submitting you dedicate the text to CC0-1.0 and confirm you have the
right to do so.

## Library layout

`Group/Base VnP.txt` plus a `.meta.json` sidecar. `index.json` is generated -
never edit it by hand.
