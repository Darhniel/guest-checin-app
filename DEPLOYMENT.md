# CI/CD — backend

`.github/workflows/deploy.yml` runs the Django checks and tests on every pull
request and deploys to the VPS when `main` receives a push (or when the workflow
is run manually from the Actions tab).

The dashboard has its own workflow in the `guest-check-in-dashboard`
repository. Because the two projects are separate GitHub repositories, GitHub
Actions needs one workflow in each.

## What the workflow does

1. Checks out the repository on an Ubuntu runner.
2. Installs `requirements.txt` with the configured Python version.
3. Runs `python manage.py check`, `makemigrations --check --dry-run`, and the
   test suite against SQLite.
4. On `main` only: uploads the source with `rsync` to `BACKEND_DEPLOY_PATH`.
5. On the VPS: installs requirements into the existing `venv`, runs
   `migrate --noinput`, runs `collectstatic --noinput`, restarts
   `BACKEND_SYSTEMD_SERVICE`, and verifies it is active.
6. Optionally calls `BACKEND_HEALTHCHECK_URL`.

The server's `.env`, `venv/`, `media/`, `staticfiles/`, `logs/`, and database
file are excluded from both upload and delete.

## Required repository configuration

Add these under **Settings → Secrets and variables → Actions**.

### Variables

| Name | Required | Example | Notes |
| --- | --- | --- | --- |
| `VPS_HOST` | yes | `203.0.113.10` | VPS address |
| `VPS_USER` | no | `deploy_gc` | Defaults to `deploy_gc` |
| `VPS_PORT` | no | `22` | Defaults to `22` |
| `BACKEND_DEPLOY_PATH` | no | `/home/deploy_gc/guest-checin-app` | Defaults to this path |
| `BACKEND_SYSTEMD_SERVICE` | no | `gunicorn-gc` | Defaults to `gunicorn-gc` |
| `PYTHON_VERSION` | no | `3.13` | Must match the VPS venv; defaults to `3.13` |
| `BACKEND_HEALTHCHECK_URL` | no | `https://api.accredit.vip/admin/` | Enables the final curl |

The workflow's defaults match the paths and service name recorded in
`runtime.txt` (`deploy_gc`, `~/guest-checin-app`, `gunicorn-gc`). Override them
if the VPS differs.

### Secrets

| Name | Required | Notes |
| --- | --- | --- |
| `VPS_SSH_KEY` | yes | Private key whose public half is in `~/.ssh/authorized_keys` for `VPS_USER` |
| `VPS_KNOWN_HOSTS` | recommended | Output of `ssh-keyscan -p 22 <host>`; prevents host-key prompts |

Generate a dedicated key locally:

```bash
ssh-keygen -t ed25519 -C "github-actions-backend" -f gh-backend-deploy
# Copy gh-backend-deploy.pub into the VPS user's ~/.ssh/authorized_keys
# Paste the contents of gh-backend-deploy into the VPS_SSH_KEY secret
```

## One-time VPS setup

The workflow assumes the app already runs from `BACKEND_DEPLOY_PATH` with a
virtualenv at `BACKEND_DEPLOY_PATH/venv` and a systemd service named
`BACKEND_SYSTEMD_SERVICE`.

```bash
# as deploy_gc
cd ~/guest-checin-app
venv/bin/python --version      # set PYTHON_VERSION to this major.minor
systemctl status gunicorn-gc   # must already exist
```

Requirements:

- `rsync` installed: `sudo apt-get install -y rsync`
- The deploy user owns `BACKEND_DEPLOY_PATH`
- The server `.env` already contains the production values (it is never uploaded)
- Passwordless sudo for the restart and status commands

### Passwordless sudo

`sudo -n` is used so a missing sudo rule fails immediately instead of hanging on
a password prompt. Add a dedicated rule:

```bash
# find the systemctl path first
command -v systemctl          # usually /bin/systemctl or /usr/bin/systemctl

sudo visudo -f /etc/sudoers.d/deploy_gc
```

```sudoers
deploy_gc ALL=(ALL) NOPASSWD: /bin/systemctl restart gunicorn-gc, /bin/systemctl is-active gunicorn-gc, /bin/systemctl status gunicorn-gc
```

Adjust the path and service name to match the VPS. Restrict the rule to the
exact commands; do not grant blanket `NOPASSWD: ALL`.

## First deploy

1. Add the variables and secrets above.
2. Push the workflow and the backend changes to `main`.
3. Watch the **Actions** tab. The deploy step only runs after checks, migrations
   check, and tests pass.
4. Or run **Deploy backend → Run workflow** manually.

## Migrations and rollback

The workflow runs `migrate --noinput` before restarting Gunicorn. Django
migrations are forward-only by default, so a code rollback does not undo a
schema change.

- Take a database backup before deploying a release with destructive
  migrations.
- To roll back code, revert the commit on `main` and push:

```bash
git revert <commit>
git push origin main
```

- If a migration must be reversed, do it deliberately on the server with
  `venv/bin/python manage.py migrate <app> <previous-migration>` after restoring
  the matching code.

## Deploy behavior and downtime

The upload replaces files in the existing project directory. Gunicorn workers
keep serving the previously loaded code until the restart, so the visible
downtime is the restart itself. If you later need zero-downtime or one-command
rollbacks, the next step is release directories plus a `current` symlink in the
systemd unit; that is a separate server change.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `Permission denied (publickey)` | The public key is not in the deploy user's `authorized_keys`, or the secret contains extra whitespace |
| `Host key verification failed` | Set `VPS_KNOWN_HOSTS` or verify the host is reachable |
| `sudo: a password is required` | Add the exact systemctl commands to the sudoers rule above |
| `Missing virtualenv` | Create it once: `python -m venv venv && venv/bin/pip install -r requirements.txt` |
| `manage.py check` fails in CI | Run it locally with the same `DJANGO_SECRET_KEY`/`DEBUG` values |
| Missing migrations check fails | Run `python manage.py makemigrations` locally and commit the migration |
| Static files 404 after deploy | Check `collectstatic` output and the Nginx/WhiteNoise configuration |
