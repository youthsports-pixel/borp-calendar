#!/usr/bin/env python3
"""Build the BORP calendar (demo page + WordPress snippet + report) for one month.

Inputs: template (Nov 10 demo), programs.json (Events tab of Molly's sheet),
neon-YYYY-MM.json (public Neon calendar sessions), oneoffs.json.
Usage: build_multi.py TEMPLATE DATA_DIR OUT_DIR YYYY MM[,MM] "Built date"
   or: build_multi.py TEMPLATE DATA_DIR OUT_DIR - YYYY-MM[,YYYY-MM] "Built date"   (months across a new year)
Dec 2026 change: months can cross a year, and the data also goes to OUT_DIR/calendar-data.json
for the loader version of the calendar (the page loads the data instead of holding it).
"""
import json, re, sys, calendar, datetime

tpl_path, data_dir, out_dir, built = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[6]
if sys.argv[4] == '-':
    YM = [tuple(int(v) for v in x.split('-')) for x in sys.argv[5].split(',')]
else:
    YM = [(int(sys.argv[4]), int(x)) for x in sys.argv[5].split(',')]
months = [m for _, m in YM]
YEAR_OF = dict((m, y) for y, m in YM)
if len(YEAR_OF) != len(YM): raise SystemExit('The same month twice in different years is not supported')
year = YM[0][0]
MONTHS = ['January','February','March','April','May','June','July','August','September','October','November','December']
month = months[0]
mon_name = MONTHS[month-1]
names = ' and '.join(MONTHS[m-1] for m in months)
tag = ('%04d-' % year + '-'.join('%02d' % m for m in months)) if len(set(YEAR_OF.values())) == 1 else '-'.join('%04d-%02d' % ym for ym in YM)
years_label = '%d' % year if len(set(YEAR_OF.values())) == 1 else '%d-%d' % (YM[0][0], YM[-1][0])

tpl = open(tpl_path, encoding='utf-8').read()
programs = json.load(open(data_dir + '/programs.json'))
neon_by = {m: json.load(open(data_dir + '/neon-%04d-%02d.json' % (YEAR_OF[m], m))) for m in months}
oneoffs = json.load(open(data_dir + '/oneoffs.json'))
report = []
# What to do with a Neon title that has no sheet row and is not in oneoffs.json (Dec 2026).
# stop (default): the build stops, the site keeps the last good version.
# leave_off: build without it and list it. details_only: show it with no time or place, Details link only.
import os
UNKNOWN = os.environ.get('BORP_UNKNOWN', 'stop')
if UNKNOWN not in ('stop', 'leave_off', 'details_only'): raise SystemExit('BORP_UNKNOWN must be stop, leave_off or details_only')
unknown = []

CATMAP = {'Adult Wheelchair Basketball':'wcbb','Youth Wheelchair Basketball':'wcbb','Goalball':'goalball','Power Soccer':'powersoccer',
          'Wheelchair Rugby':'rugby','Pickleball':'pickleball','Rock Climbing':'climbing','In-Person Fitness':'fitness','Cycling':'cycling',
          'Miscellaneous':'events','Virtual Fitness':'virtual','Special Events':'events'}

# Neon title (cleaned) -> sheet event name
ALIAS = {
 'Sit Fit. VIRTUAL Class':'Sit Fit',
 'Tai Chi and Internal Chinese Martial Arts Practice. VIRTUAL Class':'Tai Chi and Internal Chinese Martial Arts Practice',
 'Staying Driven with Steph: An Adaptive Functional Fitness Class-Virtual':'Staying Driven with Steph: An Adaptive Functional Fitness Class',
 'Chair Yoga-Virtual':'Chair Yoga',
 'Move to the Beats! VIRTUAL Class':'Move to the Beats!',
 'Adapt & Strengthen with Nikki-virtual class':'Adapt & Strengthen with Nikki',
 'Adaptive Pickleball Thursdays at Ocean View!':'Adaptive Pickleball Thursdays at Ocean View',
 'Adaptive Pickleball Saturdays at Ocean View!':'Adaptive Pickleball Saturdays at Ocean View',
 # Dec 2026 (Raph): Neon copied the event and kept "(Copied)" in the title. Remove once the title is fixed in Neon.
 'BORP 50 Years of Power, Play, and Progress: Free Community Screening(Copied)':'BORP 50 Years of Power, Play, and Progress: Free Community Screening',
}

VENUE_FILL = {'Youth Varsity Wheelchair Basketball Practice: Santa Rosa': 'Santa Rosa Bible Church'}

def fix_time(t, fallback_pm=None):
    """Return a clean 'H:MM AM' string, or '' if unknown. Records cleanups."""
    raw = t
    t = (t or '').strip()
    if not t or t == '?':
        return ''
    m = re.match(r'^(\d{1,2})[:L](\d{2})\s*([AP]M)$', t, re.I)
    if m:
        out = '%d:%s %s' % (int(m.group(1)), m.group(2), m.group(3).upper())
        return out
    m = re.match(r'^(\d{1,2}):(\d{2})$', t)
    if m and fallback_pm:
        return '%d:%s %s' % (int(m.group(1)), m.group(2), fallback_pm)
    raise SystemExit('Cannot read time: %r' % raw)

P = []      # program rows used by the page
P_index = {}
by_name = {}
for r in programs:
    name, start, end, venue, street, city, mode, cat, who, show, note = r
    by_name[name] = r

def program_entry(name):
    """Build (and cache) the page entry for a sheet row."""
    if name in P_index:
        return P_index[name]
    r = by_name[name]
    _, start, end, venue, street, city, mode, cat, who, show, note = r
    online = 1 if mode.strip().lower() == 'online' else 0
    if name == 'Monthly Community Goalball Practice at Cal':
        s, e = fix_time(start, 'AM'), fix_time(end, 'PM')
        report.append('CLEANUP  %s: sheet times "%s" and "%s" read as %s to %s' % (name, start, end, s, e))
    else:
        s, e = fix_time(start), fix_time(end)
        if e and end.strip() != e:
            report.append('CLEANUP  %s: sheet end "%s" read as %s' % (name, end, e))
    venue = '' if venue.strip() in ('?', 'Zoom') else venue.strip()
    if not venue and name in VENUE_FILL:
        venue = VENUE_FILL[name]
        report.append('FILLED   %s: venue "%s" (sheet has "?"; Raph decided Nov 19, matches the Neon fix)' % (name, venue))
    street = street.strip()
    street = '' if street == '?' else street
    city = '' if city.strip() == '?' else city.strip()
    if online:
        place, addr = 'Online', ''
    else:
        has_city = bool(city) and (city.lower() in street.lower())
        full_street = street if has_city else ', '.join([x for x in [street, city] if x])
        place = ', '.join([x for x in [venue, full_street] if x])
        addr = ''
        if street:
            addr = street if has_city else street.rstrip('.') + ', ' + city + ', CA'
        if not venue:
            report.append('MISSING  %s: no venue name in the sheet (showing the street address only)' % name)
    w = ''
    if 'spectator' in (note or '').lower():
        w = 's'
    elif who.strip().lower() == 'members only':
        w = 'm'
    elif who.strip().lower() == 'anyone':
        w = 'a'
    display = re.sub(r'\s*\((Wednesday|Thursday)\)$', '', name)
    P.append([display, CATMAP[cat], s, e, place, addr, online, w])
    P_index[name] = len(P) - 1
    return P_index[name]

def oneoff_entry(name):
    key = 'oneoff:' + name
    if key in P_index:
        return P_index[key]
    cat, s, e, venue, street, city, w = oneoffs[name][:7]
    place = ', '.join([x for x in [venue, street, city] if x])
    addr = (street + ', ' + city + ', CA') if street else ''
    if len(oneoffs[name]) > 7:  # optional 8th field (Dec 2026): what "Get directions" searches for, when it is not a street address
        addr = oneoffs[name][7]
    P.append([name, cat, s, e, place, addr, 0, w])
    P_index[key] = len(P) - 1
    return P_index[key]

S_by = {}
dropped = []
def parse_month(month):
    global mon_name
    mon_name = MONTHS[month-1]
    neon = neon_by[month]
    S = []
    titles = neon['titles']
    for tok in neon['sessions'].split():
        d, ti, eid = tok.split(':')
        day, raw, eid = int(d), titles[int(ti)], int(eid)
        flag = 0
        t = raw
        if re.search(r'\*\*\s*CLOSED\s*\*\*', t):
            flag = 1
            t = re.sub(r'\*\*\s*CLOSED\s*\*\*\s*', '', t)
        m = re.match(r'^(Cancell?ed\s*Today\s*[-!]?\s*|Cancell?ed!\s*|Cancell?ed\s*\([^)]*\):\s*)', t)
        if m:
            flag = 2
            t = t[m.end():]
        ostart = oend = ''
        # One-day time at the end of a title: " - 6:30-8" (both PM, the old rule),
        # or with am/pm on either side: " - 9-10am", " - 11am-1pm", " - 10-12pm".
        m = re.search(r'\s*-\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*-\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?!?$', t, re.I)
        if m:
            sh, sm, eh, em = int(m.group(1)), m.group(2) or '00', int(m.group(4)), m.group(5) or '00'
            ss, es = (m.group(3) or '').upper(), (m.group(6) or '').upper()
            if not (1 <= sh <= 12 and 1 <= eh <= 12 and int(sm) < 60 and int(em) < 60):
                raise SystemExit('Cannot read the one-day time in the Neon title %r (%s %d)' % (raw, mon_name, day))
            def _mins(h, mi, suf):
                return (h % 12 + (12 if suf == 'PM' else 0)) * 60 + int(mi)
            def _other(suf):
                return 'AM' if suf == 'PM' else 'PM'
            if not ss and not es:
                ss = es = 'PM'
            elif not ss:
                ss = es if _mins(sh, sm, es) < _mins(eh, em, es) else _other(es)
            elif not es:
                es = ss if _mins(eh, em, ss) > _mins(sh, sm, ss) else _other(ss)
            if _mins(eh, em, es) <= _mins(sh, sm, ss):
                raise SystemExit('One-day time ends before it starts in the Neon title %r (%s %d)' % (raw, mon_name, day))
            ostart = '%d:%s %s' % (sh, sm, ss)
            oend = '%d:%s %s' % (eh, em, es)
            t = t[:m.start()]
            report.append('OVERRIDE %s %d: time %s to %s taken from the Neon title "%s"' % (mon_name, day, ostart, oend, raw))
        t = t.strip()
        wd = datetime.date(YEAR_OF[month], month, day).strftime('%A')
        if t in ('Open Gym', 'Open Gym-'):
            if wd not in ('Wednesday', 'Thursday'):
                raise SystemExit('Open Gym on a %s (%s %d)' % (wd, mon_name, day))
            name = 'Open Gym (%s)' % wd
        else:
            t2 = t[:-1].strip() if t.endswith('-') else t
            name = ALIAS.get(t2, ALIAS.get(t2 + '!', t2))
        if name in by_name:
            if by_name[name][9].strip().lower() != 'yes':
                dropped.append('%s %d: %s (sheet says not on the public calendar)' % (mon_name, day, name))
                continue
            pi = program_entry(name)
        elif name in oneoffs:
            pi = oneoff_entry(name)
            report.append('NO SHEET ROW %s %d: %s (ID %d). Shown from Neon only; Molly has not confirmed it' % (mon_name, day, name, eid))
        elif UNKNOWN == 'leave_off':
            dropped.append('%s %d: %s (ID %d) NOT ON THE SHEET. Left off until it has a sheet row' % (mon_name, day, t, eid))
            unknown.append('%s %d: %s (ID %d)' % (mon_name, day, raw, eid))
            continue
        elif UNKNOWN == 'details_only':
            oneoffs[name] = ['events', '', '', '', '', '', '']
            pi = oneoff_entry(name)
            unknown.append('%s %d: %s (ID %d)' % (mon_name, day, raw, eid))
            report.append('NO SHEET ROW %s %d: %s (ID %d). Not on the sheet: shown with no time or place, Details link only' % (mon_name, day, name, eid))
        else:
            raise SystemExit('No match for Neon title %r (%s %d)' % (raw, mon_name, day))
        if flag:
            report.append('%s %s %d: %s' % ('CLOSED  ' if flag == 1 else 'CANCELED', mon_name, day, P[pi][0]))
        S.append([day, pi, eid, flag, ostart, oend])
    S_by[month] = S

for _m in months:
    parse_month(_m)

# ---------- JS generation (no ampersand, no backslash, ASCII only) ----------
def js_str(s):
    if '"' in s or '\\' in s:
        raise SystemExit('Unsafe string: %r' % s)
    s.encode('ascii')
    parts = s.split('&')
    return '+AMP+'.join('"%s"' % p for p in parts)

p_lines = ['    [%s,"%s","%s","%s",%s,%s,%d,"%s"]' % (js_str(p[0]), p[1], p[2], p[3], js_str(p[4]), js_str(p[5]), p[6], p[7]) for p in P]
def s_block(S):
    items = ['[%d,%d,%d,%d,"%s","%s"]' % tuple(x) for x in S]
    return ',\n'.join('      ' + ','.join(items[i:i+6]) for i in range(0, len(items), 6))
m_lines = ['    {y:%d,m:%d,n:"%s",s:[\n%s\n    ]}' % (YEAR_OF[m], m-1, MONTHS[m-1], s_block(S_by[m])) for m in months]
data_js = (
"  /* Programs: name, group, start, end, where, address for directions, online (1 or 0), who can come (m members, a anyone, s spectator event) */\n"
"  var P=[\n" + ',\n'.join(p_lines) + "\n  ];\n"
"  /* Months. Each session: day, program, Neon event ID, status (0 on, 1 closed, 2 canceled), one-day start, one-day end */\n"
"  var MONTHS=[\n" + ',\n'.join(m_lines) + "\n  ];\n"
"  function setMonth(i){\n"
"    MI=i; var M=MONTHS[i]; YEAR=M.y; MONTH=M.m; MON=M.n;\n"
"    EVENTS=M.s.map(function(s){var p=P[s[1]];return {day:s[0],name:p[0],id:s[2],cat:p[1],start:s[4]||p[2],end:s[5]||p[3],place:p[4],addr:p[5],online:p[6]===1,who:p[7],closed:s[3]===1,canceled:s[3]===2};});\n"
"    EVENTS.sort(function(a,b){return a.day-b.day||mins(a.start)-mins(b.start);});\n"
"    TODAY=(now.getFullYear()===YEAR?(now.getMonth()===MONTH?now.getDate():null):null);\n"
"    OVER=(now.getFullYear()*12+now.getMonth())>(YEAR*12+MONTH);\n"
"    DAYS=new Date(YEAR,MONTH+1,0).getDate(); FIRST=new Date(YEAR,MONTH,1).getDay();\n"
"  }\n"
)

def sub_once(text, old, new):
    if text.count(old) != 1:
        raise SystemExit('Expected exactly one match for: %r (found %d)' % (old[:60], text.count(old)))
    return text.replace(old, new)

out = tpl
# 1. header comment
a = out.index('<!-- ====='); b = out.index('-->', a) + 3
out = out[:a] + ('<!-- BORP programs calendar: %s %s. DRAFT for review, built %s.\n'
  '  Paste this whole block into an Elementor HTML widget (or a Custom HTML block).\n'
  '  Data: event list confirmed by Molly (Google Sheet) plus dates from the public Neon calendar.\n'
  '  No API key, no outside scripts, nothing is sent anywhere.\n'
  '  The script has no ampersand or backslash characters on purpose. Do not edit it by hand in WordPress. -->' % (names, years_label, built)) + out[b:]
# 2. note + title
a = out.index('<p class="bc-note">'); b = out.index('</p>', a) + 4
out = out[:a] + out[b:]  # yellow "Draft, not confirmed yet" note removed (Raph, Nov 23); the build date stays in the HTML comment
# 3. month
out = sub_once(out, "var YEAR=2026, MONTH=10; /* JS months start at 0, so 10 = November */", "var YEAR, MONTH, MON, EVENTS, TODAY, OVER, DAYS, FIRST, MI=0; /* set by setMonth */")
out = sub_once(out, "  var MON='November';\n", "")
# 4. icons as code points (file stays ASCII)
ICONS = {'wcbb':0x1F3C0,'cycling':0x1F6B2,'fitness':0x1F4AA,'virtual':0x1F4BB,'goalball':0x1F945,'pickleball':0x1F3D3,'powersoccer':0x26BD,'rugby':0x1F3C9,'climbing':0x1F9D7,'events':0x2B50}
for k, cp in ICONS.items():
    m = re.search(r"\['%s','[^']+','#[0-9A-Fa-f]{6}','\?'\]" % k, out)
    if not m: raise SystemExit('CATS row not found: ' + k)
    out = out[:m.start()] + m.group(0).replace("'?']", "IC(%d)]" % cp) + out[m.end():]
out = sub_once(out, "  var CATS=[", "  function IC(n){return String.fromCodePoint(n);}\n  var TICK=IC(10003);\n  var CATS=[")
out = sub_once(out, "<span class=\"bc-tick\" aria-hidden=\"true\">?</span>", "<span class=\"bc-tick\" aria-hidden=\"true\">'+TICK+'</span>")
# 5. data
a = out.index("  var T={"); b = out.index("  /* Real street addresses"); c = out.index("  var WD=[")
out = out[:a] + out[c:]
a = out.index("  var EVENTS=[];"); b = out.index("\n", out.index("  EVENTS.sort(")) + 1
out = out[:a] + data_js + out[b:]
# 6. card
out = sub_once(out, "var where=e.online?'Online':esc(e.addr||e.place);", "var off=e.closed||e.canceled;\n    var where=e.online?'Online':(e.place?esc(e.place):'See the event page');\n    var who=e.who==='m'?'BORP membership required':(e.who==='s'?'Spectator event':(e.who==='a'?'Open to everyone':''));")
out = sub_once(out, "var add=(e.closed||!e.start)?'':", "var add=(off||!e.start||!e.end)?'':")
out = sub_once(out, "'<li class=\"bc-card'+(e.closed?' bc-is-closed':'')+'\"", "'<li class=\"bc-card'+(off?' bc-is-closed':'')+'\"")
out = sub_once(out, "<span>'+dateLabel(sel)+'</span>'+dayTag(sel)+'</h3>'+", '<span>\'+dateLabel(sel)+\'</span>\'+(dayTag(sel)?\'<span class="bc-sr"> </span>\'+dayTag(sel):\'\')+\'</h3>\'+')  # month view: real space before Today/Tomorrow for screen readers (Dec 9)
out = sub_once(out, "(e.closed?'<span class=\"bc-closed\">Closed</span>':'')+esc(e.name)", "(off?'<span class=\"bc-closed\">'+(e.closed?'Closed':'Canceled')+'</span><span class=\"bc-sr\"> </span>':'')+esc(e.name)")
out = sub_once(out, "(e.start?esc(tidy(e.start))+' to '+esc(tidy(e.end)):'to be announced')", "(e.start?esc(tidy(e.start))+(e.end?' to '+esc(tidy(e.end)):''):'See the event page')")
out = sub_once(out, "'<span class=\"bc-pill\">'+esc(c.label)+'</span>'+add+", "'<span class=\"bc-pill\">'+esc(c.label)+'</span>'+(who?' <span class=\"bc-pill bc-who\">'+who+'</span>':'')+add+")
out = sub_once(out, "#borp-cal .bc-closed{", "#borp-cal .bc-who{background:var(--blue-lt);color:var(--blue-dk);border-color:var(--blue)}\n#borp-cal .bc-closed{")
# 7. fixes from the live-page test on borp.org (Nov 23): theme-proof buttons and headings, honest count, bigger title target
out = sub_once(out, "#borp-cal button,#borp-cal summary{font-family:inherit;font-size:1rem}", "#borp-cal button,#borp-cal summary{font-family:inherit;font-size:1rem;text-transform:none;letter-spacing:normal;line-height:1.3}\n#borp-cal h2,#borp-cal h3,#borp-cal h4{font-weight:700;text-transform:none;letter-spacing:normal}")
out = sub_once(out, '#borp-cal details.bc-add[open] summary::before{content:"?"}', '#borp-cal details.bc-add[open] summary::before{content:"-"}')
out = sub_once(out, "#borp-cal .bc-card h4{margin:0;font-size:1.1rem;line-height:1.35}", "#borp-cal .bc-card h4{margin:-.4rem 0;font-size:1.1rem;line-height:1.35}")
out = sub_once(out, "#borp-cal .bc-card h4 a{color:var(--blue-dk);", "#borp-cal .bc-card h4 a{display:inline-block;padding:.65rem 0;color:var(--blue-dk);")
out = sub_once(out, "    return list.length+' event'+(list.length===1?'':'s')+' in '+MON+(parts.length?': '+parts.join('; '):', all programs');",
  "    var n=list.length, up='';\n    if(state.view==='list'){ if(TODAY){ if(!state.showPast){ n=list.filter(function(e){return e.day>=TODAY;}).length; if(n!==list.length) up='upcoming '; } } }\n    return n+' '+up+'event'+(n===1?'':'s')+' in '+MON+(parts.length?': '+parts.join('; '):', all programs');")
# 8. month view: date number and sport dots only (Raph, Nov 7 and again Nov 23: the second number is confusing). Screen readers still get "N events" from the hidden text.
out = sub_once(out, "(evs.length?'<span class=\"bc-cnt\" aria-hidden=\"true\">'+evs.length+'</span>':'')+'<span class=\"bc-dots\"", "'<span class=\"bc-dots\"")
# 9. edge cases (Nov 23): dots stay on small phones now that the count is gone; theme table borders reset; a note once the month is over
out = sub_once(out, "  #borp-cal .bc-dots{display:none}\n", "")
out = sub_once(out, "#borp-cal .bc-grid td{padding:0;vertical-align:top}", "#borp-cal .bc-grid td{padding:0;vertical-align:top}\n#borp-cal table.bc-grid,#borp-cal .bc-grid th,#borp-cal .bc-grid td{border:0;background:transparent}\n#borp-cal table.bc-grid{margin:0}")
out = sub_once(out, "  var now=new Date(), TODAY=(now.getFullYear()===YEAR?(now.getMonth()===MONTH?now.getDate():null):null);", "  var now=new Date();")
out = sub_once(out, "  var DAYS=new Date(YEAR,MONTH+1,0).getDate(), FIRST=new Date(YEAR,MONTH,1).getDay();", "  var startI=0; MONTHS.forEach(function(M,i){ if((now.getFullYear()*12+now.getMonth())>=(M.y*12+M.m)) startI=i; });\n  setMonth(startI);")
out = sub_once(out, "    out.innerHTML=state.view==='cal'?renderCal(list):renderList(list);", "    out.innerHTML=(OVER?'<p class=\"bc-note\"><strong>'+MON+' '+YEAR+' has ended.</strong> These events have already happened.</p>':'')+(state.view==='cal'?renderCal(list):renderList(list));")
# 10. polish (Nov 23, before the 4 PM call): no Get directions on closed or canceled sessions; events with no time or place show one "Details" line
out = sub_once(out, "var dirs=(e.online||!e.addr)?'':", "var dirs=(off||e.online||!e.addr)?'':")
out = sub_once(out, "'<li><span class=\"bc-lbl\">Time:</span><b>'", "'<li><span class=\"bc-lbl\">'+((e.start||e.place||e.online)?'Time:':'Details:')+'</span><b>'")
out = sub_once(out, "'<li><span class=\"bc-lbl\">Where:</span><b>'+where+'</b></li>'+dirs+", "((e.start||e.place||e.online)?'<li><span class=\"bc-lbl\">Where:</span><b>'+where+'</b></li>':'')+dirs+")
# 11. bug fix + headings (Nov 23, 3:35 PM). Bug: a saved sport that no longer exists left every sport chip unchecked. Headings: the page title is hidden on the site (Raph), so the calendar's own title is the level-1 heading, days level 2, events level 3 (aria-level keeps the styles untouched).
out = sub_once(out, "\n  recall();\n", "\n  recall(); syncAll();\n")
out = sub_once(out, '<h2 id="bc-title">', '<h2 id="bc-title" aria-level="1">')
out = sub_once(out, "<h3 id=\"bc-g'+d+'\">", "<h3 aria-level=\"2\" id=\"bc-g'+d+'\">")
out = sub_once(out, '<h3 class="bc-dayhead" id="bc-dayhead">', '<h3 class="bc-dayhead" aria-level="2" id="bc-dayhead">')
out = sub_once(out, "'<h4><a href=\"'+LINK+e.id+'\">'", "'<h4 aria-level=\"3\"><a href=\"'+LINK+e.id+'\">'")
# 12. month tabs (Raph, Nov 23): "November 2026 | December 2026" chips swap the whole calendar
_i = out.index('<legend>Sport or program'); _fs = out.rindex('<fieldset>', 0, _i)
out = out[:_fs] + '<fieldset id="bc-monthset">\n        <legend>Month</legend>\n        <div class="bc-chips" id="bc-months"></div>\n      </fieldset>\n      ' + out[_fs:]
_v = "  [['list','A list'],['cal','A month calendar']].forEach(function(o,i){chip(viewBox,'view',o[0],o[1],null,i===0,true);});"
out = sub_once(out, _v, _v + "\n  var monthBox=root.querySelector('#bc-months');\n  MONTHS.forEach(function(M,i){chip(monthBox,'month',String(i),M.n+' '+M.y,null,i===MI,true);});\n  if(MONTHS.length<2){ root.querySelector('#bc-monthset').style.display='none'; }")
out = sub_once(out, "if(ev.target.name==='bc-cat') syncAll(ev.target); } render(); });", "if(ev.target.name==='bc-cat') syncAll(ev.target); if(ev.target.name==='bc-month'){ setMonth(+ev.target.value); state.sel=null; state.showPast=false; } } render(); });")
out = sub_once(out, "PRODID:-//BORP//Programs calendar example//EN", "PRODID:-//BORP//Programs calendar//EN")
out = out.replace('<title>BORP Programs Calendar (demo)</title>', '<title>BORP Programs Calendar: %s %s (draft)</title>' % (names, years_label))

# ---------- split + safety checks ----------
a = out.index('<!-- BORP programs calendar'); b = out.rindex('</div>') + 6
snippet = out[a:b] + '\n'
sa = snippet.index('<script>') + 8; sb = snippet.index('</script>')
script = snippet[sa:sb]
problems = []
if '&' in script: problems.append('ampersand in script')
if '\\' in script: problems.append('backslash in script')
try: snippet.encode('ascii')
except UnicodeEncodeError as ex: problems.append('non-ASCII character in snippet: %s' % ex)
if ",'?']" in script or '">?</span>' in script: problems.append('leftover ? icon')
if snippet.count('<script>') != 1: problems.append('expected one script tag')
if problems: raise SystemExit('BUILD FAILED: ' + '; '.join(problems))

open('%s/borp-calendar-%s-demo.html' % (out_dir, tag), 'w', encoding='ascii').write(out)
DATA = {'unknown': unknown, 'built': built, 'P': P, 'M': [{'y': YEAR_OF[m], 'm': m - 1, 'n': MONTHS[m-1], 's': S_by[m]} for m in months]}
json.dump(DATA, open('%s/calendar-data.json' % out_dir, 'w', encoding='ascii'), separators=(',', ':'), sort_keys=True)
open('%s/borp-calendar-%s-wordpress-snippet.html' % (out_dir, tag), 'w', encoding='ascii').write(snippet)

lines = ['BORP calendar build report: %s %s' % (names, years_label), 'Built: %s' % built, '',
         'Sessions in Neon: ' + ', '.join('%s %d' % (MONTHS[m-1], len(neon_by[m]['sessions'].split())) for m in months), 'Sessions on the calendar: ' + ', '.join('%s %d' % (MONTHS[m-1], len(S_by[m])) for m in months),
         'Left off (not public): %d' % len(dropped), 'Programs shown: %d' % len(P),
         'Snippet size: %d characters' % len(snippet), 'Script check: no ampersand, no backslash, ASCII only: PASS', '']
lines += ['LEFT OFF'] + (['  ' + x for x in dropped] or ['  none']) + ['']
order = ['NO SHEET ROW', 'CANCELED', 'CLOSED', 'OVERRIDE', 'CLEANUP', 'FILLED', 'MISSING']
for key in order:
    items = [x for x in report if x.startswith(key)]
    seen = []
    for x in items:
        if x not in seen: seen.append(x)
    lines += [key] + (['  ' + x[len(key):].strip() for x in seen] or ['  none']) + ['']
open('%s/borp-calendar-%s-build-report.txt' % (out_dir, tag), 'w').write('\n'.join(lines) + '\n')
print('\n'.join(lines))
