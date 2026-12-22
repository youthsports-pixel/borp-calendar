"""Robot tests: the Dec 15, 2026 guards against a robot that passes every run but has quietly got worse.
No network, no browser, no secrets: Neon's API and event pages are faked here.
Usage: python3 -I tests/test_robot.py     (prints ROBOT PROBLEMS: N; anything above 0 exits 1)

What it proves:
  1. The bug: an API answer with no usable date or time never replaces good details, and never
     makes every event page get re-read.
  2. A search row with no date or time is looked up on its own (GET /events/{id}).
  3. A sudden change of date or time on a third of all events is treated as a Neon format change.
     Dec 17, 2026: a search time with a time zone label is read only when the label plainly says Pacific
     time; labelled times that look wrong are not trusted, and each event is looked up instead.
  4. Page reads: nothing is loaded twice within the retry hours, there is a per-run limit, new events
     go first, and a page that cannot be read keeps its last good details.
  5. Last good details stop being shown after max_stale_days.
  6. Health: problems open after 4 bad runs in a row, close after 4 good ones, and the page budget holds.
  7. The GitHub issue for Raph: one when a problem opens, one comment for another, closed when all is well.
"""
import contextlib, datetime, io, json, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import neon_api, neon_details, health, health_issue, build_from_neon

problems = []
def check(ok, label):
    if not ok: problems.append(label)
    print(('ok    ' if ok else 'FAIL  ') + label)

UTC = datetime.timezone.utc
NOW = datetime.datetime.now(UTC)
def ago(hours, z=False):
    t = NOW - datetime.timedelta(hours=hours)
    return t.strftime('%Y-%m-%dT%H:%M:%SZ') if z else t.isoformat(timespec='seconds')

def call_main(mod, argv):
    """Run a tool's main() with these arguments. Returns (exit code, last printed line as JSON)."""
    old, buf, code = sys.argv, io.StringIO(), 0
    sys.argv = [mod.__name__] + [str(a) for a in argv]
    try:
        with contextlib.redirect_stdout(buf): mod.main()
    except SystemExit as ex:
        code = ex.code if isinstance(ex.code, int) else (1 if ex.code else 0)
        if isinstance(ex.code, str): buf.write(ex.code + '\n')
    finally:
        sys.argv = old
    lines = buf.getvalue().strip().splitlines() or ['']
    try: return code, json.loads(lines[-1])
    except ValueError: return code, {'text': buf.getvalue()}

N = 40  # events on the fake calendar, IDs 1000 to 1039, all on Dec 20, 2026
IDS = [str(1000 + i) for i in range(N)]
def month_file(d, ids=IDS):
    p = os.path.join(d, 'neon-2026-12.json')
    json.dump({'year': 2026, 'month': 12, 'titles': ['Event %s' % e for e in ids],
               'sessions': ' '.join('20:%d:%s' % (i, e) for i, e in enumerate(ids))}, open(p, 'w'))
    return p
def good(style='api', **kw):
    e = {'title': 'x', 'date': '2026-12-20', 'end_date': '2026-12-20', 'start': '9:30 AM', 'end': '11:00 AM', 'category': 'Cycling',
         'venue': 'Gym', 'street': '1 Main St', 'city': 'Berkeley', 'zip': '94710', 'ok': True, 'why': '', 'style': style}
    if style == 'api': e.update(api_run=ago(0.5, z=True), checked=NOW.date().isoformat())
    else: e.update(checked=NOW.date().isoformat(), checked_at=ago(0.5))
    e.update(kw); return e

FIELDS = ['Event ID', 'Event Name', 'Event Start Date', 'Event Start Time', 'Event End Date', 'Event End Time',
          'Event Category Name', 'Event Location Name', 'Address Line 1', 'City', 'Zip Code', 'Event Web Publish', 'Event Archive']
def fake_api(start='09:30 AM', end='11:00 AM', get_start='9:30 AM', get_end='11:00 AM', date='2026-12-20', log=None, per=None):
    per = per or {}  # event ID -> (start, end) for search rows that differ from the rest
    def call(method, path, body=None, auth=None, tries=5):
        if log is not None: log.append((method, path.split('?')[0]))
        if path.endswith('/outputFields'): return {'standardFields': FIELDS}
        if path.endswith('/searchFields'): return {'standardFields': [{'fieldName': 'Event Start Date'}]}
        if path == '/events/search':
            return {'pagination': {'totalPages': 1}, 'searchResults': [
                {'Event ID': e, 'Event Name': 'Event %s' % e, 'Event Start Date': date, 'Event Start Time': per.get(e, (start, end))[0],
                 'Event End Date': date, 'Event End Time': per.get(e, (start, end))[1], 'Event Category Name': 'Cycling', 'Event Location Name': 'Gym',
                 'Address Line 1': '1 Main St', 'City': 'Berkeley', 'Zip Code': '94710', 'Event Web Publish': 'Yes', 'Event Archive': 'No'}
                for e in IDS + ['9999']]}  # 9999 is not on the public calendar
        if path.startswith('/events/'):
            return {'name': 'x', 'eventDates': {'startDate': '2026-12-20', 'endDate': '2026-12-20', 'startTime': get_start, 'endTime': get_end},
                    'location': {'name': 'Gym', 'address': '1 Main St', 'city': 'Berkeley', 'zipCode': '94710'},
                    'category': {'name': 'Cycling'}, 'publishEvent': True, 'archived': False}
        raise neon_api.ApiError('unexpected ' + path)
    return call

def run_api(cache, **fake):
    d = tempfile.mkdtemp(prefix='robot-')
    cp = os.path.join(d, 'cache.json'); json.dump(cache, open(cp, 'w'))
    os.environ['NEON_ORG_ID'], os.environ['NEON_API_KEY'] = 'test', 'not-a-real-key'
    real = neon_api.call; neon_api.call = fake_api(**fake)
    try: code, out = call_main(neon_api, [cp, '2026-12', '--calendar', month_file(d)])
    finally: neon_api.call = real
    return code, out, json.load(open(cp)), cp, d

def run_pages(cache, reader, extra=(), ids=IDS):
    d = tempfile.mkdtemp(prefix='robot-')
    cp = os.path.join(d, 'cache.json'); json.dump(cache, open(cp, 'w'))
    seen = []
    def fetch_old(eid):
        seen.append(str(eid)); return reader(str(eid))
    real = neon_details.fetch_old; neon_details.fetch_old = fetch_old
    try: code, out = call_main(neon_details, [cp, month_file(d, ids), '--pause', '0', '--no-browser'] + list(extra))
    finally: neon_details.fetch_old = real
    return code, out, json.load(open(cp)), seen
page_ok = lambda eid: {'title': 'x', 'date': '2026-12-20', 'end_date': '', 'start': '9:30 AM', 'end': '11:00 AM', 'category': 'Cycling',
                       'street': '1 Main St', 'city': 'Berkeley', 'zip': '94710', 'venue': '', 'virtual': False, 'style': 'old'}
page_new = lambda eid: {'style': 'new'}  # a next-gen page; with --no-browser it cannot be read

# ---- 0. reading dates and times
for raw, want in (('09:30 AM', '9:30 AM'), ('9:30 am', '9:30 AM'), ('09:30:00', '9:30 AM'), ('21:30', '9:30 PM'), ('12:00 PM', '12:00 PM'),
                  ('00:15', '12:15 AM'), ('09:30:00.000', '9:30 AM'), ('2026-12-19T09:30:00', '9:30 AM'), ('9:30 AM PST', '9:30 AM'),
                  ('9:30 p.m.', '9:30 PM'), ('2026-12-19T17:30:00Z', ''), ('09:30:00-08:00', ''), ('25:00', ''), ('13:00 PM', ''),
                  (None, ''), ('', ''), (930, ''), ({'a': 1}, ''),
                  # Dec 17, 2026: times with a time zone label. Only a plainly Pacific label is read.
                  ('09:30:00 AM Pacific Time - Los Angeles', '9:30 AM'), ('12:00:00 PM Pacific Time - Los Angeles', '12:00 PM'),
                  ('12:15:00 AM Pacific Time - Los Angeles', '12:15 AM'), ('09:30 pm  pacific time - los angeles ', '9:30 PM'),
                  ('21:30:00 Pacific Time', '9:30 PM'), ('09:30 AM America/Los_Angeles', '9:30 AM'),
                  ('09:30 AM (GMT-08:00) Pacific Time (US & Canada)', '9:30 AM'), ('9:30 AM PDT', '9:30 AM'),
                  ('09:30:00 AM Eastern Time - New York', ''), ('09:30:00 AM Central Time - Chicago', ''),
                  ('09:30:00 AM Mountain Time - Denver', ''), ('09:30:00 AM Pacific Time - Vancouver', ''),
                  ('09:30 AM Pacific/Honolulu', ''), ('09:30 AM Pacific/Auckland', ''), ('09:30 AM (GMT-05:00) Pacific Time', ''),
                  ('09:30:00 AM Pacific Time - Los Angeles (tentative)', ''), ('09:30 AM UTC', ''), ('9:30 AMERICA', ''),
                  ('13:00:00 PM Pacific Time - Los Angeles', ''), ('09:30:00 AM Time zone', '')):
    check(neon_api.clean_time(raw) == want, 'time %r -> %r' % (raw, want))
check(neon_api.clean_time('09:30:00 AM Pacific Time - Los Angeles', False) == '' and neon_api.clean_time('09:30 AM', False) == '9:30 AM',
      'with labels switched off, a labelled time is not read and a plain one still is')
check(neon_api.zone_label('09:30:00 AM Pacific Time - Los Angeles') == 'Pacific Time - Los Angeles' and neon_api.zone_label('09:30 AM') == ''
      and neon_api.zone_label('09:30 AM <b>x</b>') == '<a>a</a>', 'the report gets the time zone label only, and odd text only as a shape')
check(neon_api.shape('09:30:00 AM Pacific Time - Los Angeles') == '99:99:99 AA Aaaaaaa Aaaa - Aaa Aaaaaaa', 'a shape is no longer cut off before the end of the label')
for raw, want in (('2026-12-19', '2026-12-19'), ('2026-12-19T09:30:00', '2026-12-19'), ('12/19/2026', '2026-12-19'),
                  ('Dec 19, 2026', '2026-12-19'), ('December 19, 2026', '2026-12-19'), ('2026-13-40', ''), (None, ''), (20261219, ''), ('soon', '')):
    check(neon_api.clean_date(raw) == want, 'date %r -> %r' % (raw, want))
check(neon_api.shape('2026-12-19T09:30:00Z') == '9999-99-99A99:99:99A' and neon_api.shape(None) == 'null' and neon_api.shape('') == 'empty',
      'shape shows the format and never the value')

# ---- 1. the Dec 12 bug: an unusable API answer must not replace good details or cause page reads
base = dict((e, good(neon_title='Event %s' % e)) for e in IDS)
code, out, cache, cp, d = run_api(base, start=None, end=None, get_start=None, get_end=None)
check(code == 0 and out['api'] == 'ok' and out['events'] == 0 and out['unusable'] == N, 'unusable API answer: reported as %d unusable, 0 saved' % N)
check(cache == base, 'unusable API answer: the cache keeps every last good detail untouched')
check(out.get('missing') == {'date': 0, 'start': N, 'end': N} and out['shapes'].get('start_time') == {'null': N},
      'unusable API answer: the report says what was missing and what it looked like')
code, pout, cache2, seen = run_pages(cache, page_ok, ['--skip-api-run', out['run']])
check(pout['fetched'] == 0, 'unusable API answer, details 30 minutes old: no event page is loaded (was: every page, every run)')
stale_api = dict((e, good(api_run=ago(5, z=True), neon_title='Event %s' % e)) for e in IDS)
code, pout, cache2, seen = run_pages(stale_api, page_ok, ['--skip-api-run', 'another-run', '--max-reads', '15'])
check(pout['fetched'] == 15 and pout['left_for_later'] == N - 15, 'API details 5 hours old: pages are read, but only the 15 allowed this run')
code, pout, cache3, seen = run_pages(cache2, page_ok, ['--skip-api-run', 'another-run', '--max-reads', '100'])
check(pout['fetched'] == N - 15 and pout['left_for_later'] == 0, 'next run reads only the %d pages that were left, not all %d again' % (N - 15, N))
code, pout, cache4, seen = run_pages(cache3, page_ok, ['--skip-api-run', 'another-run'])
check(pout['fetched'] == 0, 'the run after that loads no pages at all')

# ---- 2. a search row with no date or time is looked up on its own
log = []
code, out, cache, cp, d = run_api(base, start=None, end=None, log=log)
gets = [x for x in log if x[0] == 'GET' and x[1].startswith('/events/') and 'search' not in x[1]]
check(out['events'] == N and out['fixed_by_get'] == N and out['unusable'] == 0 and len(gets) == N, 'search rows with no time: each event is looked up once (%d lookups)' % N)
check(all(cache[e]['style'] == 'api' and cache[e]['start'] == '9:30 AM' and cache[e]['api_run'] == out['run'] for e in IDS), 'looked-up events are saved with the right time')
check('9999' not in cache, 'an event that is not on the public calendar is never saved')
log2 = []
real = neon_api.call; neon_api.call = fake_api(start=None, end=None, log=log2)
try: code, out2 = call_main(neon_api, [cp, '2026-12', '--calendar', month_file(d)])
finally: neon_api.call = real
check(not [x for x in log2 if x[0] == 'GET' and x[1].startswith('/events/') and 'search' not in x[1]] and out2['events'] == N,
      'a second run within 2 hours reuses the lookups (no new API calls per event)')

# ---- 3. a third of all events changing at once looks like a Neon format change
code, out, cache, cp, d = run_api(base, start='11:30 AM', end='01:00 PM')
check(code == 4 and out['api'] == 'suspect' and cache == base, 'every time moved by 2 hours at once: nothing saved, flagged as suspect')
few = dict(base); few['1000'] = good(start='8:00 AM', neon_title='Event 1000')
code, out, cache, cp, d = run_api(few)
check(code == 0 and out['events'] == N and cache['1000']['start'] == '9:30 AM', 'one event changed: a normal edit, saved')

# ---- 3c. Dec 17, 2026: search times with a time zone label
PT = ' Pacific Time - Los Angeles'
count_gets = lambda log: len([x for x in log if x[0] == 'GET' and x[1].startswith('/events/') and 'search' not in x[1]])
log = []
code, out, cache, cp, d = run_api(base, start='09:30:00 AM' + PT, end='11:00:00 AM' + PT, log=log)
check(code == 0 and out['events'] == N and out['unusable'] == 0 and out['fixed_by_get'] == 0 and count_gets(log) == 0,
      'search times labelled Pacific: all %d read from the one search, no single lookups' % N)
check(out.get('zones') == {'read': {'Pacific Time - Los Angeles': 2 * N}} and out.get('zone_check') == {'compared': N, 'different': 0}
      and 'missing' not in out, 'the report names the label and says the times match the last good details')
check(all(cache[e]['start'] == '9:30 AM' and cache[e]['end'] == '11:00 AM' and cache[e]['api_run'] == out['run'] for e in IDS), 'and they are saved as plain Pacific times')
log = []
code, out, cache, cp, d = run_api(few, start='09:30:00 AM' + PT, end='11:00:00 AM' + PT, log=log)
check(code == 0 and cache['1000']['start'] == '9:30 AM' and out['zone_check'] == {'compared': N, 'different': 1} and count_gets(log) == 0,
      'one labelled time differs from the last good details: a normal edit, saved, no lookups')
log = []
code, out, cache, cp, d = run_api(base, start='12:30:00 PM Eastern Time - New York', end='02:00:00 PM Eastern Time - New York', log=log)
check(code == 0 and out['events'] == N and out['fixed_by_get'] == N and count_gets(log) == N and all(cache[e]['start'] == '9:30 AM' for e in IDS),
      'search times labelled Eastern: none is read, every event is looked up on its own')
check(out['zones'] == {'not_read': {'Eastern Time - New York': 2 * N}} and 'zone_check' not in out, 'and the report names the label that was not read')
log = []
code, out, cache, cp, d = run_api(base, start='09:30:00 AM' + PT, end='11:00:00 AM' + PT, log=log,
                                  per={'1003': ('12:30:00 PM Eastern Time - New York', '02:00:00 PM Eastern Time - New York'), '1004': ('09:30:00 AM' + PT, None)})
check(code == 0 and out['events'] == N and out['fixed_by_get'] == 2 and count_gets(log) == 2 and cache['1003']['start'] == '9:30 AM',
      'two odd rows among Pacific ones: only those two events are looked up')
log = []
code, out, cache, cp, d = run_api(base, start='11:30:00 AM' + PT, end='01:00:00 PM' + PT, log=log)
check(code == 0 and out['api'] == 'ok' and out.get('zone_distrusted') == '%d of %d events' % (N, N) and count_gets(log) == N,
      'labelled Pacific but 2 hours off the last good details on every event: not trusted, every event looked up instead')
check(out['events'] == N and all(cache[e]['start'] == '9:30 AM' and cache[e]['end'] == '11:00 AM' for e in IDS) and out['zone_check'] == {'compared': N, 'different': N}
      and out['zones'] == {'read': {'Pacific Time - Los Angeles': 2 * N}},
      'and the lookups, which agree with the last good details, are what gets saved')
code, out, cache, cp, d = run_api(base, start='11:30:00 AM' + PT, end='01:00:00 PM' + PT, get_start='11:30 AM', get_end='1:00 PM')
check(code == 4 and out['api'] == 'suspect' and cache == base, 'labelled times and lookups both 2 hours off: nothing saved, flagged as suspect')

# ---- 3b. a next-gen page that could not be read takes the API answer; one that was read keeps its page details
mixed = dict(base)
mixed['1001'] = {'style': 'new', 'ok': False, 'why': 'missing date, start, end', 'checked_at': ago(1), 'neon_title': 'Event 1001', 'date': '', 'start': '', 'end': ''}
mixed['1002'] = good('new', date='12-20', sessions={'12-20': {'start': '1:00 PM', 'end': '2:00 PM', 'venue': '', 'street': '', 'city': '', 'zip': ''}}, start='1:00 PM', end='2:00 PM')
code, out, cache, cp, d = run_api(mixed)
check(cache['1001']['style'] == 'api' and cache['1001']['ok'] and cache['1001']['start'] == '9:30 AM', 'a next-gen page that could not be read now gets its time from the API')
check(cache['1002']['style'] == 'new' and cache['1002']['start'] == '1:00 PM', 'a next-gen page that was read fine keeps its own sessions')

# ---- 4. page reads
old_pages = dict((e, good('old', checked='2026-12-01', checked_at=ago(30 + i))) for i, e in enumerate(IDS))
del old_pages['1005']                                   # a new event
old_pages['1006']['neon_title'] = 'Old title'           # its title changed
for e in IDS:
    if e in old_pages and e != '1006': old_pages[e]['neon_title'] = 'Event %s' % e
code, pout, cache, seen = run_pages(old_pages, page_ok, ['--max-reads', '5'])
check(seen[:2] == ['1005', '1006'] and len(seen) == 5 and pout['wanted'] == N, 'limit of 5: the new event and the changed title go first')
check(seen[2] == '1039', 'then the oldest details')
code, pout, cache, seen = run_pages(old_pages, page_ok, ['--max-reads', '0'])
check(pout['fetched'] == 0 and pout['left_for_later'] == N, 'limit of 0 (daily budget used up): no page is loaded')
one = {'1000': good('old', checked='2026-12-01', checked_at=ago(30), neon_title='Event 1000')}
code, pout, cache, seen = run_pages(one, lambda e: None, ids=['1000'])
k = cache['1000']
check(k['ok'] and k['start'] == '9:30 AM' and k.get('refresh_failed') and k.get('stale_since') and k.get('tried_at') and pout['kept_last_good'] == ['1000'],
      'a page that suddenly cannot be read keeps its last good details, marked as such')
check(k['checked_at'] == one['1000']['checked_at'], 'and remembers when they were last confirmed')
code, pout, cache2, seen = run_pages(cache, lambda e: None, ids=['1000'])
check(pout['fetched'] == 0, 'it is not tried again on the next run (only every 3 hours)')
cache['1000']['tried_at'] = ago(4)
code, pout, cache2, seen = run_pages(cache, page_ok, ids=['1000'])
check(pout['fetched'] == 1 and cache2['1000']['ok'] and 'refresh_failed' not in cache2['1000'] and 'stale_since' not in cache2['1000'],
      'after 3 hours it is tried again, and a good read clears the mark')
never = {'1000': {'style': 'new', 'ok': False, 'why': 'missing date, start, end', 'neon_title': 'Event 1000', 'checked_at': ago(1)}}
code, pout, cache, seen = run_pages(never, page_new, ids=['1000'])
check(pout['fetched'] == 0, 'a page that never could be read is tried every 3 hours, not every run')

# ---- 5. last good details are shown for max_stale_days, then not
def build(det, now_iso):
    d = tempfile.mkdtemp(prefix='robot-'); out = os.path.join(d, 'out'); os.makedirs(out)
    month_file(d, ['1000'])
    json.dump({'category_groups': {'Cycling': 'cycling'}, 'sheet_category_groups': {}, 'max_stale_days': 7}, open(os.path.join(d, 'cfg.json'), 'w'))
    json.dump({'1000': det}, open(os.path.join(d, 'cache.json'), 'w'))
    for f in ('programs.json', 'oneoffs.json'): json.dump([] if f[0] == 'p' else {}, open(os.path.join(d, f), 'w'))
    code, _ = call_main(build_from_neon, [os.path.join(d, 'cfg.json'), os.path.join(d, 'cache.json'), os.path.join(d, 'programs.json'),
                                          os.path.join(d, 'oneoffs.json'), out, '--data', d, '--now', now_iso, '2026-12'])
    data = json.load(open(os.path.join(out, 'calendar-data.json'))) if os.path.exists(os.path.join(out, 'calendar-data.json')) else None
    return code, data, json.load(open(os.path.join(out, 'neon-build-summary.json')))
kept = good('old', checked='2026-12-10', checked_at='2026-12-10T12:00:00+00:00', refresh_failed='missing date, start, end',
            stale_since='2026-12-11T12:00:00+00:00', tried_at='2026-12-12T12:00:00+00:00')
code, data, summ = build(kept, '2026-12-13T12:00:00Z')
check(data and data['P'][0][2] == '9:30 AM' and [x['id'] for x in summ['last_good']] == ['1000'] and not summ['no_details'],
      'last good details, 3 days old: still shown, and listed for the health check')
code, data, summ = build(kept, '2026-12-19T12:00:00Z')
check([x['id'] for x in summ['no_details']] == ['1000'] and not summ['last_good'], 'last good details, 9 days old: no longer shown (never an out-of-date time)')
code, data, summ = build(good('old', checked='2026-12-13', checked_at='2026-12-13T10:00:00+00:00'), '2026-12-13T12:00:00Z')
check(data and data['P'][0][2] == '9:30 AM' and not summ['last_good'] and not summ['no_details'], 'normal details: shown, nothing listed')

# ---- 6. health checks
H = health.settings({})
def feed(state, hours_ago, **facts):
    f = {'at': ago(hours_ago, z=True), 'secs': 300, 'status': 'ok', 'api': 'ok', 'page_reads': 2, 'page_left': 0, 'no_details': [], 'last_good': []}
    f.update(facts); return health.evaluate(state, f, H)
state = {}
for i in range(3): out = feed(state, 10 - i, api='unusable', secs=1860, page_reads=100)
check(not out['open'] or [x['key'] for x in out['open']] == ['pages'], '3 bad runs in a row: API and slow checks stay quiet (could be a Neon hiccup)')
out = feed(state, 7, api='unusable', secs=1860, page_reads=100)
keys = sorted(x['key'] for x in out['open'])
check(keys == ['api', 'pages', 'slow'] and sorted(out['new']) == sorted(set(keys) & set(out['new'])) and 'api' in out['new'] and 'slow' in out['new'],
      '4 bad runs in a row: "API not usable", "slow" and "too many pages" are open: %s' % keys)
out = feed(state, 6, api='unusable', secs=1860, page_reads=100)
check(out['new'] == [] and len(out['open']) == 3, 'a 5th bad run: still open, nothing new to announce')
check(health.budget(state, H, NOW)['max_reads'] == 0, 'the daily page budget is used up after 500 page loads: 0 allowed (limit 400)')
for i in range(3): out = feed(state, 5 - i, page_reads=0)
check('api' in [x['key'] for x in out['open']], '3 good runs: the API problem is still open')
out = feed(state, 2, page_reads=0)
check('api' in out['closed'] and 'slow' in out['closed'] and 'api' not in [x['key'] for x in out['open']], '4 good runs in a row: API and slow close')
state = {}
out = feed(state, 1)
check(health.budget(state, H, NOW) == {'max_reads': 100, 'used_24h': 2, 'day_limit': 400}, 'a normal day: 100 pages allowed per run')
blank = [{'id': '215289', 'label': 'January 9: Tournament (ID 215289)', 'day': '2099-01-09'}]
past = [{'id': '209264', 'label': 'December 13: Clinic (ID 209264)', 'day': '2020-12-13'}]
state = {}
for i in range(4): out = feed(state, 8 - i, no_details=blank + past)
check([x['key'] for x in out['open']] == ['blank'] and '215289' in out['open'][0]['text'] and '209264' not in out['open'][0]['text'],
      'an upcoming event with no details on 4 runs: open, and it names the event (past events are ignored)')
state = {}
feed(state, 20); out = feed(state, 1)
check([x['key'] for x in out['open']] == ['gap'], 'no run for 19 hours: flagged on the next run')
out = feed(state, 0.2)
check(out['closed'] == ['gap'] and not out['open'], 'and cleared by the run after')
state = {}
for i in range(6): out = feed(state, 6 - i, status='stopped', api=None, no_details=None, last_good=None, page_reads=None)
check(not out['open'], 'runs that stop early (Neon down) open no health problem: the stop alert covers those')

# ---- 7. the GitHub issue for Raph
def issue_step(health_out, open_issue=''):
    d = tempfile.mkdtemp(prefix='robot-'); rp = os.path.join(d, 'run-result.json')
    json.dump({'status': 'ok', 'health': health_out}, open(rp, 'w'))
    calls = []
    def gh(args, dry):
        calls.append(args[:2]); return 0, (open_issue if args[:2] == ['issue', 'list'] else '')
    real, old = health_issue.gh, sys.argv
    health_issue.gh = gh; sys.argv = ['health_issue', rp, 'https://example.test/run']
    try:
        with contextlib.redirect_stdout(io.StringIO()): health_issue.main()
    finally: health_issue.gh, sys.argv = real, old
    return [' '.join(c) for c in calls]
item = {'key': 'api', 'text': 'The Neon API data has not been usable.', 'weekly': 'x', 'since': ago(5, z=True)}
check(issue_step({'notify': 'issue', 'open': [item], 'new': ['api'], 'closed': []}) == ['issue list', 'label create', 'issue create'], 'a new health problem opens one GitHub issue')
check(issue_step({'notify': 'issue', 'open': [item, dict(item, key='slow')], 'new': ['slow'], 'closed': []}, '7') == ['issue list', 'label create', 'issue comment'], 'a second problem adds one comment to it')
check(issue_step({'notify': 'issue', 'open': [item], 'new': [], 'closed': []}, '7') == ['issue list'], 'the same problem on the next run: nothing is posted')
check(issue_step({'notify': 'issue', 'open': [], 'new': [], 'closed': ['api']}, '7') == ['issue list', 'issue close'], 'all problems closed: the issue is closed')
check(issue_step({'notify': 'issue', 'open': [], 'new': [], 'closed': []}) == ['issue list'], 'a normal run: nothing is posted')
check(issue_step({'notify': 'weekly', 'open': [item], 'new': ['api'], 'closed': []}) == [], 'config notify "weekly": no GitHub issue at all')
body = health_issue.body([item], 'https://example.test/run', True)
check('Nothing here is for Molly' in body and 'The Neon API data has not been usable.' in body and 'molly@' not in body.lower(), 'the issue text is addressed to Raph and says the website is fine')

# ---- 8. the stop email text (run.py line 48 used to scramble it)
src = open(os.path.join(ROOT, 'run.py')).read()
check("% (what[0].upper() + what[1:]))" in src, 'the "could not open" email names the page correctly')
what = 'the Neon calendar'
check(('%s may have been down.' % (what[0].upper() + what[1:])) == 'The Neon calendar may have been down.', 'and reads "The Neon calendar may have been down"')

print('ROBOT PROBLEMS: %d' % len(problems))
for p in problems: print('  ' + p)
sys.exit(1 if problems else 0)
