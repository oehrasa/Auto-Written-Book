# Ashurbanipal-side templates

The data repo lives separately (default `../Ashurbanipal`). Copy these files
into it when setting up contributions:

```
.github/workflows/validate-submission.yml
.github/CODEOWNERS
.github/pull_request_template.md
CONTRIBUTING.md
tools/validate_submission.py     # from this repo's tools/
tools/submission_rules.py        # copy of booklib/submission_rules.py
```

Then, in the Ashurbanipal repo:

1. Create the `staging` branch: `git checkout -b staging && git push -u origin staging`.
2. Protect `main` (require PR + review, no force-push) and `staging`
   (require the validate-submission check).
3. Configure GitHub Pages to deploy from `main` only.
4. Enable "Require approval for first-time contributors" in Actions settings.
5. Pin the actions in the workflow to full commit SHAs.

`staging` is never served by Pages, so unreviewed raw text never becomes
public library content. The maintainer promotes submissions to `main` with
`awb publish`.
