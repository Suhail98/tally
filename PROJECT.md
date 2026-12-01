# PLAT-600 · Ship tally

> **Ticket PLAT-600.** The product team built **tally** (live polls) for next week's all-hands.
> It runs on their laptops. Take it to production on the shared VM: in a container, behind nginx
> with TLS, shipped **only** by a pipeline with security gates. **You have one week.**

The full brief (architecture, rules, timeline, a step-by-step guide, grading, FAQ) is the **PDF from your
instructor**. This page is the short version you keep next to your code.

## What you get

| | |
|---|---|
| This repo | Click **Use this template** → create **your own public repo** called `tally`. |
| A VM account | `ssh studentNN@52.147.206.234`, a VM for this project only (same username + password as Sessions 9-13). Your own rootless Docker. |
| One port | `81NN` (student01 = 8101 ... student15 = 8115). Also in `~/.lab.env` as `APP_PORT`. |
| A checker | `tally-check` on the VM: the same script the instructor grades with. It checks your running container and its data (scored), then pre-reviews your repo and pipeline (not scored). Also in your browser: **https://52.147.206.234:8099**, sign in with your VM username + password, with a **Check now** button. |

## What you build

The Session 9/10 pattern: **one container**, with nginx (the front door) and the API inside.

```
                  your port 81NN (TLS)       container "tally" (one image)
 browser  ─────────────────────────────►  nginx :8443 ── /api/ ──► API 127.0.0.1:8000 ──► /data/tally.db
                                           serves web/                                    (volume tally-data)
 git push ─► GitHub Actions: test · gitleaks · semgrep · trivy · build · scan ─► registry ─► ssh deploy ─► VM
```

You add these files and nothing else (no custom scripts; names are up to you unless marked **exact**):

```
Dockerfile                      the image: nginx + web/ + the API; its CMD starts them (no script file)
nginx/nginx.conf                the front door
.github/workflows/<name>.yml    the pipeline, including the deploy job (docker run --name tally, EXACT name)
docs/RUNBOOK.md                 how to run, deploy, roll back, rotate the token, back up, restore
SUBMISSION.md                   EXACT name: your hand-in (template at the bottom of this file)
```

## The checklist

`tally-check` IDs are in brackets: run it on the VM as often as you like. F/H/L/C/B/D are scored;
R/P are the pre-review (no points, it shows what the instructor's review will find).

**1. The image**
- [ ] one image: pinned base (no `latest`), nginx + `web/` + the API, a non-root `USER` [C4], HEALTHCHECK, `.dockerignore`, no pip/build tools in the final image [R1]
- [ ] no secret in the image: no `ENV`/`ARG`/`COPY` of tokens, passwords or keys; the TLS key is made at start-up by the `CMD` [C10] [R1]
- [ ] tagged with the commit SHA [C11], labelled `org.opencontainers.image.source` + `.revision` [D2], built with `GIT_SHA` [D1]

**2. The container (the `docker run` in your deploy job)**
- [ ] named `tally`, running [C1], healthy [C2]; the deploy job waits for healthy before its proof [R2]
- [ ] one door: only `-p 81NN:8443` [C3]; the API listens on 127.0.0.1 inside the container
- [ ] locked down: `--read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true` [C5]
- [ ] `--memory` (≤ 512 MB) + `--pids-limit` [C6], `--restart unless-stopped` [C7], `--log-opt max-size` [C9]
- [ ] the data on the **named** volume: `-v tally-data:/data` [C8]; the database file is healthy [B1]; polls survive a restart and a deploy [B3]
- [ ] `ADMIN_TOKEN` (24+ random characters) in `~/tally/.env` (`chmod 600`) [B2], passed with `--env-file`, never `-e` [R2]; never in git

**3. The front door (nginx, inside the image)**
- [ ] TLS on your port [F1], with a self-signed certificate made at start-up: the key is never in git or an image
- [ ] plain HTTP on your port is refused or redirected [F2]; `server_tokens off` [F3]
- [ ] serves `web/` [F4], `/p/<id>` → `poll.html` [F5], `/api/` → the API [F6]
- [ ] `/api/docs` and `/api/openapi.json` not reachable [F7]
- [ ] on **every** response (pages, `/api/`, static files): HSTS ≥ 1 year, nosniff, X-Frame-Options, Referrer-Policy, CSP without `unsafe-inline`, Permissions-Policy [H1-H6] [R3]
- [ ] 1 MB body refused with 413 [L1]; writes rate-limited with 429 [L3] without breaking a normal page load [L2]
- [ ] gzip for text [L4], cache headers on static files [L5]

**4. The pipeline (GitHub Actions)**
- [ ] every PR and push: `pytest`, gitleaks (full history), semgrep, Trivy fs, build the image, Trivy image scan (fixable HIGH/CRITICAL fail the build) [P1-P6]
- [ ] a failing gate stops the pipeline: no `|| true`, no `continue-on-error`, no `--exit-code 0` on a gate [P7]
- [ ] only pushes to `main` deploy, after every gate, and they deploy the **exact image that was scanned** (registry, never a rebuild on the VM) [P8]
- [ ] SSH with a **key** (not your password) and a **pinned host key** (no `StrictHostKeyChecking=no`, no `accept-new`, no `ssh-keyscan` in the job) [P9]
- [ ] after deploying, the job proves it: health 200 **and** live `/api/version` commit = the commit being deployed, or the job fails [P10]
- [ ] third-party actions pinned to a full commit SHA; `permissions:` least privilege; secrets only in GitHub Secrets [P11]
- [ ] what runs on the VM is the latest `main` [D3], and the last run on main is green [P12]

**5. Operations**
- [ ] `docs/RUNBOOK.md`: first-time VM setup, how a deploy works, roll back, rotate `ADMIN_TOKEN`, back up + restore [R4]
- [ ] a real dump in `~/backups` (folder `chmod 700`), under 7 days old, and one restore tried [B4]
- [ ] no secret anywhere in your git history [R5]; `SUBMISSION.md` filled in [R6]
- [ ] survives a VM reboot with no help from you (the instructor reboots on grading day)
- [ ] your deploy prunes old images: the disk is shared [D4]

## Cheat sheet: the container + its data

Copy-paste versions of the brief's sections 7 and 8. Plain `docker`, one container.

```bash
docker ps                                   # name, health, port
docker logs -f tally                        # nginx and the API, in one log
docker restart tally                        # the data stays in the volume tally-data
docker inspect -f '{{.State.Health.Status}}' tally      # healthy / starting / unhealthy
docker exec -it tally sh                    # a shell inside (read-only, as uid 10001)
# never: docker volume rm tally-data, docker system prune --volumes (that IS your database)

# back up (tally-check B4 looks in ~/backups)
mkdir -p ~/backups && chmod 700 ~/backups
docker exec tally python -m app.dbtool dump | gzip > ~/backups/tally-$(date +%F-%H%M).sql.gz

# restore one (replaces all polls and votes)
gunzip -c ~/backups/<file>.sql.gz | docker exec -i tally python -m app.dbtool restore

# tally-check (or Check now at https://52.147.206.234:8099, signed in as you: same script, same score)
echo https://github.com/<you>/tally > ~/.tally-repo   # once, Day 1: which repo is yours
tally-check                                           # everything
tally-check --review-only                             # only the repo + pipeline pre-review
tally-check --branch my-branch                        # pre-review a branch before you merge it
```

## Rules of the shared VM (short version)

1. **Your account, your port.** Publish nothing but `81NN`. Never touch another student's account, files, containers or app.
2. **Budget:** your container's memory limit is **512 MB at most**. Images under 3 GB.
3. **Build in CI, not on the VM.** It has 4 vCPUs for everyone. Deploys pull ready-made images.
4. **Secrets:** `.env` stays `chmod 600`. A secret that reaches git is burned: rotate it, then clean up.
5. **No scanning, flooding or load-testing** of anything but your own port (`tally-check` included).

## Hand-in: `SUBMISSION.md`

```markdown
# tally - <your name>
- VM user / port: studentNN / 81NN
- Live: https://52.147.206.234:81NN
- Last green pipeline run that deployed: <link>
- tally-check score: NN/36 (paste the full output below)

## Reflection (150 words max each)
1. Draw the path of one vote from a phone to the database file. Name every hop and port.
2. Why does only nginx face the outside, with the API on 127.0.0.1:8000 inside the container?
   What would an attacker gain if port 8000 was published?
3. What happens to the polls when your pipeline deploys a new version? Prove it (commands + output).
4. Look at your nginx access log after a day online. Which client IP do you see, and why?
   What does that mean for your rate limit?
5. Which gate failed during your week? What did it find, and how did you fix it (not bypass it)?
6. Rotate ADMIN_TOKEN with as little downtime as possible: list the exact steps.

## tally-check output
<paste>
```
