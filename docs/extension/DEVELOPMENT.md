# Development and releases

Live baseline is official **v0.36.0** with extended release `ext-v0.3.5`. Remotes:

- `origin` — this fork
- `upstream` — `moritzfrey95-beep/audiobook-wizarrd` (fetch only; push is disabled)

Branches:

| Branch | Role |
|---|---|
| `baseline/v0.13.0` | The official tag, with no custom commits |
| `dev` | Integration branch for the extension |
| `release` | Same tested commit as `dev` when a milestone is ready to build. Not deployed automatically |
| `fix/metrics-monitored` | Upstream candidate: null monitoring |
| `fix/metrics-week-user` | Upstream candidate: personal week hours |
| `fix/chapters-region` | Upstream candidate: chapter region follows the shop |
| `ext/hook` | Loader and Docker copy only |

## Checks

GitHub Actions workflow `extension.yml` runs on `dev`, `release`, `ext/**`, `fix/**`, `sync/**`, `simplify/**`, and pull requests:

- pytest, including `backend/extensions/tests`
- frontend build
- Docker image build with the speech-to-text extra left off
- gitleaks
- `scripts/privacy_scan.py`

The workflow token stays read-only.

## Images

`release-image.yml` pushes to GHCR only for a tag named `ext-v*`. It does not tag `latest` and it does not deploy. Publishing a tag is a separate decision. Production rollout of any digest requires an explicit approval outside this repository.

## Upstream updates

`upstream-sync.yml` is started by hand. It fetches the official repository, attempts a merge, and runs pytest. It does not push and it does not open a pull request by itself. If the merge fails, fix `mcp.py` or `store.py`, rerun the extension tests, and only then merge into `dev`.

`ABW_EXT=0` is the runtime switch if a new upstream release breaks the loader. `ABW_VPN=0` (the default) hides the VPN administration UI.

## First extension candidate

Upstream is `0.36.0`. The remaining extension version is `0.2.0`, mode `preview`. Published image tags include `ext-v0.1.0` through `ext-v0.3.5` after that tag is published. Personal acceptance notes stay outside this repository.

`ABW_EXT=0` removes only the remaining custom tools. Native listening tools stay.

## License

GNU GPL-3.0, the same as AudioBook Wizarrd by Moritz Frey. Keep `LICENSE`. The extension is part of that program when it is distributed with it. The BiffstaGaming server is MIT and is a behavioural reference only. Its source is not included here.
