# PLAT-600 · Ship tally

> **Ticket PLAT-600.** The product team built **tally** (live polls) for next week's all-hands.
> It runs on their laptops. Take it to production on the shared VM: in containers, behind nginx
> with TLS, shipped **only** by a pipeline with security gates. **You have one week.**

The full brief (architecture, rules, timeline, grading, FAQ) is the **PDF from your instructor**.
This page is the short version you keep next to your code.

## What you get

| | |
|---|---|
| This repo | Click **Use this template** → create **your own public repo** called `tally`. |
| A VM account | `ssh studentNN@52.147.206.234`, a VM for this project only (same username + password as Sessions 9-13). Your own rootless Docker. |
| One port | `81NN` (student01 = 8101 ... student15 = 8115). Also in `~/.lab.env` as `APP_PORT`. |
| A checker | `tally-check` on the VM: the same script the instructor grades with. It checks your running stack and database (scored), then pre-reviews your repo and pipeline (not scored). |

## What you build

```
                 your port 81NN (TLS)                     network "front"            network "back" (internal)
 browser  ───────────────────────────►  web (nginx)  ──── /api/ ────►  api (uvicorn :8000)  ────►  db (postgres)
                                         serves web/                                                 named volume
 git push ─► GitHub Actions: test · gitleaks · semgrep · trivy · build · scan ─► registry ─► ssh deploy ─► VM
```

You add these files (names are up to you unless marked **exact**):

```
api/Dockerfile                  the api image
nginx/Dockerfile                the web image: nginx + web/ + your config
nginx/<your>.conf               the front door
deploy/deploy.sh                runs the containers, named EXACTLY db, api, web (plain docker run)
.github/workflows/<name>.yml    the pipeline
docs/RUNBOOK.md                 how to run, deploy, roll back, rotate secrets, back up
SUBMISSION.md                   EXACT name: your hand-in (template at the bottom of this file)
```

## The checklist

`tally-check` IDs are in brackets: run it on the VM as often as you like. F/H/L/C/B/D are scored;
R/P are the pre-review (no points, it shows what the instructor's review will find).

**1. Containers**
- [ ] api image: pinned base (no `latest`), non-root user [C4], HEALTHCHECK, `.dockerignore`, no pip/build tools in the final image [R1]
- [ ] web image: pinned nginx + the files in `web/` + your config
- [ ] no secret in any image: no `ENV`/`ARG`/`COPY` of tokens, passwords or keys [C11] [R1]
- [ ] images tagged with the commit SHA [C12], labelled `org.opencontainers.image.source` + `.revision` [D2], api built with `GIT_SHA` [D1]

**2. The stack (`deploy/deploy.sh`, plain `docker run`, no Compose)**
- [ ] containers `web`, `api`, `db` running [C1], all with healthchecks and healthy [C2]; the script waits for each to be healthy before starting the next [R2]
- [ ] only `web` publishes a port, and only yours: `-p 81NN:443` [C3]
- [ ] two networks: `tally-front` (web+api), `tally-back` (api+db, `--internal`). nginx cannot reach the database [C9], the database cannot reach out [B1]
- [ ] database on the **named** volume `tally-db-data`: polls survive a restart and a deploy [C8] [B3]
- [ ] every container: `--memory` + `--pids-limit`, 512 MB in total [C6], `--restart unless-stopped` [C7], `--log-opt max-size` [C10]
- [ ] api locked down: `--read-only`, `--cap-drop ALL`, `--security-opt no-new-privileges:true` [C5]
- [ ] secrets in `~/tally/.env` on the VM (`chmod 600`): a long random DB password [B2]; containers get them with `--env-file`, never `-e` [R2]; never in git

**3. The front door (nginx)**
- [ ] TLS on your port [F1]. Self-signed cert made on the VM: the key is never in git or an image
- [ ] plain HTTP on your port is refused or redirected [F2]; `server_tokens off` [F3]
- [ ] serves `web/` [F4], `/p/<id>` → `poll.html` [F5], `/api/` → the api [F6]
- [ ] `/api/docs` and `/api/openapi.json` not reachable [F7]
- [ ] on **every** response (pages, `/api/`, static files): HSTS ≥ 1 year, nosniff, X-Frame-Options, Referrer-Policy, CSP without `unsafe-inline`, Permissions-Policy [H1-H6]
- [ ] 1 MB body refused with 413 [L1]; writes rate-limited with 429 [L3] without breaking a normal page load [L2]
- [ ] gzip for text [L4], cache headers on static files [L5]

**4. The pipeline (GitHub Actions)**
- [ ] every PR and push: `pytest`, gitleaks (full history), semgrep, Trivy fs, build both images, Trivy image scan (fixable HIGH/CRITICAL fail the build) [P1-P6]
- [ ] a failing gate stops the pipeline: no `|| true`, no `continue-on-error`, no `--exit-code 0` on a gate [P7]
- [ ] only pushes to `main` deploy, after every gate, and they deploy the **exact images that were scanned** (registry or image tarball, never a rebuild on the VM) [P8]
- [ ] SSH with a **key** (not your password) and a **pinned host key** (no `StrictHostKeyChecking=no`, no `accept-new`, no `ssh-keyscan` in the job) [P9]
- [ ] after deploying, the job proves it: health 200 **and** live `/api/version` commit = the commit being deployed, or the job fails [P10]
- [ ] third-party actions pinned to a full commit SHA; `permissions:` least privilege; secrets only in GitHub Secrets [P11]
- [ ] what runs on the VM is the latest `main` [D3], and the last run on main is green [P12]

**5. Operations**
- [ ] `docs/RUNBOOK.md`: first-time VM setup, how a deploy works, roll back, rotate `ADMIN_TOKEN` and the DB password, back up + restore the database [R4]
- [ ] a real `pg_dump` in `~/backups` (folder `chmod 700`), under 7 days old, and one restore tried [B4]
- [ ] no secret anywhere in your git history [R5]; `SUBMISSION.md` filled in [R6]
- [ ] survives a VM reboot with no help from you (the instructor may reboot on grading day)
- [ ] your deploy prunes old images: the disk is shared [D4]

## Cheat sheet: containers + PostgreSQL

Copy-paste versions of the brief's sections 7 and 8. No Docker Compose: plain `docker`.

```bash
docker ps                               # names, health, ports
docker logs -f api                      # follow one container's log
docker restart db                       # restart one container (data stays in tally-db-data)
docker inspect -f '{{.State.Health.Status}}' api      # healthy / starting / unhealthy
docker network inspect tally-back       # who is on the internal network
# never: docker volume rm tally-db-data, docker system prune --volumes (that IS your database)

# look inside the database
docker exec -it db psql -U tally -d tally -c 'select id, question, created_at from polls'

# back up (tally-check B4 looks in ~/backups)
mkdir -p ~/backups && chmod 700 ~/backups
docker exec db pg_dump -U tally -d tally --clean --if-exists \
  | gzip > ~/backups/tally-$(date +%F-%H%M).sql.gz

# restore one (replaces the tables)
gunzip -c ~/backups/<file>.sql.gz \
  | docker exec -i db psql -U tally -d tally -v ON_ERROR_STOP=1 -q >/dev/null

# tally-check
tally-check --repo https://github.com/<you>/tally     # until your image carries its source label
tally-check --review-only --repo https://github.com/<you>/tally   # only the repo + pipeline pre-review
tally-check --branch my-branch                        # pre-review a branch before you merge it
```

The database password is read **once**, when the volume is empty. To change it: first inside the database
(`docker exec -it db psql -U tally -d tally`, then `\password tally`), then the same value in `.env`, then run
your deploy script again (it rewrites `api.env` and recreates the api).

## Rules of the shared VM (short version)

1. **Your account, your port.** Publish nothing but `81NN`. Never touch another student's account, files, containers or app.
2. **Budget:** memory limits of your three services add up to **512 MB at most**. Images under 3 GB.
3. **Build in CI, not on the VM.** It has 4 vCPUs for everyone. Deploys pull ready-made images.
4. **Secrets:** `.env` stays `chmod 600`. A secret that reaches git is burned: rotate it, then clean up.
5. **No scanning, flooding or load-testing** of anything but your own port (`tally-check` included).

## Hand-in: `SUBMISSION.md`

```markdown
# tally - <your name>
- VM user / port: studentNN / 81NN
- Live: https://52.147.206.234:81NN
- Last green pipeline run that deployed: <link>
- tally-check score: NN/37 (paste the full output below)

## Reflection (150 words max each)
1. Draw the path of one vote from a phone to the database. Name every hop and port.
2. Why does only the web container publish a port? What would an attacker gain if db published 5432?
3. What happens to the polls when your pipeline deploys a new version? Prove it (commands + output).
4. Look at your nginx access log after a day online. Which client IP do you see, and why?
   What does that mean for your rate limit?
5. Which gate failed during your week? What did it find, and how did you fix it (not bypass it)?
6. Rotate ADMIN_TOKEN with as little downtime as possible: list the exact steps.

## tally-check output
<paste>
```
