#!/usr/bin/env python3
"""Read each session's details from its public Neon event page (no login) and keep them in a cache.

Usage: python3 -I tools/neon_details.py CACHE.json NEON-MONTH.json [NEON-MONTH.json ...]
       [--pause SECONDS] [--max-new N] [--no-browser]

Fetches only event IDs that are not in the cache yet, or whose title changed. Pauses between fetches.
Prints one JSON line: {"fetched": n, "unreadable": [...], "cached": n}

What it keeps per event ID (public information only):
  title, date, start, end, category, street, city, zip, online, style, ok, why
What it NEVER keeps: the summary, the description, the Virtual Meeting URL, or any link.
  (Neon's .ics download puts the Zoom link in its URL field, so this reader does not use the .ics.)

Two page styles:
  old  borp.app.neoncrm.com/nx/portal/event-detail?event=ID holds the data in the page (detailVO).
  new  the same address redirects to the Neon Events app (app.neononeevents.com). That page is drawn
       by JavaScript, so it is opened in Chrome (Playwright) and read from the rendered page.
"""
import datetime, json, os, re, sys, time, urllib.parse, urllib.request

BASE = 'https://borp.app.neoncrm.com/nx/portal/event-detail?event='
UA = {'User-Agent': 'borp-calendar-builder (public event calendar rebuild)'}
LINK = re.compile(r'https?://|www\.|zoom\.us', re.I)

def clean_time(h, m, ap):
    return '%d:%s %s' % (int(h), m, ap.upper())

def end_date(s):
    """The end date of an event that spans days: 'Dec 5, 2026 10:00 AM - Dec 6, 2026 05:00 PM PT' -> '2026-12-06'."""
    m = re.search(r'-\s*([A-Z][a-z]{2})[a-z]*\.? (\d{1,2}), (\d{4})', s or '')
    return datetime.datetime.strptime(' '.join(m.groups()), '%b %d %Y').date().isoformat() if m else ''

def parse_when(s):
    """'Dec 19, 2026 09:30 AM - 04:00 PM PT' -> ('2026-12-19', '9:30 AM', '4:00 PM')."""
    s = (s or '').strip()
    m = re.match(r'([A-Z][a-z]{2})[a-z]*\.? (\d{1,2}), (\d{4})\s+(\d{1,2}):(\d{2})\s*([AP]M)'
                 r'\s*-\s*(?:[A-Z][a-z]{2}[a-z]*\.? \d{1,2}, \d{4}\s+)?(\d{1,2}):(\d{2})\s*([AP]M)', s)
    if not m:
        m2 = re.match(r'([A-Z][a-z]{2})[a-z]*\.? (\d{1,2}), (\d{4})', s)
        if m2:
            d = datetime.datetime.strptime(' '.join(m2.groups()), '%b %d %Y').date()
            return d.isoformat(), '', ''
        return '', '', ''
    d = datetime.datetime.strptime('%s %s %s' % m.group(1, 2, 3), '%b %d %Y').date()
    return d.isoformat(), clean_time(*m.group(4, 5, 6)), clean_time(*m.group(7, 8, 9))

def parse_location(loc):
    """Neon's location text, read from the right:
    '[room],[building],77 Harriet St,San Francisco,CA,United States of America 94103'
    -> ('77 Harriet St', 'San Francisco', '94103', place name or '').
    A part made only of numbers (a room or suite number) is not used as a place name."""
    loc = (loc or '').strip()
    if not loc or LINK.search(loc):
        return '', '', '', ''
    parts = [p.strip() for p in loc.split(',')]
    parts = [p.replace('United States of America', '').strip() for p in parts]
    parts = [p for p in parts if p]
    zip_ = ''
    if parts and re.fullmatch(r'(CA\s*)?\d{5}(-\d{4})?', parts[-1]):
        zip_ = re.search(r'\d{5}', parts[-1]).group(0); parts = parts[:-1]
    if not parts or parts[-1] not in ('CA', 'California'):
        # no state: not a full address (for example just "Osher Room")
        name = ', '.join(p for p in parts if not re.fullmatch(r'[#\d\s-]+', p))
        return '', '', zip_, name
    parts = parts[:-1]
    city = parts.pop() if parts else ''
    street = parts.pop() if parts else ''
    name = ', '.join(p for p in parts if not re.fullmatch(r'[#\d\s-]+', p))
    if street and not re.match(r'\d', street):
        name, street = ', '.join(x for x in [name, street] if x), ''
    return street, city, zip_, name

def from_detail_vo(html):
    line = next((l for l in html.split('\n') if 'const detailVO = ' in l), None)
    if not line:
        return None
    d = json.loads(line.split('const detailVO = ', 1)[1].strip().rstrip(';'))
    date, start, end = parse_when(d.get('dateTimeDisplay'))
    q = urllib.parse.parse_qs(urllib.parse.urlparse(d.get('googleCalendarUrl') or '').query)
    raw_loc = (q.get('location') or [''])[0]
    street, city, zip_, loc_name = parse_location(raw_loc)
    # Neon's own address fields, if staff turn on "display address" (never the meeting link)
    if not street and d.get('addressLines'):
        lines = [x for x in d['addressLines'] if x and not LINK.search(x)]
        if lines: street = lines[0]
    return {'title': d.get('name') or '', 'date': date, 'end_date': end_date(d.get('dateTimeDisplay')), 'start': start, 'end': end,
            'category': d.get('categoryName') or '', 'street': street, 'city': city, 'zip': zip_,
            'venue': loc_name or ('' if LINK.search(d.get('locationName') or '') else (d.get('locationName') or '')),
            'virtual': bool(d.get('virtualMeetingUrlHref') or d.get('virtualMeetingUrlText')),
            'location_raw': '' if LINK.search(raw_loc) else raw_loc, 'style': 'old'}

def fetch_old(eid):
    req = urllib.request.Request(BASE + str(eid), headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        final = r.geturl(); html = r.read().decode('utf-8', 'replace')
    if 'neonevents' in final:
        return {'style': 'new'}
    return from_detail_vo(html)

def fetch_new(eid, browser_ctx):
    """Render the new-style page in Chrome and read time, category and address from its text."""
    page = browser_ctx.new_page()
    try:
        page.goto(BASE + str(eid), wait_until='networkidle', timeout=90000)
        page.wait_for_timeout(5000)
        texts = []
        for f in page.frames:
            try: texts.append(f.evaluate('() => document.body ? document.body.innerText : ""'))
            except Exception: pass
        text = '\n'.join(texts)
        dbg = os.environ.get('BORP_DEBUG_DIR')
        if dbg:  # branch tests only: the rendered page text, links removed, to check the reader
            os.makedirs(dbg, exist_ok=True)
            open(os.path.join(dbg, 'newstyle-%s.txt' % eid), 'w').write(LINK.sub('[link removed]', re.sub(r'\S*(zoom|https?://|www\.)\S*', '[link removed]', text, flags=re.I)))
        return parse_new_text(text)
    finally:
        page.close()

def parse_new_text(t):
    t = LINK.sub(' ', t)  # never keep links
    out = {'style': 'new', 'title': '', 'date': '', 'start': '', 'end': '', 'category': '',
           'street': '', 'city': '', 'zip': '', 'venue': '', 'virtual': False}
    m = re.search(r'([A-Z][a-z]{2})[a-z]*\.? (\d{1,2}),? (\d{4})', t)
    if m:
        out['date'] = datetime.datetime.strptime('%s %s %s' % m.groups(), '%b %d %Y').date().isoformat()
    m = re.search(r'(\d{1,2}):(\d{2})\s*([AaPp][Mm])\s*(?:-|to|–)\s*(\d{1,2}):(\d{2})\s*([AaPp][Mm])', t)
    if m:
        out['start'] = clean_time(*m.group(1, 2, 3)); out['end'] = clean_time(*m.group(4, 5, 6))
    m = re.search(r'(\d{1,6} [^\n,]{2,60}?(?:St|Street|Ave|Avenue|Blvd|Way|Rd|Road|Dr|Drive|Ln|Lane|Ct|Pl|Pkwy)\.?)\s*,?\s*\n?\s*([A-Z][A-Za-z .]+),?\s*(?:CA|California)\s*(\d{5})?', t)
    if m:
        out['street'], out['city'], out['zip'] = m.group(1).strip(), m.group(2).strip(), m.group(3) or ''
    m = re.search(r'Category\s*\n\s*([^\n]+)', t)
    if m: out['category'] = m.group(1).strip()
    return out

def main():
    args = sys.argv[1:]
    def opt(name, default):
        if name in args:
            i = args.index(name); v = args[i + 1]; del args[i:i + 2]; return v
        return default
    pause = float(opt('--pause', '6')); max_new = int(opt('--max-new', '400'))
    no_browser = '--no-browser' in args
    args = [a for a in args if a != '--no-browser']
    cache_path, months = args[0], args[1:]
    try: cache = json.load(open(cache_path))
    except FileNotFoundError: cache = {}
    want = {}
    for f in months:
        d = json.load(open(f))
        for tok in d['sessions'].split():
            day, ti, eid = tok.split(':'); want[eid] = d['titles'][int(ti)]
    todo = [e for e, title in want.items() if e not in cache or cache[e].get('neon_title') != title or not cache[e].get('ok')]
    todo = todo[:max_new]
    fetched, browser, pw = 0, None, None
    for i, eid in enumerate(todo):
        if i: time.sleep(pause)
        rec = None; why = ''
        try:
            rec = fetch_old(eid)
            if rec and rec.get('style') == 'new':
                if no_browser:
                    rec, why = None, 'new-style page (needs the browser)'
                else:
                    if browser is None:
                        from playwright.sync_api import sync_playwright
                        pw = sync_playwright().start()
                        browser = pw.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--no-sandbox']).new_context()
                    rec = fetch_new(eid, browser)
        except Exception as ex:
            rec, why = None, '%s' % type(ex).__name__
        if rec is None and not why:
            why = 'no event data on the page'
        ok = bool(rec and rec.get('date') and rec.get('start') and rec.get('end') and rec.get('category'))
        if rec and not ok:
            missing = [k for k in ('date', 'start', 'end', 'category') if not rec.get(k)]
            why = 'missing ' + ', '.join(missing)
        entry = dict(rec or {}); entry.update(neon_title=want[eid], ok=ok, why='' if ok else why,
                                               checked=datetime.date.today().isoformat())
        cache[eid] = entry; fetched += 1
        if fetched % 10 == 0:
            json.dump(cache, open(cache_path, 'w'), indent=1, sort_keys=True)
    if browser is not None:
        browser.close(); pw.stop()
    json.dump(cache, open(cache_path, 'w'), indent=1, sort_keys=True)
    unreadable = sorted(e for e in want if not cache.get(e, {}).get('ok'))
    print(json.dumps({'fetched': fetched, 'cached': len(want) - len([e for e in want if e not in cache]),
                      'sessions_ids': len(want), 'unreadable': unreadable}))

if __name__ == '__main__':
    main()
