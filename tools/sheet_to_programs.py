#!/usr/bin/env python3
"""Turn the Events tab of the event sheet (CSV) into the builder's programs.json.

Usage: python3 -I tools/sheet_to_programs.py events.csv programs.json
Prints the "Last checked" line so the run can warn when it is more than a month old.
Reads only these columns: Event, Start, End, Location name, Street address, City,
In person or online, Sport / category, Who can come, Show on public calendar?, Fixes or notes.
"""
import csv, json, re, sys, datetime

src, dst = sys.argv[1], sys.argv[2]
rows = list(csv.reader(open(src, encoding='utf-8')))
hi = next((i for i, r in enumerate(rows) if r and r[0].strip() == 'Event'), None)
if hi is None: raise SystemExit('SHEET: no header row starting with "Event"')
h = [c.strip() for c in rows[hi]]
want = ['Event', 'Start', 'End', 'Location name', 'Street address', 'City', 'In person or online',
        'Sport / category', 'Who can come', 'Show on public calendar?', 'Fixes or notes']
missing = [w for w in want if w not in h]
if missing: raise SystemExit('SHEET: columns missing or renamed: %s' % ', '.join(missing))
ix = [h.index(w) for w in want]
out, last = [], ''
for r in rows[hi + 1:]:
    if not r or not r[0].strip(): continue
    if r[0].strip().lower().startswith('last checked'):
        last = r[0].strip(); continue
    r = r + [''] * (len(h) - len(r))
    out.append([r[i].strip() for i in ix])
names = [x[0] for x in out]
dups = sorted(set(n for n in names if names.count(n) > 1))
if dups: raise SystemExit('SHEET: the same event name twice: %s' % '; '.join(dups))
json.dump(out, open(dst, 'w', encoding='utf-8'), indent=0, ensure_ascii=False)
age = ''
m = re.search(r'Last checked:\s*([A-Z][a-z]{2})[a-z]*\.?\s+(\d{1,2}),\s*(\d{4})', last)
if m:
    d = datetime.datetime.strptime('%s %s %s' % m.groups(), '%b %d %Y').date()
    age = (datetime.date.today() - d).days
print(json.dumps({'programs': len(out), 'last_checked': last, 'last_checked_days': age}))
