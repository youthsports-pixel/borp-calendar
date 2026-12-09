"""Fixture test: the loader snippet with the Nov/Dec 2026 fixture data must behave exactly like the
Nov 23 inline calendar (the original multi_test.py checks, unchanged), plus a failed-load check.
Usage: python3 -I tests/test_fixture.py LOADER_SNIPPET DATA_JSON AXE_JS"""
import sys
import asyncio, datetime, json, re
from playwright.async_api import async_playwright
AXE = open(sys.argv[3]).read()
DATA = open(sys.argv[2]).read()
OPTS = "{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa','best-practice']}}"
F=sys.argv[1]
problems=[]
async def axe(page,label):
    r = await page.evaluate("axe.run(document,"+OPTS+").then(function(r){return r.violations.map(function(v){return v.id+' ('+v.nodes.length+')'})})")
    if r: problems.append(label+' axe: '+str(r))
async def run():
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--no-sandbox'])
        html='<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>t</title></head><body><main>'+open(F).read()+'</main></body></html>'
        def route_ok(r):
            u=r.request.url
            if u=='https://test.local/': return r.fulfill(body=html, content_type='text/html')
            if u.split('?')[0].endswith('/calendar-data.json'): return r.fulfill(body=DATA, content_type='application/json', headers={'Access-Control-Allow-Origin':'*'})
            return r.abort()
        # failed load: data file missing -> plain link to Neon, no JS errors, axe clean
        for width in (1280,320):
            ctx = await b.new_context(viewport={'width': width, 'height': 900}); page = await ctx.new_page(); errs=[]
            page.on('pageerror', lambda e: errs.append(str(e)))
            await page.route('**/*', lambda r: r.fulfill(body=html, content_type='text/html') if r.request.url=='https://test.local/' else (r.fulfill(status=404, body='no') if 'calendar-data.json' in r.request.url else r.abort()))
            await page.goto('https://test.local/'); await page.wait_for_timeout(800)
            t = await page.inner_text('#bc-out')
            if 'could not load' not in t: problems.append('fail@%d no fallback text: %s'%(width,t[:80]))
            n = await page.locator('#bc-out a[href*="neoncrm.com/nx/portal/event-calendar"]').count()
            if n!=1: problems.append('fail@%d fallback link count %d'%(width,n))
            vis = await page.is_visible('.bc-filters')
            if vis: problems.append('fail@%d filters still shown'%width)
            await page.add_script_tag(content=AXE); await axe(page,'fail@%d'%width)
            if errs: problems.append('fail@%d JS errors %s'%(width,errs[:2]))
            await ctx.close()
        for width in (1280,380,320):
          for label,when,exp in (('Nov 23',datetime.datetime(2026,11,23,15,0),('November',19,100)),('Dec 10',datetime.datetime(2026,12,10,9,0),('December',None,87)),('Oct 20',datetime.datetime(2026,10,20,9,0),('November',100,100)),('Jan 5',datetime.datetime(2027,1,5,9,0),('December',87,87))):
            ctx = await b.new_context(viewport={'width': width, 'height': 900}, timezone_id='America/Los_Angeles'); page = await ctx.new_page(); errs=[]
            page.on('pageerror', lambda e: errs.append(str(e)))
            await page.clock.set_fixed_time(when)
            await page.route('**/*', route_ok)
            await page.goto('https://test.local/'); await page.wait_for_timeout(500)
            tag='%s@%d'%(label,width)
            sel = await page.evaluate("document.querySelector('#bc-months input:checked').nextElementSibling.textContent")
            if exp[0] not in sel: problems.append(tag+' default month '+sel)
            st = await page.inner_text('#bc-status'); cards = await page.locator('#bc-out .bc-card').count()
            if exp[1] is not None and cards!=exp[1]: problems.append(tag+' default cards %d'%cards)
            tabs = await page.locator('#bc-months input').count()
            if tabs!=2: problems.append(tag+' tabs %d'%tabs)
            await page.add_script_tag(content=AXE); await axe(page,tag+' list')
            # switch month both ways
            for name,total in (('December',87),('November',100),('December',87)):
                await page.click('#bc-months label:has-text("%s")'%name); await page.wait_for_timeout(700)
                st = await page.inner_text('#bc-status')
                if name not in st: problems.append(tag+' status after switch: '+st)
                past = await page.query_selector('#bc-past')
                if past: await past.click(); await page.wait_for_timeout(300)
                cards = await page.locator('#bc-out .bc-card').count()
                if cards!=total: problems.append(tag+' %s cards %d != %d'%(name,cards,total))
                h = await page.evaluate("Array.from(document.querySelectorAll('#bc-out h3')).map(x=>x.textContent).filter(t=>t.indexOf('%s')<0).length"%name)
                if h: problems.append(tag+' %s list has other-month headings'%name)
            # December month view
            await page.click('label:has-text("A month calendar")'); await page.wait_for_timeout(500)
            days = await page.locator('#bc-out button[data-day]').count(); mh = await page.inner_text('#bc-month')
            if days!=31 or 'December' not in mh: problems.append(tag+' Dec grid days %d head %s'%(days,mh))
            await page.evaluate("document.querySelector('#bc-out button[data-day=\"5\"]').click()"); await page.wait_for_timeout(600)
            st = await page.inner_text('#bc-status'); dh = await page.inner_text('#bc-dayhead')
            if 'December 5' not in st or 'Saturday' not in dh: problems.append(tag+' Dec 5 pick: '+st+' / '+dh)
            inv = await page.locator('#bc-out .bc-daypanel .bc-card:has-text("Goalball Invitational")').count()
            if inv!=1: problems.append(tag+' Invitational not on Dec 5')
            g = await page.evaluate("(function(){var a=document.querySelector('#bc-out .bc-daypanel .bc-card:not(.bc-is-closed) a.bc-addbtn');return a?new URL(a.href).searchParams.get('dates'):''})()")
            if not g.startswith('20261205T'): problems.append(tag+' Dec google date '+g)
            await axe(page,tag+' Dec month view')
            # back to November month view: grid 30 days, selection reset
            await page.click('#bc-months label:has-text("November")'); await page.wait_for_timeout(600)
            days = await page.locator('#bc-out button[data-day]').count(); mh = await page.inner_text('#bc-month')
            if days!=30 or 'November' not in mh: problems.append(tag+' Nov grid days %d head %s'%(days,mh))
            dup = await page.evaluate("(function(){var s={},d=[];document.querySelectorAll('#borp-cal [id]').forEach(function(e){if(s[e.id])d.push(e.id);s[e.id]=1});return d})()")
            if dup: problems.append(tag+' duplicate ids '+str(dup[:3]))
            t = await page.evaluate("(function(){var t=document.getElementById('borp-cal').innerText;var m=t.match(/undefined|NaN|\\bnull\\b|\\[object/g);return m?m.join(','):''})()")
            if t: problems.append(tag+' bad text '+t)
            hs = await page.evaluate("document.documentElement.scrollWidth>window.innerWidth+1")
            if hs: problems.append(tag+' sideways scroll')
            # keyboard on month tabs: arrow keys move between radios
            await page.focus('#bc-months input:checked'); await page.keyboard.press('ArrowRight'); await page.wait_for_timeout(500)
            st = await page.inner_text('#bc-status')
            if 'December' not in st: problems.append(tag+' keyboard month switch: '+st)
            # goalball filter survives month switch
            await page.click('#bc-view label:has-text("A list")'); await page.click('#bc-cats label:has-text("Goalball")'); await page.wait_for_timeout(600)
            st = await page.inner_text('#bc-status')
            if 'Goalball' not in st or 'December' not in st: problems.append(tag+' filter after switch: '+st)
            if errs: problems.append(tag+' JS errors '+'; '.join(errs[:2]))
            await ctx.close()
        await b.close()
    print('FIXTURE PROBLEMS: %d'%len(problems))
    for x in problems[:25]: print(' -',x)
asyncio.run(run())
