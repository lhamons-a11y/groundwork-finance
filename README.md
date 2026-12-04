# Groundwork

A free personal finance app for Windows, macOS, and Linux.
Built for people who want to get out of debt and start building wealth.

**2.0** adds an assistant that answers questions about your money from your own
records (typed or spoken, run entirely on your computer), a Health page for
medical bills, insurance and your plan year, reports you can ask for in your own
words, savings goals inside the accounts you already have, and protected
backups. It builds on 1.0's debt reconciliation and adaptive learning — see
`Website/changelog.json` (the single source the site's changelog page publishes
from) for the full list.

## Quick Start

**1. Install dependencies**
```
pip install -r requirements.txt
```
Linux users — read INSTALL.md first for system packages.

**2. Run**
```
python launch.py
```

That's it. Your data is stored locally on your machine — nothing goes to the cloud.

## Where your data lives

| Platform | Location |
|----------|----------|
| Windows  | `%LOCALAPPDATA%\Groundwork\groundwork.db` |
| macOS    | `~/Library/Application Support/Groundwork/groundwork.db` |
| Linux    | `~/.local/share/Groundwork/groundwork.db` |

## Project structure

```
Groundwork/
├── launch.py           ← Run this to start the app
├── server.py           ← Flask REST API (runs on localhost:8765)
├── requirements.txt    ← Python dependencies
├── INSTALL.md          ← Platform-specific setup guide
├── core/
│   ├── database.py     ← SQLAlchemy models + data directory
│   ├── migrate.py      ← Safe schema migrations (run on every boot)
│   └── bank_importer.py ← CSV/OFX/QIF parser
└── static/
    ├── index.html      ← App UI
    └── js/
        └── app.js      ← All frontend logic
```

## Reporting a problem

Open Groundwork, click **⚑ Report** in the top bar, describe what happened,
and tap **Open in mail app**. The report goes to support@groundworkfinance.app
with your error log and system info pre-filled.

## Notes

- The app runs entirely on your machine. No account needed, no subscription.
- AI reports run only on your own computer, on the engine built into the app. There is no cloud AI and no API key.
- Backups: Settings → Data & Backup → Back up now.
- The server runs on port 8765 and only accepts connections from this machine.

## How Groundwork is made

Groundwork is built by one person at home, for their own household, working with an AI coding assistant
(Claude Code), which co-wrote most of the code. The person decides what Groundwork should do, and every change
is tested against real household finances before it ships. We think this matters beyond this one app:
ordinary people can now build the software their families and communities need, filling the gaps large
software vendors won't cover, and give it away.

This is separate from the AI inside the app, which runs only on your own computer (see Notes above).

## Contributing and security

See `CONTRIBUTING.md` for bugs, ideas and pull requests, and `SECURITY.md` to report a security problem privately.

## License

Groundwork is free software under the GNU General Public License, version 3 (`LICENSE`). The name "Groundwork" and
its logo are not covered by the license. It is built on the open-source software listed in `THIRD_PARTY_NOTICES.md`.
