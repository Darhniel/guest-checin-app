#!/bin/bash
#
# Manual fallback only. GitHub Actions deploys on every push to main; see
# DEPLOYMENT.md and .github/workflows/deploy.yml.
#
# Do not run this on the server while a workflow deploy is in progress.
# It deploys the checkout it is run from; it does not pull from GitHub.

set -euo pipefail

echo "Installing dependencies..."
venv/bin/python -m pip install -r requirements.txt

echo "Running migrations..."
venv/bin/python manage.py migrate --noinput

echo "Collecting static files..."
venv/bin/python manage.py collectstatic --noinput

echo "Restarting Gunicorn..."
sudo -n systemctl restart "${SYSTEMD_SERVICE:-gunicorn-gc}"
sudo -n systemctl is-active --quiet "${SYSTEMD_SERVICE:-gunicorn-gc}"

echo "Deployment complete."
