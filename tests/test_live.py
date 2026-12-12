"""Test a freshly built calendar-data.json with the loader snippet, before it goes live.
Works for any months: expectations come from the data file itself.
Usage: python3 -I tests/test_live.py LOADER_SNIPPET DATA_JSON AXE_JS
Prints LIVE PROBLEMS: N. Anything above 0 means the data file is NOT published."""
import sys, os, re, asyncio, calendar, datetime, json
from playwright.async_api import async_playwright

F, DJ, AXE = sys.argv[1], sys.argv[2], open(sys.argv[3]).read()
DATA = open(DJ).read(); D = json.loads(DATA)
OPTS = "{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa','best-practice']}}"
problems = []
# Warnings never stop the update (Raph, Dec 11 2026): they show in the run log and as GitHub warning notes.
warnings = []
long_titles = []  # event titles with a word too long for a grid day box at 960px (weekly email to Molly)
# borp.org's real font (Poppins 400 and 700, SIL Open Font License, see tests/fonts/OFL.txt).
# The grid checks need it: a fallback font has different word widths.
FONTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fonts')
FONT_CSS = ''.join("@font-face{font-family:Poppins;font-style:normal;font-weight:%d;src:url(https://test.local/fonts/poppins-%d.woff2) format('woff2')}" % (w, w) for w in (400, 700))
for w in (400, 700):
    if not os.path.isfile(os.path.join(FONTS, 'poppins-%d.woff2' % w)):
        warnings.append('test font missing: tests/fonts/poppins-%d.woff2 (grid word checks need borp.org\'s Poppins)' % w)
POPPINS_JS = "document.fonts.ready.then(function(){var n=0;document.fonts.forEach(function(f){if(f.family.replace(/[\"']/g,'')==='Poppins'){if(f.status==='loaded')n++;}});return n})"

async def axe(page, label):
    r = await page.evaluate("axe.run(document," + OPTS + ").then(function(r){return r.violations.map(function(v){return v.id+' ('+v.nodes.length+')'})})")
    if r: problems.append(label + ' axe: ' + str(r))

def check_groups():
    cfg = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'config.json')
    if not os.path.isfile(cfg): return
    C = json.load(open(cfg)); snip = open(F).read()
    have = set(re.findall(r"\['([a-z]+)','", snip[snip.index('var CATS='):snip.index('];', snip.index('var CATS='))]))
    for k in ('category_groups', 'sheet_category_groups'):
        for cat, g in C.get(k, {}).items():
            if g not in have: problems.append('config %s: "%s" goes to group "%s", which has no chip in the loader' % (k, cat, g))

def check_data():
    if not D['M']: problems.append('no months in data')
    for k, M in enumerate(D['M']):
        # this month with no sessions = a reading problem. Later months may have nothing posted yet (6 months, Dec 2026).
        if not M['s'] and k == 0: problems.append('%s %d has no sessions' % (M['n'], M['y']))
        days = calendar.monthrange(M['y'], M['m'] + 1)[1]
        for s in M['s']:
            if not 1 <= s[0] <= days: problems.append('%s bad day %r' % (M['n'], s))
            if not 0 <= s[1] < len(D['P']): problems.append('%s bad program index %r' % (M['n'], s))
    for p in D['P']:
        for v in p:
            if isinstance(v, str) and ('zoom.us' in v.lower() or 'http' in v.lower()):
                problems.append('link inside program text (Zoom links must never show): %s' % p[0])

async def page_checks(page, tag):
    t = await page.evaluate("(function(){var t=document.getElementById('borp-cal').innerText;var m=t.match(/undefined|NaN|[[]object/g);return m?m.join(','):''})()")
    if t: problems.append(tag + ' bad text ' + t)
    if await page.evaluate("document.documentElement.scrollWidth>window.innerWidth+1"): problems.append(tag + ' sideways scroll')
    dup = await page.evaluate("(function(){var s={},d=[];document.querySelectorAll('#borp-cal [id]').forEach(function(e){if(s[e.id])d.push(e.id);s[e.id]=1});return d})()")
    if dup: problems.append(tag + ' duplicate ids ' + str(dup[:3]))
    # skip link (only shown on focus) and links inside a sentence are exempt (WCAG 2.5.8 inline exception)
    small = await page.evaluate("(function(){var n=[];document.querySelectorAll('#borp-cal button, #borp-cal a, #borp-cal .bc-chip label, #borp-cal summary').forEach(function(e){if(e.classList.contains('bc-skip')) return; if(e.tagName==='A'){if(e.closest('p')) return;} var r=e.getBoundingClientRect();if(r.width>0){if(r.height<44)n.push((e.textContent||'').trim().slice(0,30)+' '+Math.round(r.height));}});return n})()")
    if small: problems.append(tag + ' tap targets under 44px: %d, e.g. %s' % (len(small), small[:3]))

FULL_JS = ("(function(){var o=document.getElementById('bc-out'),r={tables:o.querySelectorAll('table').length,mob:o.querySelectorAll('.bc-fmob').length,"
           "links:o.querySelectorAll('.bc-flist a').length,heads:o.querySelectorAll('.bc-fdaym h3').length,small:0,broken:[]};"
           "o.querySelectorAll('.bc-flist a').forEach(function(a){if(parseFloat(getComputedStyle(a).fontSize)<16)r.small++;});"
           "o.querySelectorAll('table.bc-full a').forEach(function(a){a.style.overflowWrap='normal';});"
           "o.querySelectorAll('table.bc-full a').forEach(function(a){var c=a.closest('td').getBoundingClientRect(),q=document.createRange();q.selectNodeContents(a);if(q.getBoundingClientRect().right>c.right-2)r.broken.push(a.textContent.slice(0,40));});"
           "o.querySelectorAll('table.bc-full a').forEach(function(a){a.style.overflowWrap='';});return r})()")

SWIPE_JS = ("(function(){var o=document.getElementById('bc-out'),bad=[];"
            "o.querySelectorAll('table.bc-full').forEach(function(t){var b=t.closest('.bc-fscroll');if(!b){bad.push('table not in a swipe box');return;}"
            "if(b.getAttribute('role')!=='region'||b.tabIndex!==0)bad.push('box is not a focusable region');"
            "if((b.getAttribute('aria-label')||'').indexOf('every event by day')<0)bad.push('box has no name');"
            "var hd=document.getElementById(b.getAttribute('aria-describedby')||'x');if(!hd||hd.textContent.indexOf('Swipe sideways')<0)bad.push('no swipe hint');"
            "if(b.scrollWidth<=b.clientWidth)bad.push('box does not scroll');"
            "var w=b.closest('.bc-fwrap'),bs=w?w.querySelectorAll('button[data-fs]'):[],c=b.querySelector('td.bc-ftoday');"
            "if(bs.length!==(c?3:2))bad.push(bs.length+' day buttons');bs.forEach(function(x){if(x.getAttribute('aria-controls')!==b.id)bad.push('a button does not control its box');});"
            "if(c){var r=c.getBoundingClientRect(),q=b.getBoundingClientRect();if(r.left<q.left-1||r.right>q.right+1)bad.push('today is not in view');}"
            "else if(b.scrollLeft>1)bad.push('a month without today does not start on Sunday');"
            "var hs=t.tHead.rows[0].cells,miss=0;t.querySelectorAll('td.bc-fday').forEach(function(d){var x=d.querySelector('.bc-fwd');if(!x||x.textContent!==hs[d.cellIndex].textContent.trim())miss++;});"
            "if(miss)bad.push(miss+' days without their weekday name');});"
            "return bad})()")

async def full_checks(page, tag, months, width):
    """A full calendar: a real table; on phones the same table in a box that swipes sideways (Raph, Dec 12 2026)."""
    r = await page.evaluate(FULL_JS)
    want = sum(len(x['s']) for x in months)  # tests run on the 1st of the month, so no days are skipped
    have = len([x for x in months if x['s']]); none = await page.locator('#bc-out .bc-noneyet').count()
    if none != len(months) - have: problems.append(tag + ' %d "No events posted yet" lines for %d empty months' % (none, len(months) - have))
    days = sum(len(set(s[0] for s in x['s'])) for x in months)
    if r['links'] != want: problems.append(tag + ' links %d != %d sessions' % (r['links'], want))
    if r['small']: problems.append(tag + ' %d event links under 16px text' % r['small'])
    if width >= 1000:
        if r['tables'] != have:
            if r['mob']: warnings.append(tag + ' grid switched to the day list: a word in an event title is too long to fit whole in a day cell (shorten it in Neon or add a title alias)')
            else: problems.append(tag + ' %d tables' % r['tables'])
        if r['broken']: warnings.append(tag + ' words split inside a day: %s' % r['broken'][:3])
    else:
        if r['tables'] != have:
            if not r['mob']: problems.append(tag + ' phone view: %d tables for %d months' % (r['tables'], have))
            elif 'every event name fits' in await page.inner_text('#bc-status'): warnings.append(tag + ' swipe box switched to the day list: a word in an event title is too long to fit whole in a day cell (shorten it in Neon or add a title alias)')
            else: problems.append(tag + ' phone view shows the day list, not the swipe box')
        else:
            if 'every event name fits' in await page.inner_text('#bc-status'): problems.append(tag + ' phone view shows the long-name note')
            bad = await page.evaluate(SWIPE_JS)
            if bad: problems.append(tag + ' swipe box: ' + '; '.join(sorted(set(bad))[:3]))
        if r['broken']: warnings.append(tag + ' words split inside a day: %s' % r['broken'][:3])

async def run():
    check_groups(); check_data()
    html = ('<!doctype html><html lang="en"><head><style>' + FONT_CSS + '</style><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>t</title></head><body><main>' + open(F).read() + '</main></body></html>')
    def route(r):
        u = r.request.url
        if u == 'https://test.local/': return r.fulfill(body=html, content_type='text/html')
        if u.split('?')[0].endswith('/calendar-data.json'): return r.fulfill(body=DATA, content_type='application/json')
        if u.startswith('https://test.local/fonts/'):
            f = os.path.join(FONTS, os.path.basename(u))
            if os.path.isfile(f): return r.fulfill(body=open(f, 'rb').read(), content_type='font/woff2')
        return r.abort()
    names = [M['n'] for M in D['M']]
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--no-sandbox'])
        for width in (1280, 380, 320):
            for i, M in enumerate(D['M']):
                tag = '%s %d@%d' % (M['n'], M['y'], width)
                ctx = await b.new_context(viewport={'width': width, 'height': 900}, timezone_id='America/Los_Angeles')
                page = await ctx.new_page(); errs = []
                page.on('pageerror', lambda e: errs.append(str(e)))
                await page.clock.set_fixed_time(datetime.datetime(M['y'], M['m'] + 1, 1, 9, 0))
                await page.route('**/*', route)
                await page.goto('https://test.local/'); await page.wait_for_timeout(600)
                if not await page.is_visible('.bc-filters'): problems.append(tag + ' filters hidden (data did not load)')
                sel = await page.evaluate("(function(){var x=document.querySelector('#bc-months input:checked');return x?x.nextElementSibling.textContent:''})()")
                if M['n'] not in sel: problems.append(tag + ' opens on ' + sel)
                tabs = await page.locator('#bc-months input:not([value="all"])').count()
                if tabs != len(D['M']): problems.append(tag + ' month tabs %d' % tabs)
                top = await page.inner_text('#borp-cal .bc-old'); L = D['M'][-1]
                if 'Looking for events after %s %d,' % (L['n'], L['y']) not in top: problems.append(tag + ' top line does not name the last month: ' + top[:80])
                cards = await page.locator('#bc-out .bc-card').count()
                if cards != len(M['s']): problems.append(tag + ' list cards %d != %d' % (cards, len(M['s'])))
                if not M['s']:
                    if await page.locator('#bc-out .bc-noneyet').count() != 1: problems.append(tag + ' empty month: no plain "No events posted yet" line')
                if await page.locator('#borp-cal .bc-change').count() != 1: problems.append(tag + ' the "events can change" note should show once')
                await page.add_script_tag(content=AXE); await axe(page, tag + ' list')
                # closed and canceled: no directions, no add to calendar
                bad = await page.locator('#bc-out .bc-is-closed a.bc-addbtn, #bc-out .bc-is-closed details.bc-add, #bc-out .bc-is-closed a[href*="maps"]').count()
                if bad: problems.append(tag + ' closed/canceled card has directions or add-to-calendar (%d)' % bad)
                # closed and canceled: a real space after the badge, so screen readers (Safari VoiceOver) do not run the words together
                joined = await page.evaluate(r"Array.from(document.querySelectorAll('#bc-out .bc-is-closed h4')).map(function(h){return h.textContent;}).filter(function(t){return !/^(Closed|Canceled) \S/.test(t);})")
                if joined: problems.append(tag + ' badge and event name run together: ' + joined[0][:60])
                # membership pills: the words always show; colour + icon only back them up (Raph picked B, Dec 11 2026)
                pills = await page.evaluate("Array.from(document.querySelectorAll('#bc-out .bc-who')).map(function(x){var i=x.querySelector('.bc-wico');return [x.className,i?i.getAttribute('aria-hidden'):'',x.textContent.replace(/[^ -~]/g,'')];})")
                for code, cls, hid, words in (('m', 'bc-who-m', 'true', 'BORP membership required'), ('a', 'bc-who-a', 'true', 'Open to everyone'), ('s', 'bc-who-s', '', 'Spectator event')):
                    want = sum(1 for s in M['s'] if D['P'][s[1]][7] == code)
                    got = len([x for x in pills if x[0].split()[-1] == cls and x[1] == hid and x[2] == words])
                    if got != want: problems.append(tag + ' "%s" pills %d != %d' % (words, got, want))
                # membership pill = a link to the membership form in a new tab, its name starts with the words people see and says it opens a new tab
                unlinked = await page.evaluate("Array.from(document.querySelectorAll('#bc-out .bc-who-m')).filter(function(x){return !(x.tagName==='A' && x.getAttribute('href')==='https://borp.app.neoncrm.com/forms/borp-participant-membership-form-' && (x.getAttribute('aria-label')||'').indexOf('BORP membership required')===0 && x.getAttribute('target')==='_blank' && (x.getAttribute('rel')||'').indexOf('noopener')>-1 && (x.getAttribute('aria-label')||'').indexOf('(opens in a new tab)')>-1);}).length")
                if unlinked: problems.append(tag + ' %d membership pills are not new-tab links to the membership form' % unlinked)
                # month view
                await page.click('label:has-text("A month calendar")'); await page.wait_for_timeout(500)
                days = await page.locator('#bc-out button[data-day]').count()
                if not M['s']:
                    # empty month: no grid, only the plain "No events posted yet" line (Raph, Dec 11 2026)
                    if days or await page.locator('#bc-out table').count(): problems.append(tag + ' empty month still shows the month grid')
                    if await page.locator('#bc-out .bc-noneyet').count() != 1 or await page.locator('#bc-out .bc-empty').count() != 1: problems.append(tag + ' empty month calendar: want only the "No events posted yet" line')
                # month view day heading: a real space before Today / Tomorrow
                glued = await page.evaluate(r"Array.from(document.querySelectorAll('#bc-out h3')).map(function(h){return h.textContent;}).filter(function(t){return /\S(Today|Tomorrow)$/.test(t);})")
                if glued: problems.append(tag + ' day heading runs into Today/Tomorrow: ' + glued[0][-40:])
                if M['s'] and days != calendar.monthrange(M['y'], M['m'] + 1)[1]: problems.append(tag + ' month grid days %d' % days)
                await axe(page, tag + ' month view')
                # keyboard: arrow key moves to the next month tab
                if len(D['M']) > 1:
                    await page.focus('#bc-months input:checked'); await page.keyboard.press('ArrowRight' if i < len(D['M']) - 1 else 'ArrowLeft')
                    await page.wait_for_timeout(500)
                    st = await page.inner_text('#bc-status'); other = names[i + 1] if i < len(D['M']) - 1 else names[i - 1]
                    if other not in st: problems.append(tag + ' keyboard month switch: ' + st)
                # Previous / Next month button at the bottom of the events (Molly, Dec 10 2026)
                if len(D['M']) > 1:
                    pb = page.locator('#bc-out .bc-pager button')
                    if not await pb.count(): problems.append(tag + ' no month button at the bottom')
                    else:
                        was = await page.evaluate("(function(){var x=document.querySelector('#bc-months input:checked');return x?x.value:''})()")
                        await pb.first.click(); await page.wait_for_timeout(500)
                        now_m = await page.evaluate("(function(){var x=document.querySelector('#bc-months input:checked');return x?x.value:''})()")
                        if now_m == was: problems.append(tag + ' month button at the bottom did not change the month')
                await page_checks(page, tag)
                # All months chip + A full calendar view (Raph, Dec 10 2026)
                if len(D['M']) > 1:
                    await page.click('#bc-months label:has-text("All months")'); await page.wait_for_timeout(500)
                    v = await page.evaluate("(function(){var x=document.querySelector('#bc-view input:checked');return x?x.value:''})()")
                    if v != 'list': problems.append(tag + ' All months did not switch the month calendar to a list (%s)' % v)
                    heads = await page.locator('#bc-out h3.bc-mhead').count()
                    if heads != len(D['M']): problems.append(tag + ' All months list: %d month headings' % heads)
                    none = await page.locator('#bc-out .bc-noneyet').count(); empty = len([x for x in D['M'] if not x['s']])
                    if none != empty: problems.append(tag + ' All months list: %d "No events posted yet" lines for %d empty months' % (none, empty))
                    st = await page.inner_text('#bc-status')
                    if names[0] not in st or names[-1] not in st: problems.append(tag + ' All months status: ' + st)
                    await axe(page, tag + ' all months list')
                    await page.click('label:has-text("A full calendar")'); await page.wait_for_timeout(500)
                    await full_checks(page, tag + ' full calendar, all months:', D['M'], width)
                    if width == 1280:
                        # The grid at its narrowest (960px) with the real font: every word must fit whole.
                        # If one does not, the page falls back to the day list, so this also catches the fallback.
                        if await page.evaluate(POPPINS_JS) < 2: warnings.append(tag + ' Poppins did not load, grid word check not valid')
                        vw = 960
                        for _ in range(3):
                            await page.set_viewport_size({'width': vw, 'height': 900}); await page.wait_for_timeout(700)
                            cw = await page.evaluate("document.getElementById('borp-cal').offsetWidth")
                            if cw == 960: break
                            vw += 960 - cw
                        if cw != 960: warnings.append(tag + ' could not size the calendar to 960px (%d)' % cw)
                        await full_checks(page, tag + ' full calendar at 960px (Poppins):', D['M'], 1000)
                        await page.set_viewport_size({'width': width, 'height': 900}); await page.wait_for_timeout(700)
                    st = await page.inner_text('#bc-status')
                    if width >= 1000 and i > 0 and await page.locator('#bc-out table.bc-full').count() and 'including past days' not in st: problems.append(tag + ' full calendar status does not say it includes past days: ' + st)
                    await axe(page, tag + ' full calendar, all months')
                    await page_checks(page, tag + ' full calendar')
                    # the month calendar shows one month: picking it while All months is on goes back to one month
                    await page.click('label:has-text("A month calendar")'); await page.wait_for_timeout(500)
                    mv = await page.evaluate("(function(){var x=document.querySelector('#bc-months input:checked');return x?x.value:''})()")
                    st = await page.inner_text('#bc-status')
                    if mv in ('', 'all') or 'one month at a time' not in st: problems.append(tag + ' month calendar after All months: month %r, status %s' % (mv, st))
                # A full calendar, one month
                if len(D['M']) > 1: await page.click('#bc-months label:has-text("%s %d")' % (M['n'], M['y']))
                await page.click('label:has-text("A full calendar")'); await page.wait_for_timeout(500)
                await full_checks(page, tag + ' full calendar, one month:', [M], width)
                if width < 1000 and await page.locator('#bc-out .bc-fscroll').count():
                    # the buttons: Earlier days back to Sunday, Later days on to Saturday, Today brings today into view and focuses it
                    async def pos(): return await page.evaluate("(function(b){return [b.scrollLeft,b.scrollWidth-b.clientWidth]})(document.querySelector('#bc-out .bc-fscroll'))")
                    for _ in range(8):
                        if await page.get_attribute('#bc-out button[data-fs="-1"]', 'aria-disabled') == 'true': break
                        await page.click('#bc-out button[data-fs="-1"]', force=True); await page.wait_for_timeout(600)
                    p0 = await pos()
                    if p0[0] > 1: problems.append(tag + ' swipe box: Earlier days did not get back to Sunday')
                    await page.click('#bc-out button[data-fs="1"]', force=True); await page.wait_for_timeout(600)
                    p1 = await pos()
                    if p1[0] <= p0[0]: problems.append(tag + ' swipe box: Later days did not move')
                    for _ in range(8):
                        if await page.get_attribute('#bc-out button[data-fs="1"]', 'aria-disabled') == 'true': break
                        await page.click('#bc-out button[data-fs="1"]', force=True); await page.wait_for_timeout(600)
                    p2 = await pos()
                    if p2[0] < p2[1] - 1: problems.append(tag + ' swipe box: Later days stopped before Saturday')
                    if await page.locator('#bc-out button[data-fs="0"]').count():
                        await page.click('#bc-out button[data-fs="0"]'); await page.wait_for_timeout(800)
                        ok = await page.evaluate("(function(){var b=document.querySelector('#bc-out .bc-fscroll'),c=b.querySelector('td.bc-ftoday'),r=c.getBoundingClientRect(),q=b.getBoundingClientRect();return r.left>=q.left-1&&r.right<=q.right+1&&document.activeElement===c.querySelector('.bc-fnum')})()")
                        if not ok: problems.append(tag + ' swipe box: Today did not bring today into view and focus it')
                await axe(page, tag + ' full calendar, one month')
                await page_checks(page, tag + ' full calendar, one month')
                if errs: problems.append(tag + ' JS errors ' + '; '.join(errs[:2]))
                await ctx.close()
        # Safety net: a title word too long for a grid cell makes the page show the day list, without moving focus
        LONG = json.loads(DATA); LONG['P'][LONG['M'][0]['s'][0][1]][0] = 'Supercalifragilisticexpialidociousness Practice'
        LD = json.dumps(LONG)
        def route2(r):
            if r.request.url.split('?')[0].endswith('/calendar-data.json'): return r.fulfill(body=LD, content_type='application/json')
            return route(r)
        M = D['M'][0]
        ctx = await b.new_context(viewport={'width': 1280, 'height': 900}, timezone_id='America/Los_Angeles')
        page = await ctx.new_page(); errs = []
        page.on('pageerror', lambda e: errs.append(str(e)))
        await page.clock.set_fixed_time(datetime.datetime(M['y'], M['m'] + 1, 1, 9, 0))
        await page.route('**/*', route2)
        await page.goto('https://test.local/'); await page.wait_for_timeout(600)
        await page.click('label:has-text("A full calendar")'); await page.wait_for_timeout(500)
        r = await page.evaluate(FULL_JS)
        foc = await page.evaluate("(function(){var a=document.activeElement;return a.name+' '+a.value})()")
        if r['tables'] or not r['mob']: problems.append('safety net: a too-long word did not switch the grid to the day list (%d tables)' % r['tables'])
        if foc != 'bc-view full': problems.append('safety net moved focus to ' + foc)
        FIT = 'Shown as a list so every event name fits.'
        await page.wait_for_timeout(600)
        st = await page.inner_text('#bc-status')
        if st.count(FIT) != 1: problems.append('safety net: the status line should say once that it is shown as a list: ' + st)
        if await page.evaluate("document.documentElement.scrollWidth>window.innerWidth+1"): problems.append('safety net: sideways scroll')
        if errs: problems.append('safety net JS errors ' + '; '.join(errs[:2]))
        await ctx.close()
        # Safety net on a phone: a too-long word turns the swipe box into the day list too
        ctx = await b.new_context(viewport={'width': 390, 'height': 900}, timezone_id='America/Los_Angeles')
        page = await ctx.new_page(); errs = []
        page.on('pageerror', lambda e: errs.append(str(e)))
        await page.clock.set_fixed_time(datetime.datetime(M['y'], M['m'] + 1, 1, 9, 0))
        await page.route('**/*', route2)
        await page.goto('https://test.local/'); await page.wait_for_timeout(600)
        await page.click('label:has-text("A full calendar")'); await page.wait_for_timeout(500)
        r = await page.evaluate(FULL_JS)
        if r['tables'] or not r['mob']: problems.append('safety net on a phone: a too-long word did not switch the swipe box to the day list (%d tables)' % r['tables'])
        if await page.evaluate("document.documentElement.scrollWidth>window.innerWidth+1"): problems.append('safety net on a phone: sideways scroll')
        if errs: problems.append('safety net on a phone: JS errors ' + '; '.join(errs[:2]))
        await ctx.close()
        # Name the titles that are too long: the grid at 960px with the safety net off, real font
        net_off = html.replace('if(gridSplits()){', 'if(false){')
        if net_off.count('if(false){') != html.count('if(false){') + 1:
            warnings.append('could not run the long title check (the snippet changed)')
        else:
            def route3(r):
                if r.request.url == 'https://test.local/': return r.fulfill(body=net_off, content_type='text/html')
                return route(r)
            M = D['M'][0]
            ctx = await b.new_context(viewport={'width': 976, 'height': 900}, timezone_id='America/Los_Angeles')
            page = await ctx.new_page()
            await page.clock.set_fixed_time(datetime.datetime(M['y'], M['m'] + 1, 1, 9, 0))
            await page.route('**/*', route3)
            await page.goto('https://test.local/'); await page.wait_for_timeout(600)
            if len(D['M']) > 1: await page.click('#bc-months label:has-text("All months")')
            await page.click('label:has-text("A full calendar")'); await page.wait_for_timeout(500)
            vw = 976
            for _ in range(3):
                cw = await page.evaluate("document.getElementById('borp-cal').offsetWidth")
                if cw == 960: break
                vw += 960 - cw; await page.set_viewport_size({'width': vw, 'height': 900}); await page.wait_for_timeout(700)
            # same measure as the page's safety net: with normal wrapping, does the title run past its day box?
            bad = await page.evaluate("(function(){var n=[];document.querySelectorAll('#bc-out table.bc-full').forEach(function(t){t.classList.add('bc-measure')});"
                                      "document.querySelectorAll('#bc-out table.bc-full .bc-flist a').forEach(function(a){var c=a.closest('td').getBoundingClientRect(),q=document.createRange();q.selectNodeContents(a);if(q.getBoundingClientRect().right>c.right-1)n.push(a.textContent)});return n})()")
            for name in sorted(set(p[0] for p in D['P'])):
                if any(name in t for t in bad): long_titles.append(name)
            if bad and not long_titles: warnings.append('a word splits in the grid at 960px, but the title could not be named: ' + bad[0][:60])
            await ctx.close()
        await b.close()
    print('LIVE PROBLEMS: %d' % len(problems))
    for x in problems[:30]: print(' -', x)
    for t in long_titles:
        warnings.append('Event title too long for the full calendar grid: "%s"' % t)
        print('::warning title=Event title too long::' + t)
    if warnings:
        print('LIVE WARNINGS: %d (these do not stop the update)' % len(warnings))
        for x in warnings[:30]:
            print(' -', x)
            print('::warning title=Calendar warning::' + x)
    sys.exit(1 if problems else 0)

asyncio.run(run())
