#!/bin/sh
# Set the website's admin password (W11, 2026-11-20: it had fallen back to "changeme"). Run by Rob on the server:
#     sh /root/set_admin_password.sh
# Typed twice into a hidden prompt; kept only in /etc/groundwork/admin.env (root-only), given to the website through a
# systemd drop-in read after the unit's own settings (so it replaces any older value), then the website restarts.
# Never shown or logged. Until it is set, /admin stays locked.
set -e
printf 'New admin password (12 characters or more; nothing will show): '
stty -echo; read -r P1; stty echo; echo
printf 'Type it again: '
stty -echo; read -r P2; stty echo; echo
if [ "$P1" != "$P2" ]; then echo "They don't match. Nothing changed."; exit 1; fi
if [ ${#P1} -lt 12 ]; then echo "Use 12 characters or more. Nothing changed."; exit 1; fi
case "$P1" in changeme|password*|admin*) echo "That one is too easy to guess. Nothing changed."; exit 1 ;; esac
install -d -m 700 /etc/groundwork
umask 077
printf 'ADMIN_PASSWORD=%s\n' "$P1" > /etc/groundwork/admin.env
P1=''; P2=''
mkdir -p /etc/systemd/system/groundwork-web.service.d
printf '[Service]\nEnvironmentFile=/etc/groundwork/admin.env\n' > /etc/systemd/system/groundwork-web.service.d/admin.conf
systemctl daemon-reload
systemctl restart groundwork-web
sleep 3
echo "website: $(systemctl is-active groundwork-web). Sign in at https://groundworkfinance.app/admin with the new password."
