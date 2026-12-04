#!/bin/sh
# Set the website's Brevo key (2026-11-20: SendGrid's free trial ended, so mail moved to Brevo's free tier). Run by Rob on the server:
#     sh /root/set_brevo_key.sh
# The key is typed into a hidden prompt, kept only in /etc/groundwork/brevo.env (root-only), and given to the
# website through a systemd drop-in (read after the unit's own settings, so it wins). Then the website restarts and a
# test email goes to rob@groundworkfinance.app through the watcher's mail script. The key is never shown or logged.
set -e
printf 'Paste the Brevo API key (nothing will show), then press Return: '
stty -echo; read -r KEY; stty echo; echo
case "$KEY" in
  xkeysib-*) ;;
  *) echo "That doesn't look like a Brevo API key (they start with xkeysib-). Nothing changed."; exit 1 ;;
esac
install -d -m 700 /etc/groundwork
umask 077
printf 'BREVO_API_KEY=%s\n' "$KEY" > /etc/groundwork/brevo.env
KEY=''
mkdir -p /etc/systemd/system/groundwork-web.service.d
printf '[Service]\nEnvironmentFile=/etc/groundwork/brevo.env\n' > /etc/systemd/system/groundwork-web.service.d/brevo.conf
systemctl daemon-reload
systemctl restart groundwork-web
sleep 3
echo "website: $(systemctl is-active groundwork-web)"
printf '%s' '{"subject":"Groundwork watcher: the daily email works","text":"This is a test from the server. The watcher'"'"'s daily email, and the website'"'"'s own emails, can send again."}' \
  | python3 /var/www/groundwork/watch_mail.py
