#!/bin/sh
# Set the website's SendGrid key (2026-11-20: SendGrid answered 401 to the old one). Run by Rob on the server:
#     sh /root/set_sendgrid_key.sh
# The key is typed into a hidden prompt, kept only in /etc/groundwork/sendgrid.env (root-only), and given to the
# website through a systemd drop-in (read after the unit's own settings, so it wins). Then the website restarts and a
# test email goes to rob@groundworkfinance.app through the watcher's mail script. The key is never shown or logged.
set -e
printf 'Paste the new SendGrid key (nothing will show), then press Return: '
stty -echo; read -r KEY; stty echo; echo
case "$KEY" in
  SG.*) ;;
  *) echo "That doesn't look like a SendGrid key (they start with SG.). Nothing changed."; exit 1 ;;
esac
install -d -m 700 /etc/groundwork
umask 077
printf 'SENDGRID_API_KEY=%s\n' "$KEY" > /etc/groundwork/sendgrid.env
KEY=''
mkdir -p /etc/systemd/system/groundwork-web.service.d
printf '[Service]\nEnvironmentFile=/etc/groundwork/sendgrid.env\n' > /etc/systemd/system/groundwork-web.service.d/sendgrid.conf
systemctl daemon-reload
systemctl restart groundwork-web
sleep 3
echo "website: $(systemctl is-active groundwork-web)"
printf '%s' '{"subject":"Groundwork watcher: the daily email works","text":"This is a test from the server. The watcher'"'"'s daily email, and the website'"'"'s own emails, can send again."}' \
  | python3 /var/www/groundwork/watch_mail.py
