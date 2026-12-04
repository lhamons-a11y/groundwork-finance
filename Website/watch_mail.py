"""The watcher's daily email, sent by the website's server (gw 2.0/UPDATES_AND_WATCH.md W10, Rob 2026-11-20:
"watcher can only send emails to rob@groundworkfinance.app from hello@groundworkfinance.app").

    ssh root@<server> 'python3 /var/www/groundwork/watch_mail.py' < digest.json

The Mac sends {"subject": ..., "text": ...} on stdin over its one daily SSH connection. This script - and only this
script - sends it, from hello@ to rob@: both are fixed here and nothing in the input can change them. The mail key (Brevo's,
else SendGrid's) is read from the running website's own environment (the groundwork-web service) and never leaves this server, never
printed. Plain text only (shown escaped); 200 KB at most; one email per run.
"""
import html
import json
import subprocess
import sys
import urllib.error
import urllib.request

FROM = ('hello@groundworkfinance.app', 'Groundwork watcher')
TO = ('rob@groundworkfinance.app', 'Rob')
MAX = 200_000


def _key():
    """The website's mail key from its running process's environment (root reads /proc/<pid>/environ): Brevo's when
    set (2026-11-20: SendGrid's trial ended), else SendGrid's. Returns (provider, key). Never printed."""
    pid = subprocess.run(['systemctl', 'show', '-p', 'MainPID', '--value', 'groundwork-web'],
                         capture_output=True, text=True).stdout.strip()
    if not pid or pid == '0':
        sys.exit('the website is not running - nothing sent')
    env = {}
    with open(f'/proc/{pid}/environ', 'rb') as f:
        for kv in f.read().split(b'\0'):
            if b'=' in kv:
                k, v = kv.split(b'=', 1)
                env[k.decode(errors='replace')] = v.decode(errors='replace')
    if env.get('BREVO_API_KEY'):
        return 'brevo', env['BREVO_API_KEY']
    if env.get('SENDGRID_API_KEY'):
        return 'sendgrid', env['SENDGRID_API_KEY']
    sys.exit('no mail key in the website\'s environment - nothing sent')


def main():
    raw = sys.stdin.buffer.read(MAX + 1)
    if len(raw) > MAX:
        sys.exit('too large - nothing sent')
    msg = json.loads(raw.decode('utf-8'))
    subject = ' '.join(str(msg.get('subject') or 'Groundwork watcher').split())[:150]
    text = str(msg.get('text') or '')
    body = ('<pre style="font:13px/1.5 ui-monospace,Menlo,monospace;white-space:pre-wrap">' + html.escape(text) + '</pre>')
    provider, key = _key()
    if provider == 'brevo':
        url, auth = 'https://api.brevo.com/v3/smtp/email', {'api-key': key}
        payload = {'sender': {'email': FROM[0], 'name': FROM[1]}, 'to': [{'email': TO[0], 'name': TO[1]}],
                   'subject': subject, 'textContent': text, 'htmlContent': body}
    else:
        url, auth = 'https://api.sendgrid.com/v3/mail/send', {'Authorization': f'Bearer {key}'}
        payload = {'personalizations': [{'to': [{'email': TO[0], 'name': TO[1]}]}],
                   'from': {'email': FROM[0], 'name': FROM[1]}, 'subject': subject,
                   'content': [{'type': 'text/plain', 'value': text}, {'type': 'text/html', 'value': body}]}
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method='POST',
                                 headers={**auth, 'Content-Type': 'application/json', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print('sent' if r.status in (200, 201, 202) else f'{provider} answered {r.status}')
    except urllib.error.HTTPError as e:            # SendGrid's own reason (never the key) - 2026-11-20 a 401 needed it
        sys.exit(f'not sent: {provider} answered {e.code}: {e.read().decode("utf-8", "replace")[:400]}')


if __name__ == '__main__':
    main()
