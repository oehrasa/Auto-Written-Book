# Security policy

## Supported versions

Only the latest release published on PyPI is supported.

## Reporting a vulnerability

Please **do not open a public issue**. Report privately through
[GitHub Security Advisories](https://github.com/oehrasa/Auto-Written-Book/security/advisories/new)
("Report a vulnerability" on the Security tab).

Include what you were doing, the version (`awb --version`-style info is in
`pyproject.toml`), and a minimal reproduction if you have one. I aim to
acknowledge reports within 7 days and to publish a fix plus advisory once a
release is out.

## Scope

In scope:

- the `auto-written-book` Python package and its `awb` CLI
- the submission validator (`booklib/submission_rules.py`, `tools/`)

Out of scope:

- the Minecraft addon ([Oehrasa-Bookies-Addon](https://github.com/oehrasa/Oehrasa-Bookies-Addon))
- the content of Project Gutenberg texts
- the third-party mirrors the tool downloads from

## Trust model

Submissions are untrusted data. They are validated, stored on the non-served
`staging` branch, and only promoted to the published library by a maintainer.
Nothing from a submission is ever executed.
