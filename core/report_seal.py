"""Sealing a problem report on the person's computer (gw 2.0/REPORT_A_PROBLEM.md A2, B4 (a) ruled 2026-11-20).

A report is two sealed parts, each to its own key:
  - the evidence, built only by code (numbers, dates, fixed codes, placeholders), to EVIDENCE_PUBLIC_KEY - the Mac's
    watcher may open it;
  - the person's note, their own words, to NOTES_PUBLIC_KEY - only Rob's report page opens it, never the agent.
The private halves are in Rob's Mac keychain only ("Groundwork report evidence key", "Groundwork report notes key"),
made 2026-11-20 by scripts/report_keys.py; never on the server, never in this repository.
"""
KEY_VERSION = 1
EVIDENCE_PUBLIC_KEY = '7d7bf7c4e3b613d447a7161d07062b6ab03b7ab837fae50d23d094c70ca11935'
NOTES_PUBLIC_KEY = '69064520734499a9152824af2deebb1e440b0a5234388da72e566c76a33daf00'
