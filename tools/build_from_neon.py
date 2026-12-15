#!/usr/bin/env python3
"""Build calendar-data.json from Neon, with the event sheet as an override list only.

Usage: python3 -I tools/build_from_neon.py CONFIG.json CACHE.json PROGRAMS.json ONEOFFS.json OUT_DIR YYYY-MM [YYYY-MM ...]
  (the Neon month files neon-YYYY-MM.json must be in OUT_DIR/../data or given with --data DIR)

Where each field comes from (Dec 2026, Raph: "staff only ever edit Neon"):
  date, Canceled, Closed     Neon public calendar (title formats from SOP 4)
  start and end time         a one-day time in the Neon title (SOP 4), else the Neon event page, else the sheet
  sport group                the Neon Category, mapped in config.json (unknown -> Clinics and Special Events)
  street, city, ZIP          the Neon event page, else the sheet
  place name                 the Neon event page if it has one, else the sheet when its street matches Neon's
  online                     Neon Category in config "online_categories", "virtual" in the title, or the sheet
  who can come               config "who_source": "sheet" (known programs; new ones get no label) or "neon"
  hide                       sheet "Show on public calendar?" = No
A Neon event that is not on the sheet is shown with Neon's own details. The update does not pause.
Stops (exit 1) if more than config "max_unreadable_share" of sessions cannot be read from Neon.
Details that could not be confirmed with Neon for more than config "max_stale_days" (default 7) are not
used: the event then shows "See the event page" instead of a time that may be out of date.
Writes OUT_DIR/neon-build-summary.json (which events have no details or are on their last good details).
Never stores or shows a link (Zoom links are only for people who registered).
"""
import datetime, json, os, re, sys

MONTHS = ['January','February','March','April','May','June','July','August','September','October','November','December']
LINK = re.compile(r'https?://|www\.|zoom\.us', re.I)

NOW = datetime.datetime.now(datetime.timezone.utc)

def args():
    a = sys.argv[1:]
    data_dir = None
    if '--now' in a:  # tests only: pretend it is this time (ISO, UTC)
        global NOW
        i = a.index('--now'); NOW = datetime.datetime.fromisoformat(a[i + 1].replace('Z', '+00:00')); del a[i:i + 2]
    if '--data' in a:
        i = a.index('--data'); data_dir = a[i + 1]; del a[i:i + 2]
    return a[0], a[1], a[2], a[3], a[4], [tuple(int(v) for v in x.split('-')) for x in a[5:]], data_dir

def mins(t):
    m = re.match(r'(\d{1,2}):(\d{2}) ([AP]M)$', t or '')
    if not m: return None
    return (int(m.group(1)) % 12 + (12 if m.group(3) == 'PM' else 0)) * 60 + int(m.group(2))

def fix_time(t, fallback=None):
    t = (t or '').strip()
    if not t or t == '?': return ''
    m = re.match(r'^(\d{1,2})[:L](\d{2})\s*([AP]M)$', t, re.I)
    if m: return '%d:%s %s' % (int(m.group(1)), m.group(2), m.group(3).upper())
    m = re.match(r'^(\d{1,2}):(\d{2})$', t)
    if m and fallback: return '%d:%s %s' % (int(m.group(1)), m.group(2), fallback)
    return ''

def title_flags(raw):
    """Same rules as the builder (SOP 4): CLOSED, Canceled!, and a one-day time at the end."""
    t, flag, ostart, oend = raw, 0, '', ''
    if re.search(r'\*\*\s*CLOSED\s*\*\*', t):
        flag = 1; t = re.sub(r'\*\*\s*CLOSED\s*\*\*\s*', '', t)
    m = re.match(r'^(Cancell?ed\s*Today\s*[-!]?\s*|Cancell?ed!\s*|Cancell?ed\s*\([^)]*\):\s*)', t)
    if m: flag = 2; t = t[m.end():]
    m = re.search(r'\s*-\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*-\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?!?$', t, re.I)
    if m:
        sh, sm, eh, em = int(m.group(1)), m.group(2) or '00', int(m.group(4)), m.group(5) or '00'
        ss, es = (m.group(3) or '').upper(), (m.group(6) or '').upper()
        if not (1 <= sh <= 12 and 1 <= eh <= 12 and int(sm) < 60 and int(em) < 60):
            raise ValueError('Cannot read the one-day time in the Neon title %r' % raw)
        mm = lambda h, mi, suf: (h % 12 + (12 if suf == 'PM' else 0)) * 60 + int(mi)
        other = lambda suf: 'AM' if suf == 'PM' else 'PM'
        if not ss and not es: ss = es = 'PM'
        elif not ss: ss = es if mm(sh, sm, es) < mm(eh, em, es) else other(es)
        elif not es: es = ss if mm(eh, em, ss) > mm(sh, sm, ss) else other(ss)
        if mm(eh, em, es) <= mm(sh, sm, ss):
            raise ValueError('One-day time ends before it starts in the Neon title %r' % raw)
        ostart, oend = '%d:%s %s' % (sh, sm, ss), '%d:%s %s' % (eh, em, es)
        t = t[:m.start()]
    return t.strip(), flag, ostart, oend

def confirmed_at(det):
    """When these details were last read from Neon and found good (UTC). None if unknown."""
    v = det.get('api_run') if det.get('style') == 'api' else (det.get('checked_at') or det.get('checked'))
    try: at = datetime.datetime.fromisoformat((v or '').replace('Z', '+00:00'))
    except ValueError: return None
    return at if at.tzinfo else at.replace(tzinfo=datetime.timezone.utc)

def norm_street(s):
    s = re.sub(r'[^a-z0-9 ]', '', (s or '').lower())
    s = re.sub(r'\b(street|st)\b', 'st', s); s = re.sub(r'\b(avenue|ave)\b', 'ave', s)
    s = re.sub(r'\b(road|rd)\b', 'rd', s); s = re.sub(r'\b(boulevard|blvd)\b', 'blvd', s)
    s = re.sub(r'\b(drive|dr)\b', 'dr', s)
    return ' '.join(s.split())

def main():
    cfg_path, cache_path, prog_path, oneoff_path, out_dir, ym, data_dir = args()
    cfg = json.load(open(cfg_path)); cache = json.load(open(cache_path))
    programs = json.load(open(prog_path)); oneoffs = json.load(open(oneoff_path))
    data_dir = data_dir or os.path.join(out_dir, 'data')
    by_name = dict((r[0], r) for r in programs)
    aliases = cfg.get('title_aliases', {})
    catmap = cfg['category_groups']; online_cats = set(cfg.get('online_categories', []))
    who_source = cfg.get('who_source', 'sheet')
    report = {k: [] for k in ('LEFT OFF', 'NEW IN NEON (not on the sheet)', 'NEON DIFFERS FROM THE SHEET',
                              'CATEGORY NOT IN THE MAP', 'COULD NOT READ FROM NEON', 'USING LAST GOOD DETAILS', 'DATE MISMATCH', 'CANCELED', 'CLOSED',
                              'ONE-DAY TIME FROM THE TITLE')}
    max_stale = float(cfg.get('max_stale_days', 7))
    summary = {'no_details': [], 'last_good': []}  # for the robot health checks (run.py, tools/health.py)
    P, P_index, M_out = [], {}, []
    total = unreadable = 0
    def entry(row):
        key = tuple(row)
        if key not in P_index: P_index[key] = len(P); P.append(row)
        return P_index[key]

    for (y, m) in ym:
        mon = MONTHS[m - 1]
        neon = json.load(open(os.path.join(data_dir, 'neon-%04d-%02d.json' % (y, m))))
        S = []
        for tok in neon['sessions'].split():
            d, ti, eid = tok.split(':'); day, raw = int(d), neon['titles'][int(ti)]
            total += 1
            try:
                t, flag, ostart, oend = title_flags(raw)
            except ValueError as ex:
                raise SystemExit('%s (%s %d). Fix the title in Neon using the SOP 4 formats.' % (ex, mon, day))
            wd = datetime.date(y, m, day).strftime('%A')
            if t in ('Open Gym', 'Open Gym-'):
                name = 'Open Gym (%s)' % wd
            else:
                t2 = t[:-1].strip() if t.endswith('-') else t
                name = aliases.get(t2, aliases.get(t2 + '!', t2))
            row = by_name.get(name)
            label = '%s %d: %s (ID %s)' % (mon, day, re.sub(r'\s*\((Wednesday|Thursday)\)$', '', name), eid)
            if row and row[9].strip().lower() != 'yes':
                report['LEFT OFF'].append(label + ', sheet says not on the public calendar'); continue
            det = dict(cache.get(eid) or {})
            ok = bool(det.get('ok'))
            if ok and det.get('style') == 'new':
                # one Neon Events app event can hold several sessions: use this day's
                sess = (det.get('sessions') or {}).get('%02d-%02d' % (m, day))
                if sess:
                    det.update(dict((k, v) for k, v in sess.items() if v or k != 'venue'))
                    det['date'] = '%04d-%02d-%02d' % (y, m, day)
                else:
                    ok = False; det['why'] = 'this day is not on its Neon event page'
            iso_day = '%04d-%02d-%02d' % (y, m, day)
            at = confirmed_at(det) if ok else None
            days = (NOW - at).total_seconds() / 86400 if at else None
            if ok and days is not None and days > max_stale:
                # Too old to trust, whatever the reason: never show a time that may be out of date.
                ok = False; det['why'] = 'its details could not be confirmed with Neon for more than %g days' % max_stale
            elif ok and det.get('refresh_failed'):
                # Neon could not be re-read for this event, so these are its last good details.
                if days is None:
                    ok = False; det['why'] = 'its details could not be confirmed with Neon'
                else:
                    report['USING LAST GOOD DETAILS'].append('%s: Neon could not be re-read (%s). Showing the details last confirmed %s.'
                                                             % (label, det['refresh_failed'], at.strftime('%b %d')))
                    summary['last_good'].append({'id': eid, 'label': label, 'day': iso_day})
            if not ok:
                unreadable += 1
                det = {'why': det.get('why')}
                report['COULD NOT READ FROM NEON'].append('%s, %s' % (label, det.get('why') or 'not read yet'))
                summary['no_details'].append({'id': eid, 'label': label, 'day': iso_day})
            elif det.get('date') and not (det['date'] <= '%04d-%02d-%02d' % (y, m, day) <= (det.get('end_date') or det['date'])):
                report['DATE MISMATCH'].append('%s: calendar day vs event page %s' % (label, det['date']))
            # sheet values (override list and fallback)
            s_start = s_end = s_venue = s_street = s_city = s_cat = ''; s_online = False; s_who = ''
            if row:
                _, st, en, venue, street, city, mode, cat, who, show, note = row
                if name == 'Monthly Community Goalball Practice at Cal':
                    s_start, s_end = fix_time(st, 'AM'), fix_time(en, 'PM')
                else:
                    s_start, s_end = fix_time(st), fix_time(en)
                s_venue = '' if venue.strip() in ('?', 'Zoom') else venue.strip()
                s_venue = s_venue or cfg.get('venue_fill', {}).get(name, '')
                s_street = '' if street.strip() == '?' else street.strip()
                s_city = '' if city.strip() == '?' else city.strip()
                s_online = mode.strip().lower() == 'online'; s_cat = cat
                if 'spectator' in (note or '').lower(): s_who = 's'
                elif who.strip().lower() == 'members only': s_who = 'm'
                elif who.strip().lower() == 'anyone': s_who = 'a'
            elif name in oneoffs:
                o = oneoffs[name]
                s_start, s_end, s_venue, s_street, s_city, s_who = o[1], o[2], o[3], o[4], o[5], o[6]
            # times: title > Neon > sheet
            n_start, n_end = (det.get('start', ''), det.get('end', '')) if ok else ('', '')
            start, end = (ostart, oend) if ostart else (n_start or s_start, n_end or s_end)
            if ostart: report['ONE-DAY TIME FROM THE TITLE'].append('%s: %s to %s' % (label, ostart, oend))
            # group: Neon Category > sheet category > Clinics and Special Events
            ncat = det.get('category', '') if ok else ''
            if ncat and ncat not in catmap:
                report['CATEGORY NOT IN THE MAP'].append('%s: "%s", shown under Clinics and Special Events' % (label, ncat))
            group = catmap.get(ncat) or cfg['sheet_category_groups'].get(s_cat) or (o[0] if (not row and name in oneoffs) else '') or 'events'
            # online
            online = (ncat in online_cats) or bool(re.search(r'virtual', raw, re.I)) or s_online or bool(det.get('virtual'))
            # place
            n_street = det.get('street', '') if ok else ''; n_city = det.get('city', '') if ok else ''
            n_zip = det.get('zip', '') if ok else ''; n_venue = det.get('venue', '') if ok else ''
            # sheet place, formatted like the Nov 2026 builder
            has_city = bool(s_city) and s_city.lower() in s_street.lower()
            s_place = ', '.join(x for x in [s_venue, s_street, '' if has_city else s_city] if x)
            s_addr = '' if not s_street else (s_street if has_city else s_street.rstrip('.') + ', ' + s_city + ', CA')
            if row is None and name in oneoffs and len(oneoffs[name]) > 7: s_addr = oneoffs[name][7]
            house = lambda x: (re.match(r'\s*(\d+)', x or '') or [None, None])[1]
            same = bool(n_street) and house(n_street) is not None and house(n_street) == house(s_street)
            if online:
                place, addr = 'Online', ''
            elif n_street and not same:
                # Neon has a street the sheet does not: Neon wins
                place = ', '.join(x for x in [n_venue, n_street, n_city] if x)
                addr = ', '.join(x for x in [n_street, n_city] if x) + ', CA' + (' ' + n_zip if n_zip else '')
                if s_street:
                    report['NEON DIFFERS FROM THE SHEET'].append('%s: place "%s" (sheet: "%s")' % (label, place, s_place))
            elif s_street or s_venue:
                # same street as the sheet, or Neon has no address: keep the sheet's place name and wording
                place, addr = s_place, s_addr
            else:
                place, addr = ', '.join(x for x in [n_venue, n_city] if x), ''
            if len(addr) > 0 and addr.startswith(', '): addr = ''
            if row and ok and not ostart and n_start and s_start and (n_start, n_end) != (s_start, s_end):
                report['NEON DIFFERS FROM THE SHEET'].append('%s: time %s to %s (sheet: %s to %s)' % (label, n_start, n_end, s_start, s_end))
            if not row:
                report['NEW IN NEON (not on the sheet)'].append('%s: %s, %s' % (label, ('%s to %s' % (start, end)) if start else 'no time', place or 'no place'))
            # who can come
            if who_source == 'neon':
                who = det.get('who', '') if ok else ''
            else:
                who = s_who if (row or name in oneoffs) else ''
            display = re.sub(r'\s*\((Wednesday|Thursday)\)$', '', name)
            for v in (display, place, addr):
                if LINK.search(v): raise SystemExit('A link ended up in the calendar text for %s. Links are never shown.' % label)
            if flag: report['CLOSED' if flag == 1 else 'CANCELED'].append(label)
            pi = entry([display, group, start, end, place, addr, 1 if online else 0, who])
            S.append([day, pi, int(eid), flag, '', ''])
        M_out.append({'y': y, 'm': m - 1, 'n': mon, 's': S})

    share = (unreadable / total) if total else 1
    lines = ['Neon build: %s' % ', '.join('%s %d' % (M['n'], M['y']) for M in M_out),
             'Sessions: ' + ', '.join('%s %d' % (M['n'], len(M['s'])) for M in M_out),
             'Read from Neon: %d of %d (%d%% could not be read)' % (total - unreadable, total, round(share * 100)), '']
    for k, v in report.items():
        lines += [k] + (['  ' + x for x in v] or ['  none']) + ['']
    open(os.path.join(out_dir, 'neon-build-report.txt'), 'w').write('\n'.join(lines) + '\n')
    summary.update(total=total, unreadable=unreadable)
    json.dump(summary, open(os.path.join(out_dir, 'neon-build-summary.json'), 'w'), indent=1)
    print('\n'.join(lines))
    if share > cfg.get('max_unreadable_share', 0.2):
        raise SystemExit('UNREADABLE: %d of %d sessions (%d%%) could not be read from Neon. That usually means Neon changed its event pages.'
                         % (unreadable, total, round(share * 100)))
    json.dump({'P': P, 'M': M_out}, open(os.path.join(out_dir, 'calendar-data.json'), 'w', encoding='ascii'),
              separators=(',', ':'), sort_keys=True)

if __name__ == '__main__':
    main()
