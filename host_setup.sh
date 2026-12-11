#!/bin/bash
set -eu
cd "$HOME/niravexel"
umask 077
python3.12 -m venv .venv
.venv/bin/python -m pip install --no-cache-dir -r requirements.txt
python3.12 -m pip install --user --upgrade --no-cache-dir pythonanywhere
if [ ! -f .admin-auth.json ]; then
  .venv/bin/python admin_setup.py
fi
domain="$USER.pythonanywhere.com"
export NIRAVEXEL_PUBLIC_URL="https://$domain"
.venv/bin/python -c 'import deploy_app'
"$HOME/.local/bin/pa" website create --domain "$domain" --command "$PWD/.venv/bin/uvicorn --app-dir $PWD --uds \${DOMAIN_SOCKET} hosted:app"
