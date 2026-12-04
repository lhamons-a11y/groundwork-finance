"""The two keys that seal problem reports (gw 2.0/REPORT_A_PROBLEM.md A2, B4 (a) ruled 2026-11-20).

    python scripts/report_keys.py keygen
        Once, on Rob's Mac. Makes two X25519 key pairs and keeps each private half in this Mac's keychain:
          "Groundwork report evidence key" - opens the code-built evidence; the watcher (the agent) may use it
          "Groundwork report notes key"    - opens the person's own words; only Rob's report page uses it, never the agent
        Prints ONLY the public halves (they go in core/report_seal.py) and the key version. The private halves are never
        printed here: the offline copy (B4) is made by Rob at the Mac with `backup`.

    python scripts/report_keys.py public
        Prints the public halves again, from the keychain.

    python scripts/report_keys.py backup <evidence|notes>
        At the Mac, by Rob only: prints that private half once, to write down or put on the USB stick with the release
        key's copy. Never run by an agent or into a conversation.
"""
import subprocess
import sys

SERVICES = {'evidence': 'Groundwork report evidence key', 'notes': 'Groundwork report notes key'}
VERSION = 1


def _get(kind):
    r = subprocess.run(['security', 'find-generic-password', '-s', SERVICES[kind], '-w'], capture_output=True, text=True)
    return bytes.fromhex(r.stdout.strip()) if r.returncode == 0 else None


def _public(raw):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    return X25519PrivateKey.from_private_bytes(raw).public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def keygen():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    for kind, service in SERVICES.items():
        if subprocess.run(['security', 'find-generic-password', '-s', service], capture_output=True).returncode == 0:
            sys.exit(f'A {kind} key already exists in this keychain - not replaced.')
    for kind, service in SERVICES.items():
        raw = X25519PrivateKey.generate().private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                                         serialization.NoEncryption())
        subprocess.run(['security', 'add-generic-password', '-s', service, '-a', f'groundwork-v{VERSION}', '-w', raw.hex()],
                       check=True, capture_output=True)
    public()


def public():
    for kind in SERVICES:
        raw = _get(kind)
        if raw is None:
            sys.exit(f'No {kind} key in this keychain. Run: python scripts/report_keys.py keygen')
        print(f'{kind:9s} public key (version {VERSION}): {_public(raw)}')


def backup(kind):
    raw = _get(kind)
    if raw is None:
        sys.exit(f'No {kind} key in this keychain.')
    print(f'{SERVICES[kind]} (version {VERSION}) - write this down or copy it to the USB stick, then keep it safe:')
    print('   ', raw.hex())


if __name__ == '__main__':
    a = sys.argv[1:]
    if a == ['keygen']:
        keygen()
    elif a == ['public']:
        public()
    elif len(a) == 2 and a[0] == 'backup' and a[1] in SERVICES:
        backup(a[1])
    else:
        sys.exit(__doc__)
