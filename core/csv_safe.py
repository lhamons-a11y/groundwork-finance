"""CSV a spreadsheet can't run (the watcher's security run W11 S3, found 2026-11-20).

A bank file's merchant name, or anything a person typed, can start with = + - @ or a tab - and Excel, Numbers and
Google Sheets run such a cell as a formula when the export is opened ("CSV injection": =HYPERLINK(...) sending a
click elsewhere, +cmd|... asking to run a program). Every CSV Groundwork writes goes through `writer()`: a text cell
that starts with one of those characters gets a leading apostrophe, which a spreadsheet shows as text and never runs.
A number stays a number: -12.34 and +5 are left exactly as they are.
"""
import csv

_TRIGGERS = ('=', '+', '-', '@', '\t', '\r')


def cell(v):
    if isinstance(v, str) and v[:1] in _TRIGGERS:
        try:
            float(v.replace(',', '').strip())
            return v                        # a number, written with its sign
        except ValueError:
            return "'" + v
    return v


class _Writer:
    def __init__(self, f, **kw):
        self._w = csv.writer(f, **kw)

    def writerow(self, row):
        return self._w.writerow([cell(c) for c in row])

    def writerows(self, rows):
        for r in rows:
            self.writerow(r)


def writer(f, **kw):
    return _Writer(f, **kw)
