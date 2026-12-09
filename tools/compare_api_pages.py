#!/usr/bin/env python3
"""Compare Neon API values with the event-page values in the cache, for every legacy event.

Usage: python3 -I tools/compare_api_pages.py PAGE_CACHE.json API_CACHE.json NEON-MONTH.json [...] > report.txt
PAGE_CACHE is the cache before this run (read from public event pages). API_CACHE is after the API read.
"""
import json, re, sys

page, api = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
labels = {}
for f in sys.argv[3:]:
    d = json.load(open(f))
    for tok in d['sessions'].split():
        day, ti, eid = tok.split(':')
        labels.setdefault(eid, '%04d-%02d-%02d %s' % (d['year'], d['month'], int(day), d['titles'][int(ti)]))

house = lambda s: (re.match(r'\s*(\d+)', s or '') or [None, None])[1]
norm = lambda s: re.sub(r'[^a-z0-9]', '', (s or '').lower())
real, wording, names, notapi, notpage, unpub = [], [], [], [], [], []
legacy = 0
for eid in sorted(labels, key=lambda e: labels[e]):
    a, p = api.get(eid, {}), page.get(eid, {})
    if a.get('style') != 'api':
        notapi.append('%s (ID %s): %s' % (labels[eid], eid, 'next-gen page' if p.get('style') == 'new' else 'not in the API search'))
        continue
    legacy += 1
    if p.get('style') != 'old' or not p.get('ok'):
        notpage.append('%s (ID %s): no earlier page read to compare' % (labels[eid], eid)); continue
    d = []
    for k, name in (('date', 'date'), ('start', 'start'), ('end', 'end'), ('category', 'category'), ('city', 'city'), ('zip', 'ZIP')):
        if (p.get(k) or '') != (a.get(k) or ''):
            (d if k != 'city' or norm(p.get(k)) != norm(a.get(k)) else wording).append('%s page "%s", API "%s"' % (name, p.get(k) or '', a.get(k) or ''))
    if house(p.get('street')) != house(a.get('street')):
        d.append('street page "%s", API "%s"' % (p.get('street') or '', a.get('street') or ''))
    elif (p.get('street') or '') != (a.get('street') or ''):
        wording.append('%s (ID %s): street page "%s", API "%s"' % (labels[eid], eid, p.get('street'), a.get('street')))
    if a.get('venue') and a.get('venue') != p.get('venue'):
        names.append('%s (ID %s): "%s"' % (labels[eid], eid, a['venue']))
    if a.get('publish') is False or a.get('archived') is True:
        unpub.append('%s (ID %s): publishEvent=%s, archived=%s' % (labels[eid], eid, a.get('publish'), a.get('archived')))
    if d:
        real.append('%s (ID %s): %s' % (labels[eid], eid, '; '.join(d)))

def section(title, rows):
    print(title + ' (%d)' % len(rows))
    for r in rows: print('  ' + r)
    if not rows: print('  none')
    print()

print('Neon API vs event pages: %d legacy events compared\n' % legacy)
section('DIFFERENCES (date, time, category, city, ZIP, or street number)', real)
section('SAME PLACE, DIFFERENT WORDING (no change on the site: the sheet wording is kept when the street number matches)', wording)
section('PLACE NAMES THE API HAS (event pages hide them)', names)
section('API SAYS NOT PUBLISHED OR ARCHIVED (but on the public calendar)', unpub)
section('NOT FROM THE API (still read from the event page)', notapi)
section('NO EARLIER PAGE VALUE', notpage)
