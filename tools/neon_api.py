#!/usr/bin/env python3
"""Read legacy Neon event details from the Neon API v2, every run, into the details cache.

Usage: python3 -I tools/neon_api.py CACHE.json YYYY-MM [YYYY-MM ...] [--fields-out FILE] --calendar NEON-MONTH.json [...]
Needs NEON_ORG_ID and NEON_API_KEY in the environment (GitHub Secrets). The key is never printed or logged.
Exit 0: done. Exit 2: no secrets. Exit 3: the API failed. Exit 4: the answer looks wrong (see the sanity check
in main). On 2, 3 or 4 nothing is saved and the run falls back to reading event pages.
Prints one JSON line: {"api": "ok", "rows": n, "events": n, "unusable": n, "fixed_by_get": n, "extra_gets": n, ...}
  rows      events on the public calendar that the search returned
  events    of those, how many had a usable date, start and end time and were saved
  unusable  how many did not (their last good details in the cache are left alone)

- Which events show on the site still comes from Neon's public calendar pages, so unpublished events never appear.
- POST /events/search with a date range covering the months shown. Field names are taken from
  GET /events/search/outputFields and /searchFields, never guessed blindly.
- GET /events/{id} only for fields missing from the search output (category, location name), cached for one day.
- Dec 15, 2026 fix: if a search row has no usable date, start or end time, the same event is asked for with
  GET /events/{id} (kept for --get-refresh-minutes, default 120, and at most --max-gets a run, default 300).
  If that has no usable date and time either, NOTHING is saved for the event: the cache keeps its last good
  details. (Before, the unusable answer replaced them, and every run then re-read every event page.)
  The JSON line counts what was missing and shows the SHAPE of the raw values (digits as 9, letters as a or A),
  never the values, so a changed Neon format can be seen in the report.
- Dec 17, 2026: since Dec 12 the search gives times with a time zone label ('09:30:00 AM Pacific Time - Los Angeles').
  A label that plainly means Pacific time is read (see PACIFIC). Any other label is not: that event is looked
  up on its own, as above. And if the labelled times differ from the last good details on a third of all
  events at once, none of them is trusted that run: every event is looked up on its own instead.
  The JSON line names the labels seen ("zones") and how the labelled times compared ("zone_check").
- If the API user may not search (HTTP 403), each event on the public calendar is read with GET /events/{id}
  instead, every run (about 150 calls, at most 4 a second). Next-gen events are skipped (not in the API).
- Rate limits: events/search one request at a time; other calls at most 5 a second. On 429: back off and retry.
- Keeps only: name, start/end date and time, category, location name, street, city, ZIP, publishEvent, archived.
  Never keeps descriptions, summaries, meeting links or anything about people.
"""
import base64, datetime, calendar, json, os, re, sys, time, urllib.error, urllib.request

API = 'https://api.neoncrm.com/v2'
VERSION = '2.12'
LINK = re.compile(r'https?://|www\.|zoom\.us', re.I)

class ApiError(Exception):
    pass

def auth_header():
    org, key = os.environ.get('NEON_ORG_ID', ''), os.environ.get('NEON_API_KEY', '')
    if not org or not key:
        return None
    return 'Basic ' + base64.b64encode(('%s:%s' % (org, key)).encode()).decode()

_last_call = [0.0]
def call(method, path, body=None, auth=None, tries=5):
    """One API call. Never includes the key in anything it prints or raises."""
    for attempt in range(tries):
        gap = time.time() - _last_call[0]
        if gap < 0.25: time.sleep(0.25 - gap)  # at most 4 calls a second, under the limit of 5
        _last_call[0] = time.time()
        req = urllib.request.Request(API + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={'Authorization': auth, 'NEON-API-VERSION': VERSION,
                                              'Content-Type': 'application/json', 'Accept': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode('utf-8') or 'null')
        except urllib.error.HTTPError as ex:
            if ex.code == 429 or ex.code >= 500:
                wait = ex.headers.get('Retry-After')
                time.sleep(min(float(wait) if wait and wait.replace('.', '').isdigit() else 2 ** (attempt + 1), 60))
                continue
            raise ApiError('%s %s answered HTTP %d' % (method, path.split('?')[0], ex.code))
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(2 ** (attempt + 1))
            continue
    raise ApiError('%s %s kept failing (rate limit or network)' % (method, path.split('?')[0]))

def field_names(obj):
    """outputFields / searchFields answers: lists of names or of {"fieldName": ...}, maybe split standard/custom."""
    out = []
    items = []
    if isinstance(obj, dict):
        for k in ('standardFields', 'fields', 'outputFields', 'searchFields'):
            if isinstance(obj.get(k), list): items += obj[k]
    elif isinstance(obj, list):
        items = obj
    for it in items:
        if isinstance(it, str): out.append(it)
        elif isinstance(it, dict):
            n = it.get('fieldName') or it.get('name') or it.get('displayName')
            if n: out.append(n)
    return out

WANT = {  # our key: candidate API field names, first match wins (case and spaces ignored)
    'id': ['Event ID'],
    'name': ['Event Name'],
    'start_date': ['Event Start Date'],
    'start_time': ['Event Start Time'],
    'end_date': ['Event End Date'],
    'end_time': ['Event End Time'],
    'category': ['Event Category Name', 'Event Category', 'Category Name', 'Category'],
    'venue': ['Event Location Name', 'Location Name', 'Event Location'],
    'street': ['Event Address', 'Event Address Line 1', 'Event Location Address', 'Location Address', 'Address Line 1'],
    'city': ['Event City', 'Event Location City', 'Location City', 'City'],
    'zip': ['Event Zip Code', 'Event Location Zip Code', 'Event Zip', 'Location Zip Code', 'Zip Code'],
    'publish': ['Event Web Publish', 'Publish Event', 'Event Publish', 'Web Publish', 'Event Published'],
    'archived': ['Event Archive', 'Event Archived', 'Archived', 'Archive'],
}

def pick(names, candidates):
    norm = lambda s: re.sub(r'[^a-z0-9]', '', s.lower())
    by = dict((norm(n), n) for n in names)
    for c in candidates:
        if norm(c) in by: return by[norm(c)]
    return None

# Dec 17, 2026: since Dec 12 Neon's search gives times followed by a time zone label, like
# '09:30:00 AM Pacific Time - Los Angeles'. Only a label that plainly means Pacific time is read.
# Any other label (another zone, or words we do not know) makes the time unusable, so that event is
# looked up on its own instead: the right Pacific time would be a guess.
PACIFIC = re.compile(r'^(?:\(?(?:gmt|utc) ?-0?[78](?::?00)?\)? ?)?'
                     r'(?:pacific(?: (?:standard |daylight )?time)?(?: \(us (?:&|and) canada\))?(?: - los angeles)?'
                     r'|america/los angeles|us/pacific|los angeles|pt|pst|pdt)$')
TIME = re.compile(r'^(?:\d{4}-\d{2}-\d{2}[T ])?(\d{1,2}):(\d{2})(?::\d{2}(?:\.\d+)?)?\s*(?:([AaPp])\.?[Mm]\.?(?![A-Za-z]))?\s*(.*)$', re.S)

def split_time(t):
    """A raw time -> (clock, label): '09:30:00 AM Pacific Time - Los Angeles' -> ('9:30 AM', 'Pacific Time - Los Angeles').
    clock is '' when the digits are not a time. label is whatever follows the time, '' when nothing does."""
    t = ('' if t is None else str(t)).strip()
    m = TIME.match(t)
    if not m: return '', ''
    h, mi, ap, label = int(m.group(1)), m.group(2), (m.group(3) or '').upper(), m.group(4).strip()
    if int(mi) > 59 or h > 23 or (ap and not 1 <= h <= 12): return '', label
    if ap: ap += 'M'
    else:
        ap = 'PM' if h >= 12 else 'AM'; h = h % 12 or 12
    return '%d:%s %s' % (h, mi, ap), label

def is_pacific(label):
    return bool(PACIFIC.match(re.sub(r'\s+', ' ', label.replace('_', ' ')).strip(' .').lower()))

def clean_time(t, zone_labels=True):
    """'09:30 AM', '9:30 am', '09:30:00', '21:30', '09:30:00.000', '2026-12-19T09:30:00', '9:30 AM PST',
    '09:30:00 AM Pacific Time - Los Angeles' -> '9:30 AM'.
    A time with a UTC offset, a Z or any label that is not plainly Pacific time is not read: the right
    Pacific time would be a guess. zone_labels=False reads no labelled time at all (see main)."""
    clock, label = split_time(t)
    if not clock or (label and not (zone_labels and is_pacific(label))): return ''
    return clock

def zone_label(t):
    """The time zone label after a time, for the report: 'Pacific Time - Los Angeles'. '' when there is none.
    Only plain label characters are passed on; anything else is shown as a shape (see shape)."""
    clock, label = split_time(t)
    if not clock or not label: return ''
    return label[:40] if re.match(r'^[A-Za-z(][A-Za-z0-9 /_&()+:.\-]*$', label) else shape(label)

MONTHS3 = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']

def clean_date(d):
    """'2026-12-19', '2026-12-19T09:30:00', '12/19/2026', 'Dec 19, 2026', 'December 19, 2026' -> '2026-12-19'."""
    d = ('' if d is None else str(d)).strip()
    y = mo = da = None
    m = re.match(r'^(\d{4})-(\d{2})-(\d{2})(?![\d])', d)
    if m: y, mo, da = (int(x) for x in m.groups())
    else:
        m = re.match(r'^(\d{1,2})/(\d{1,2})/(\d{4})(?![\d])', d)
        if m: mo, da, y = (int(x) for x in m.groups())
        else:
            m = re.match(r'^([A-Za-z]{3})[a-z]*\.? (\d{1,2}),? (\d{4})(?![\d])', d)
            if m and m.group(1).lower() in MONTHS3:
                mo, da, y = MONTHS3.index(m.group(1).lower()) + 1, int(m.group(2)), int(m.group(3))
    try: return datetime.date(y, mo, da).isoformat() if y else ''
    except ValueError: return ''

def shape(v):
    """What a raw API value looks like, without the value itself: digits become 9, letters a or A.
    '2026-12-19' -> '9999-99-99', '09:30 AM' -> '99:99 AA', nothing -> 'null'. Safe for the public report."""
    if v is None: return 'null'
    if not isinstance(v, str): return type(v).__name__
    if not v.strip(): return 'empty'
    return re.sub(r'[a-z]', 'a', re.sub(r'[A-Z]', 'A', re.sub(r'\d', '9', v.strip())))[:48]

def usable(rec):
    return bool(rec.get('date') and rec.get('start') and rec.get('end'))

def minutes_since(iso, now):
    try: at = datetime.datetime.strptime(iso or '', '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc)
    except ValueError: return None
    return (now - at).total_seconds() / 60

def truthy(v):
    if isinstance(v, bool): return v
    return str(v).strip().lower() in ('true', 'yes', '1', 'y')

def text(v):
    v = '' if v is None else str(v).strip()
    return '' if LINK.search(v) else v

RUN = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

def main():
    args = sys.argv[1:]
    fields_out = None
    if '--fields-out' in args:
        i = args.index('--fields-out'); fields_out = args[i + 1]; del args[i:i + 2]
    def opt(name, default):
        if name in args:
            i = args.index(name); v = args[i + 1]; del args[i:i + 2]; return v
        return default
    get_refresh = float(opt('--get-refresh-minutes', '120')); max_gets = int(opt('--max-gets', '300'))
    mass_share = float(opt('--mass-change-share', '0.3')); mass_min = int(opt('--mass-change-min', '20'))
    calendar_files = []
    if '--calendar' in args:
        i = args.index('--calendar'); calendar_files = args[i + 1:]; del args[i:]
    cache_path, months = args[0], [tuple(int(v) for v in x.split('-')) for x in args[1:]]
    auth = auth_header()
    if not auth:
        print(json.dumps({'api': 'no-secrets'})); sys.exit(2)
    # Standard Neon event search fields, used when the field lists cannot be read (some API users
    # may not have permission for them). Checked against the real answer below.
    STANDARD = ['Event ID', 'Event Name', 'Event Start Date', 'Event Start Time', 'Event End Date', 'Event End Time',
                'Event Category Name', 'Event Web Publish', 'Event Archive']
    def try_list(path):
        try: return field_names(call('GET', path, auth=auth)), ''
        except ApiError as ex: return None, str(ex)
    out_names, out_err = try_list('/events/search/outputFields')
    search_names, search_err = try_list('/events/search/searchFields')
    if fields_out:
        probe = {'outputFields': out_err or 'ok', 'searchFields': search_err or 'ok'}
        for label, method, path, body in (
                ('search (2 fields)', 'POST', '/events/search', {'searchFields': [{'field': 'Event Start Date', 'operator': 'GREATER_AND_EQUAL', 'value': '%04d-%02d-01' % months[0]}],
                                                              'outputFields': ['Event ID', 'Event Name'], 'pagination': {'currentPage': 0, 'pageSize': 1}}),
                ('one event', 'GET', '/events/%s' % (os.environ.get('NEON_PROBE_EVENT') or '160884'), None),
                ('event categories', 'GET', '/events/categories', None)):
            try:
                ans = call(method, path, body, auth=auth); probe[label] = 'ok' + (' (keys: %s)' % ', '.join(sorted(ans)[:30]) if isinstance(ans, dict) else '')
            except ApiError as ex:
                probe[label] = str(ex)
        open(fields_out + '.probe.json', 'w').write(json.dumps(probe, indent=1))
    if out_names is None: out_names = STANDARD
    if search_names is None: search_names = ['Event Start Date']
    try: cache = json.load(open(cache_path))
    except FileNotFoundError: cache = {}
    extra_path = cache_path.replace('.json', '-api-extra.json')
    try: extra = json.load(open(extra_path))
    except FileNotFoundError: extra = {}
    today = datetime.date.today().isoformat()
    on_calendar = {}
    for f in calendar_files:
        d = json.load(open(f))
        for tok in d['sessions'].split():
            _, ti, eid = tok.split(':'); on_calendar[eid] = d['titles'][int(ti)]

    fmap = dict((k, pick(out_names, c)) for k, c in WANT.items())
    start_search = pick(search_names, ['Event Start Date'])
    if fields_out:
        open(fields_out, 'w').write(json.dumps({'output_fields': out_names, 'search_fields': search_names,
                                                 'chosen_output': fmap, 'chosen_search': start_search}, indent=1))
    mode, why_get, rows, gets = 'search', '', [], [0]
    now = datetime.datetime.now(datetime.timezone.utc)

    def read_rows(zone_labels):
        """Search rows -> records. zone_labels=False: a time with a time zone label is not read, so each
        such event is looked up on its own instead (used when the labelled times look wrong, see below)."""
        recs, fixed, missing, shapes = {}, 0, {'date': 0, 'start': 0, 'end': 0}, {}
        zones = {'read': {}, 'not_read': {}}
        need_get = [k for k in ('category', 'venue', 'street', 'city', 'zip', 'publish', 'archived') if not fmap[k]]
        get_fails = 0
        for r in rows:
            if not isinstance(r, dict): continue
            g = lambda k: r.get(fmap[k]) if fmap[k] else None
            eid = str(g('id') or '').strip()
            # Only events on the public calendar are kept, so unpublished events never reach the
            # cache (it is saved in a public repo).
            if not eid or eid not in on_calendar: continue
            # A next-gen page that was read fine keeps its page read: it can hold several sessions with
            # their own times, which the API does not offer. One that could NOT be read takes the API's
            # answer (Dec 15, 2026: three tournaments sat blank because this skipped every next-gen page).
            old = cache.get(eid) or {}
            if old.get('style') == 'new' and old.get('ok'): continue
            rec = {'title': text(g('name')), 'date': clean_date(g('start_date')), 'end_date': clean_date(g('end_date')),
                   'start': clean_time(g('start_time'), zone_labels), 'end': clean_time(g('end_time'), zone_labels),
                   'category': text(g('category')), 'venue': text(g('venue')), 'street': text(g('street')),
                   'city': text(g('city')), 'zip': text(g('zip'))[:5],
                   'publish': truthy(g('publish')) if fmap['publish'] else None,
                   'archived': truthy(g('archived')) if fmap['archived'] else None}
            for k, f in (('start', 'start_time'), ('end', 'end_time')):
                z = zone_label(g(f))
                if z:
                    zc = zones['read' if rec[k] else 'not_read']; zc[z] = zc.get(z, 0) + 1
            row_ok = usable(rec)
            if not row_ok:
                for k, f in (('date', 'start_date'), ('start', 'start_time'), ('end', 'end_time')):
                    if not rec[k]:
                        missing[k] += 1
                        sh = shapes.setdefault(f, {}); v = shape(g(f)); sh[v] = sh.get(v, 0) + 1
            if need_get or not row_ok:
                # GET /events/{id}: for fields the search does not offer (kept one day), and for a search
                # row with no usable date or time (kept get_refresh minutes, so time edits still arrive).
                e = extra.get(eid)
                age = minutes_since((e or {}).get('at'), now)
                fresh = bool(e) and ((age is not None and age < get_refresh) if not row_ok else e.get('checked') == today)
                if not fresh and gets[0] < max_gets and get_fails < 5:
                    try:
                        e = from_event(call('GET', '/events/%s' % eid, auth=auth) or {}, shapes); e['checked'] = today; e['at'] = RUN
                        extra[eid] = e; gets[0] += 1; fresh = True; get_fails = 0
                    except ApiError:
                        get_fails += 1  # five in a row: stop asking this run
                if e:
                    for k in need_get:
                        if not rec.get(k) and e.get(k) not in (None, ''): rec[k] = e[k]
                    if not row_ok and fresh and usable(e):
                        rec.update(date=e['date'], end_date=e.get('end_date') or '', start=e['start'], end=e['end'])
                        fixed += 1
            recs[eid] = rec
        return recs, fixed, missing, shapes, zones

    def changed_at_once(recs):
        """(events whose date or time differs from the last good details, events that could be compared)"""
        both = [(e, r) for e, r in recs.items() if usable(r) and (cache.get(e) or {}).get('ok') and usable(cache[e])]
        moved = [e for e, r in both if (r['date'], r['start'], r['end']) != (cache[e].get('date'), cache[e].get('start'), cache[e].get('end'))]
        return moved, both

    try:
        must = ('id', 'name', 'start_date', 'start_time', 'end_time')
        if not start_search or any(not fmap[k] for k in must):
            raise ApiError('needed fields not offered: ' + ', '.join([k for k in must if not fmap[k]] + ([] if start_search else ['search: Event Start Date'])))
        (y0, m0), (y1, m1) = months[0], months[-1]
        first = '%04d-%02d-01' % (y0, m0)
        last = '%04d-%02d-%02d' % (y1, m1, calendar.monthrange(y1, m1)[1])
        outputs = [v for v in fmap.values() if v]
        page = 0
        while True:  # one search request at a time (Neon's limit for events/search)
            ans = call('POST', '/events/search', {
                'searchFields': [{'field': start_search, 'operator': 'GREATER_AND_EQUAL', 'value': first},
                                 {'field': start_search, 'operator': 'LESS_AND_EQUAL', 'value': last}],
                'outputFields': outputs, 'pagination': {'currentPage': page, 'pageSize': 200}}, auth=auth)
            rows += (ans or {}).get('searchResults') or []
            pg = (ans or {}).get('pagination') or {}
            page += 1
            if page >= int(pg.get('totalPages') or 1) or page > 50: break
        recs, fixed, missing, shapes, zones = read_rows(True)
        # Sanity check (Dec 15, 2026): staff never change a third of all events in one half hour. If the API's
        # dates or times differ from the last good details for that many events at once, Neon most likely
        # changed a format or a time zone.
        moved, both = changed_at_once(recs)
        labelled = sum(zones['read'].values())
        zone_check = {'compared': len(both), 'different': len(moved)} if labelled else None
        distrusted = ''
        if labelled and len(both) >= max(1, mass_min) and len(moved) > mass_share * len(both):
            # Dec 17, 2026: the times that looked wrong came with a time zone label we read as Pacific.
            # Do not trust the labelled times this run: look each event up on its own instead, and
            # check those answers the same way.
            distrusted = '%d of %d events' % (len(moved), len(both))
            recs, fixed, missing, shapes, _ = read_rows(False)  # "zones" stays as first read: the labels were fine, the times were not
            moved, both = changed_at_once(recs)
    except ApiError as ex:
        # No one-by-one fallback: run.py reads the event pages instead and notes it in the report.
        print(json.dumps({'api': 'failed', 'why': str(ex)})); sys.exit(3)

    # Still a third of all events changed at once: save nothing, so a wrong time is never published. The
    # public pages are then read instead (tools/neon_details.py); if the change was real they will agree
    # with the API, and the next run accepts it again.
    if len(both) >= max(1, mass_min) and len(moved) > mass_share * len(both):
        why = '%d of %d events changed date or time at once, which looks like a Neon format or time zone change, not real edits' % (len(moved), len(both))
        json.dump(extra, open(extra_path, 'w'), indent=1, sort_keys=True)
        if distrusted: why += ' (the search times and the single lookups both)'
        print(json.dumps({'api': 'suspect', 'why': why, 'rows': len(recs), 'events': 0, 'unusable': len(recs),
                          'fixed_by_get': fixed, 'extra_gets': gets[0]})); sys.exit(4)

    got, bad = 0, []
    for eid, rec in recs.items():
        if not usable(rec):
            # Never save an answer with no date or time. The cache keeps the last good details, and
            # tools/neon_details.py decides if and when the public page is read instead.
            bad.append(eid); continue
        old = cache.get(eid, {})
        rec.update(style='api', ok=True, why='', checked=today,
                   api_run=RUN, neon_title=old.get('neon_title', on_calendar.get(eid, rec.get('title', ''))))
        cache[eid] = rec; got += 1
    json.dump(cache, open(cache_path, 'w'), indent=1, sort_keys=True)
    json.dump(extra, open(extra_path, 'w'), indent=1, sort_keys=True)
    out = {'api': 'ok', 'mode': mode, 'why_mode': why_get, 'run': RUN, 'rows': len(recs), 'events': got,
           'unusable': len(bad), 'fixed_by_get': fixed, 'extra_gets': gets[0]}
    if zones['read'] or zones['not_read']:
        # time zone labels on the search times (labels and counts only), and how the labelled times
        # compared with the last good details
        out['zones'] = dict((k, dict(sorted(v.items(), key=lambda kv: -kv[1])[:3])) for k, v in zones.items() if v)
    if zone_check: out['zone_check'] = zone_check
    if distrusted: out['zone_distrusted'] = distrusted
    if any(missing.values()):
        # counts and shapes only, never values: this line goes into the public report
        out['missing'] = missing
        out['shapes'] = dict((f, dict(sorted(sh.items(), key=lambda kv: -kv[1])[:3])) for f, sh in shapes.items())
        out['row_keys'] = sorted(str(k)[:40] for k in (rows[0] if rows and isinstance(rows[0], dict) else {}))[:20]
    if fields_out:
        open(fields_out + '.quality.json', 'w').write(json.dumps(out, indent=1))
    print(json.dumps(out))

def from_event(d, shapes=None):
    """GET /events/{id} answer -> the fields we keep. Drops descriptions, summaries and URLs."""
    d = d if isinstance(d, dict) else {}
    loc = d.get('location') if isinstance(d.get('location'), dict) else {}
    cat = d.get('category') or {}
    dates = d.get('eventDates') if isinstance(d.get('eventDates'), dict) else {}
    out = {'title': text(d.get('name')), 'date': clean_date(dates.get('startDate')), 'end_date': clean_date(dates.get('endDate')),
           'start': clean_time(dates.get('startTime')), 'end': clean_time(dates.get('endTime')),
           'category': category_name(cat),
           'venue': text(loc.get('name')), 'street': text(loc.get('address')),
           'city': text(loc.get('city')), 'zip': text(loc.get('zipCode'))[:5],
           'publish': d.get('publishEvent'), 'archived': d.get('archived')}
    if shapes is not None:
        for k, f in (('date', 'startDate'), ('start', 'startTime'), ('end', 'endTime')):
            if not out[k]:
                sh = shapes.setdefault('get ' + f, {}); v = shape(dates.get(f)); sh[v] = sh.get(v, 0) + 1
    return out

def category_name(cat):
    """The API gives the category as {"name": ...} or as a list of those. Use the first name."""
    if isinstance(cat, list):
        cat = next((c for c in cat if isinstance(c, dict) and c.get('name')), cat[0] if cat else '')
    if isinstance(cat, dict):
        cat = cat.get('name')
    return text(cat)

if __name__ == '__main__':
    main()
