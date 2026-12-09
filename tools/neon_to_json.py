"""Turn a saved Neon public event-calendar page into the builder's neon-YYYY-MM.json.
Usage: python3 -I neon_to_json.py page.html YEAR MONTH(1-12) out.json"""
import html, json, re, sys
src, year, month, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
p = open(src, encoding='utf-8').read()
tok = re.compile(r'event-list\?year=(\d+)&amp;month=(\d+)&amp;day=(\d+)"|event-detail\?event=(\d+)">\s*<strong>(.*?)</strong>', re.S)
day = None; titles = []; sessions = []; seen = set()
for m in tok.finditer(p):
    if m.group(1):
        y, mo, d = int(m.group(1)), int(m.group(2)) + 1, int(m.group(3))
        day = d if (y, mo) == (year, month) else None
    elif day is not None:
        eid, t = m.group(4), html.unescape(re.sub(r'\s+', ' ', m.group(5)).strip())
        if (day, eid) in seen: continue
        seen.add((day, eid))
        if t not in titles: titles.append(t)
        sessions.append('%d:%d:%s' % (day, titles.index(t), eid))
json.dump({'year': year, 'month': month, 'titles': titles, 'sessions': ' '.join(sessions)}, open(out, 'w'), indent=0)
print('%d-%02d: %d sessions, %d titles' % (year, month, len(sessions), len(titles)))
