#!/usr/bin/env python3
"""Read legacy Neon event details from the Neon API v2, every run, into the details cache.

Usage: python3 -I tools/neon_api.py CACHE.json YYYY-MM [YYYY-MM ...] [--fields-out FILE] --calendar NEON-MONTH.json [...]
Needs NEON_ORG_ID and NEON_API_KEY in the environment (GitHub Secrets). The key is never printed or logged.
Exit 0: done. Exit 2: no secrets. Exit 3: the API failed. On 2 or 3 the run falls back to reading event pages.
Prints one JSON line: {"api": "ok", "events": n, "extra_gets": n, ...}

- Which events show on the site still comes from Neon's public calendar pages, so unpublished events never appear.
- POST /events/search with a date range covering the months shown. Field names are taken from
  GET /events/search/outputFields and /searchFields, never guessed blindly.
- GET /events/{id} only for fields missing from the search output (category, location name), cached for one day.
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

def clean_time(t):
    """'09:30 AM', '9:30 am', '09:30:00', '21:30' -> '9:30 AM'."""
    t = (t or '').strip()
    m = re.match(r'^(\d{1,2}):(\d{2})(?::\d{2})?\s*([AaPp][Mm])?$', t)
    if not m: return ''
    h, mi, ap = int(m.group(1)), m.group(2), (m.group(3) or '').upper()
    if not ap:
        ap = 'PM' if h >= 12 else 'AM'; h = h % 12 or 12
    return '%d:%s %s' % (h, mi, ap)

def clean_date(d):
    m = re.match(r'^(\d{4})-(\d{2})-(\d{2})', (d or '').strip())
    if m: return '%s-%s-%s' % m.groups()
    m = re.match(r'^(\d{1,2})/(\d{1,2})/(\d{4})', (d or '').strip())
    if m: return '%s-%02d-%02d' % (m.group(3), int(m.group(1)), int(m.group(2)))
    return ''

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
    recs, mode, gets, why_get = {}, 'search', 0, ''
    try:
        must = ('id', 'name', 'start_date', 'start_time', 'end_time')
        if not start_search or any(not fmap[k] for k in must):
            raise ApiError('needed fields not offered: ' + ', '.join([k for k in must if not fmap[k]] + ([] if start_search else ['search: Event Start Date'])))
        (y0, m0), (y1, m1) = months[0], months[-1]
        first = '%04d-%02d-01' % (y0, m0)
        last = '%04d-%02d-%02d' % (y1, m1, calendar.monthrange(y1, m1)[1])
        outputs = [v for v in fmap.values() if v]
        rows, page = [], 0
        while True:  # one search request at a time (Neon's limit for events/search)
            ans = call('POST', '/events/search', {
                'searchFields': [{'field': start_search, 'operator': 'GREATER_AND_EQUAL', 'value': first},
                                 {'field': start_search, 'operator': 'LESS_AND_EQUAL', 'value': last}],
                'outputFields': outputs, 'pagination': {'currentPage': page, 'pageSize': 200}}, auth=auth)
            rows += (ans or {}).get('searchResults') or []
            pg = (ans or {}).get('pagination') or {}
            page += 1
            if page >= int(pg.get('totalPages') or 1) or page > 50: break
        need_get = [k for k in ('category', 'venue', 'street', 'city', 'zip', 'publish', 'archived') if not fmap[k]]
        for r in rows:
            g = lambda k: r.get(fmap[k]) if fmap[k] else None
            eid = str(g('id') or '').strip()
            # Only events on the public calendar are kept, so unpublished events never reach the
            # cache (it is saved in a public repo). Next-gen events keep their page read.
            if not eid or eid not in on_calendar or (cache.get(eid) or {}).get('style') == 'new': continue
            rec = {'title': text(g('name')), 'date': clean_date(g('start_date')), 'end_date': clean_date(g('end_date')),
                   'start': clean_time(g('start_time')), 'end': clean_time(g('end_time')),
                   'category': text(g('category')), 'venue': text(g('venue')), 'street': text(g('street')),
                   'city': text(g('city')), 'zip': text(g('zip'))[:5],
                   'publish': truthy(g('publish')) if fmap['publish'] else None,
                   'archived': truthy(g('archived')) if fmap['archived'] else None}
            if need_get:
                # fields the search does not offer: GET /events/{id}, cached one day
                e = extra.get(eid)
                if not e or e.get('checked') != today:
                    try:
                        e = from_event(call('GET', '/events/%s' % eid, auth=auth) or {}); e['checked'] = today
                        extra[eid] = e; gets += 1
                    except ApiError:
                        pass
                if e:
                    for k in need_get:
                        if not rec.get(k) and e.get(k) not in (None, ''): rec[k] = e[k]
            recs[eid] = rec
    except ApiError as ex:
        if 'HTTP 403' not in str(ex) and 'not offered' not in str(ex):
            print(json.dumps({'api': 'failed', 'why': str(ex)})); sys.exit(3)
        # The API user may read single events but not search them: read each calendar event (at most 4 a second).
        mode, why_get = 'get', str(ex)
        failures = 0
        for eid in on_calendar:
            if (cache.get(eid) or {}).get('style') == 'new':
                continue  # next-gen events are not in the API: their page is read instead
            try:
                recs[eid] = from_event(call('GET', '/events/%s' % eid, auth=auth) or {}); gets += 1
            except ApiError as ex2:
                failures += 1
                if '404' not in str(ex2) and failures > 10:
                    print(json.dumps({'api': 'failed', 'why': 'event lookups failing: ' + str(ex2)})); sys.exit(3)

    got = 0
    for eid, rec in recs.items():
        ok = bool(rec.get('date') and rec.get('start') and rec.get('end'))
        old = cache.get(eid, {})
        rec.update(style='api', ok=ok, why='' if ok else 'API has no date or time', checked=today,
                   api_run=RUN, neon_title=old.get('neon_title', on_calendar.get(eid, rec.get('title', ''))))
        rec.pop('checked_extra', None)
        cache[eid] = rec; got += 1
    json.dump(cache, open(cache_path, 'w'), indent=1, sort_keys=True)
    json.dump(extra, open(extra_path, 'w'), indent=1, sort_keys=True)
    print(json.dumps({'api': 'ok', 'mode': mode, 'why_mode': why_get, 'run': RUN, 'events': got, 'extra_gets': gets}))

def from_event(d):
    """GET /events/{id} answer -> the fields we keep. Drops descriptions, summaries and URLs."""
    loc = d.get('location') or {}
    cat = d.get('category') or {}
    dates = d.get('eventDates') or {}
    return {'title': text(d.get('name')), 'date': clean_date(dates.get('startDate')), 'end_date': clean_date(dates.get('endDate')),
            'start': clean_time(dates.get('startTime')), 'end': clean_time(dates.get('endTime')),
            'category': category_name(cat),
            'venue': text(loc.get('name')), 'street': text(loc.get('address')),
            'city': text(loc.get('city')), 'zip': text(loc.get('zipCode'))[:5],
            'publish': d.get('publishEvent'), 'archived': d.get('archived')}

def category_name(cat):
    """The API gives the category as {"name": ...} or as a list of those. Use the first name."""
    if isinstance(cat, list):
        cat = next((c for c in cat if isinstance(c, dict) and c.get('name')), cat[0] if cat else '')
    if isinstance(cat, dict):
        cat = cat.get('name')
    return text(cat)

if __name__ == '__main__':
    main()
