#!/usr/bin/env python3
"""Read each session's details from its public Neon event page (no login) and keep them in a cache.

Usage: python3 -I tools/neon_details.py CACHE.json NEON-MONTH.json [NEON-MONTH.json ...]
       [--pause SECONDS] [--max-reads N] [--no-browser]

Reads an event page when the event is new, its title changed, or it was last read on an earlier day
(so time and place edits come through at least daily). A page that could not be read last time is
tried again only every --retry-hours hours (default 3), since runs are every 30 minutes. Events read from
the Neon API in this run (--skip-api-run RUN) are skipped. Pauses between fetches.
Prints one JSON line: {"fetched": n, "wanted": n, "left_for_later": n, "kept_last_good": [...], "unreadable": [...], "cached": n}

Dec 15, 2026 guards (after four days of every page being re-read on every run):
- No page is loaded twice within --retry-hours, unless its title changed.
- An event the API covered before but not in this run waits --retry-hours after its last API answer
  before its page is read, so a short API hiccup costs no page loads at all.
- At most --max-reads pages a run (run.py passes what is left of the daily limit). New events go
  first, then changed titles, then retries, then the oldest details. The rest wait for the next run.
- A page that suddenly cannot be read never wipes good details: the last good details stay, marked
  with stale_since, refresh_failed and tried_at. tools/build_from_neon.py stops using them after
  config "max_stale_days".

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

MON3 = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
ADDR = re.compile(r'^(?:Meet:\s*)?(.*?),\s*([A-Za-z][A-Za-z .]+),\s*(?:CA|California),?\s*(\d{5})?\s*$')

def parse_new_text(t):
    """Read the Neon Events app page (rendered text). One event can hold several sessions:
       'Dec' / '12' / title / '10:00 AM - 4:00 PM PST' / ... / place name / 'street, City, CA, ZIP' / 'Get Tickets'.
    Returns event-level fields plus 'sessions': {'MM-DD': {start, end, venue, street, city, zip}}.
    The new-style page does not show the Category."""
    t = LINK.sub(' ', t)
    lines = [l.strip() for l in t.split('\n') if l.strip()]
    out = {'style': 'new', 'title': '', 'date': '', 'start': '', 'end': '', 'category': '',
           'street': '', 'city': '', 'zip': '', 'venue': '', 'virtual': False, 'sessions': {}}
    if 'Show more' in lines:
        k = lines.index('Show more')
        if k + 1 < len(lines) and not lines[k + 1].startswith('$') and lines[k + 1] != 'Get Tickets':
            out['venue'] = lines[k + 1]
    i = 0
    while i < len(lines) - 3:
        if lines[i] in MON3 and re.fullmatch(r'\d{1,2}', lines[i + 1]):
            mmdd = '%02d-%02d' % (MON3.index(lines[i]) + 1, int(lines[i + 1]))
            tm = re.match(r'(\d{1,2}):(\d{2})\s*([AP]M)\s*-\s*(\d{1,2}):(\d{2})\s*([AP]M)', lines[i + 3])
            if tm:
                sess = {'start': clean_time(*tm.group(1, 2, 3)), 'end': clean_time(*tm.group(4, 5, 6)),
                        'venue': '', 'street': '', 'city': '', 'zip': ''}
                j = i + 4
                while j < len(lines) and lines[j] != 'Get Tickets' and not (lines[j] in MON3 and j + 1 < len(lines) and re.fullmatch(r'\d{1,2}', lines[j + 1])):
                    am = ADDR.match(lines[j])
                    if am and j > i + 4:
                        street = am.group(1).strip()
                        if re.match(r'\d', street):
                            sess['street'] = street
                        sess['city'], sess['zip'], sess['venue'] = am.group(2).strip(), am.group(3) or '', lines[j - 1]
                    j += 1
                out['sessions'][mmdd] = sess
                i = j; continue
        i += 1
    if out['sessions']:
        first = sorted(out['sessions'])[0]; f = out['sessions'][first]
        out.update(start=f['start'], end=f['end'], street=f['street'], city=f['city'], zip=f['zip'], venue=f['venue'] or out['venue'])
        out['date'] = first  # month-day only; the year comes from the calendar
    return out

def main():
    args = sys.argv[1:]
    def opt(name, default):
        if name in args:
            i = args.index(name); v = args[i + 1]; del args[i:i + 2]; return v
        return default
    pause = float(opt('--pause', '6'))
    max_reads = int(opt('--max-reads', opt('--max-new', '400')))
    skip_run = opt('--skip-api-run', '')
    retry_hours = float(opt('--retry-hours', '3'))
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
    today = datetime.date.today().isoformat()
    now = datetime.datetime.now(datetime.timezone.utc)
    def when(v):
        try: at = datetime.datetime.fromisoformat((v or '').replace('Z', '+00:00'))
        except ValueError: return None
        return at if at.tzinfo else at.replace(tzinfo=datetime.timezone.utc)
    def hours_since(c, *keys):
        """Hours since the newest of these time stamps on a cache entry. None if it has none."""
        ats = [t for t in (when(c.get(k)) for k in keys) if t]
        return (now - max(ats)).total_seconds() / 3600 if ats else None
    def tried_recently(c):
        h = hours_since(c, 'checked_at', 'tried_at')
        return h is not None and h < retry_hours
    def needs_read(e, title):
        """Why this event's page should be read now ('' = it should not). The order is the priority."""
        c = cache.get(e)
        if c is None: return 'new'
        if c.get('style') == 'api' and c.get('ok') and not c.get('refresh_failed'):
            # Read from the Neon API in this run: done.
            if skip_run and c.get('api_run') == skip_run: return ''
            if c.get('neon_title') != title: return 'title'
            # The search did not return it, the API failed, or its answer was unusable this run:
            # fall back to its public page, but only once the API details are retry_hours old.
            h = hours_since(c, 'api_run')
            return 'api-missed' if (h is None or h >= retry_hours) and not tried_recently(c) else ''
        if not c.get('ok') or c.get('refresh_failed'):
            # Could not be read last time (for example Explore More Clinic): try again right away
            # if its title changed, otherwise only every retry_hours hours.
            return 'retry' if (c.get('neon_title') != title or not tried_recently(c)) else ''
        if c.get('neon_title') != title: return 'title'
        if tried_recently(c): return ''
        # Dec 9, 2026 fix: time and place edits in Neon keep the same title, so every page is
        # read again once a day (next-gen pages always; legacy pages when the API did not run).
        return 'daily' if c.get('checked') != today else ''
    order = ['new', 'title', 'retry', 'api-missed', 'daily']
    todo = [(order.index(w), hours_since(cache.get(e) or {}, 'checked_at', 'tried_at', 'api_run') or 0, e)
            for e, w in ((e, needs_read(e, title)) for e, title in want.items()) if w]
    todo.sort(key=lambda x: (x[0], -x[1]))
    wanted = len(todo)
    todo = [e for _, _, e in todo][:max(0, max_reads)]
    kept = []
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
        need = ('date', 'start', 'end') if (rec or {}).get('style') == 'new' else ('date', 'start', 'end', 'category')
        ok = bool(rec and all(rec.get(k) for k in need))
        if rec and not ok:
            missing = [k for k in need if not rec.get(k)]
            why = 'missing ' + ', '.join(missing)
        stamp = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
        old = cache.get(eid) or {}
        if not ok and old.get('ok'):
            # Keep the last good details: a page that suddenly cannot be read is a reading problem,
            # not a real change. checked, checked_at and api_run keep the time of the last GOOD read.
            entry = dict(old)
            entry.update(neon_title=want[eid], tried_at=stamp, refresh_failed=why or 'could not be read')
            entry.setdefault('stale_since', stamp)
            kept.append(eid)
        else:
            entry = dict(rec or {}); entry.update(neon_title=want[eid], ok=ok, why='' if ok else why,
                                                   checked=datetime.date.today().isoformat(), checked_at=stamp)
        cache[eid] = entry; fetched += 1
        if fetched % 10 == 0:
            json.dump(cache, open(cache_path, 'w'), indent=1, sort_keys=True)
    if browser is not None:
        browser.close(); pw.stop()
    json.dump(cache, open(cache_path, 'w'), indent=1, sort_keys=True)
    unreadable = sorted(e for e in want if not cache.get(e, {}).get('ok'))
    stale = sorted(e for e in want if cache.get(e, {}).get('ok') and cache[e].get('refresh_failed'))
    print(json.dumps({'fetched': fetched, 'wanted': wanted, 'left_for_later': wanted - fetched, 'kept_last_good': sorted(kept),
                      'stale': stale, 'cached': len(want) - len([e for e in want if e not in cache]),
                      'sessions_ids': len(want), 'unreadable': unreadable}))

if __name__ == '__main__':
    main()
