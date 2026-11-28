# Public release and private data

This repository is the application code. Candidate profiles, resumes, browser
sessions, email snapshots, application receipts, backups and the local resume
version repository belong on each user's machine. They are excluded from Git.

## Before publishing or opening a pull request

1. Run `python scripts/check_public_release.py` and review its findings. The
   same check runs in CI. It is a guardrail, not a guarantee that every possible
   identifying detail has been found.
2. Review `git diff --cached --name-only` and `git diff --cached` before each
   commit. Do not add `data/`, `output/`, `profile/` contents, `.env`, browser
   profiles, screenshots, logs, exported spreadsheets or backups.
3. Check commit history as well as the current files. Removing a secret from a
   later commit does not remove it from earlier commits. Revoke any exposed
   credential and rebuild the public branch from a clean point if needed.
4. Use a commit email you intend to make public, such as a GitHub no-reply
   address. Git commit metadata is visible even when the files are clean.
5. Open issues and pull requests with synthetic examples. Remove candidate
   names, phone numbers, email addresses, document numbers, application IDs and
   portal links containing personal tokens from logs and screenshots.

## First use by another person

Copy `profile/intake.example.yaml` to `profile/intake.yaml` and fill in your own
facts. Add your own resume under `profile/`; configure titles and locations in
`config.yaml`. The public defaults use review mode and dry run. Change them only
after checking the generated documents and the portals you intend to use.

The private `data/resume_repository/` has its own Git history for per-vacancy
LaTeX versions. Do not attach a public remote to that repository.

## Origin and license

This work builds on
[siddharthjain094/linkedin-ai-apply](https://github.com/siddharthjain094/linkedin-ai-apply)
and retains its AGPL-3.0-or-later license and attribution. The public release
starts with a clean commit because the source checkout had a shallow history.
Keep attribution and license notices when redistributing modified versions.
