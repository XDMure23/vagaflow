# Security Policy

## Reporting a vulnerability

Please **do not** open a public issue for security problems. Instead, use GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
on this repository, or email the maintainers.

We'll acknowledge your report as soon as we can and keep you updated on a fix.

## Handling of secrets & personal data

The application and browser automation run on your machine. When an external
LLM provider is configured, the tool may send job descriptions, profile facts,
resume excerpts, and form questions to that provider for scoring and drafting.
Review the provider settings and avoid putting identity documents in prompts.

- **Browser sessions** live in a persistent local profile (`browser_profile/`),
  never in the repo. Treat that directory like a credential and do not share it.
- **Your LLM API key** lives in `.env` (git-ignored). Never commit it.
- **Personal data** (`profile/intake.yaml`, `profile/learned_answers.yaml`, resumes,
  the SQLite DB, research notes, and generated documents) is git-ignored by default.
- **Local UI access** requires its private access link. Keep the token and browser
  profile private; bind the UI to loopback only.

Before sharing logs, screenshots, or a `data/jobs.xlsx` export, scrub anything that
identifies you or contains credentials.
