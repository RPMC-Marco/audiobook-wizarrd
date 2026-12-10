# Privacy

These rules apply to every commit, issue, pull request, workflow log, and image.

The public repository holds the program and synthetic examples. Deployment notes for a real server stay outside git.

Do not commit:

- Addresses of a home or hosting network, host names, or SSH details
- Account names, user ids, or library ids from a real server
- Filesystem paths from a personal computer or NAS
- Passwords, API keys, tokens, or session cookies
- A real audiobook inventory, listening history, statistics, or recommendations
- Database files, exports, or backups
- Compose files or environment files that describe a live server
- Logs that contain any of the above

Use the synthetic fixtures under `backend/extensions/tests`. Automated checks are `scripts/privacy_scan.py` and gitleaks. A machine-local denylist may live at `security/denylist.local`. That file is gitignored. Do not paste it into an issue.

`scripts/privacy_scan.py --staged` must pass before a commit is created. Review `git diff --cached` as well.

Docker builds ignore secrets, database files, and private notes. See `.dockerignore`. Images are published only when an `ext-v*` tag is pushed, and nothing in this repository deploys them to a running server.
