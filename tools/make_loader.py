#!/usr/bin/env python3
"""Turn the builder's WordPress snippet (data inside) into the loader snippet (data loaded from a URL).

Usage: python3 -I tools/make_loader.py SNIPPET_IN DATA_URL SNIPPET_OUT

The loader snippet is pasted into WordPress once. After that only calendar-data.json changes.
Same rules as the builder: no ampersand, no backslash, ASCII only, one script tag.
If the data cannot load, the page shows a plain link to Neon's public calendar instead of a blank space.
"""
import re, sys

src, url, dst = sys.argv[1], sys.argv[2], sys.argv[3]
s = open(src, encoding='ascii').read()
NEON = 'https://borp.app.neoncrm.com/nx/portal/event-calendar'

def cut(text, start_marker, end_marker):
    a = text.index(start_marker)
    b = text.index(end_marker, a) + len(end_marker)
    return text[:a] + text[b:]

# 1. header comment
a = s.index('<!-- BORP programs calendar'); b = s.index('-->', a) + 3
s = s[:a] + ('<!-- BORP programs calendar (loader version).\n'
  '  Paste this whole block into the Elementor HTML widget ONCE. Event updates come from the data file below, not from WordPress.\n'
  '  Data file: ' + url + '\n'
  '  It is rebuilt from the event sheet and the public Neon calendar, and only replaced when every test passes.\n'
  '  No API key. The only outside request is that one data file. Nothing is sent anywhere.\n'
  '  The script has no ampersand or backslash characters on purpose. Do not edit it by hand in WordPress. -->') + s[b:]

# 2. take the data out of the script
s = cut(s, '  /* Programs: name, group', '\n  ];\n')
s = cut(s, '  /* Months. Each session', '\n  ];\n')
if 'var P=[' in s or 'var MONTHS=[' in s:
    raise SystemExit('Data block still in the snippet')

# 3. wrap the calendar in start(P, MONTHS) and load the data first
head = "(function(){\n  var root=document.getElementById('borp-cal'); if(!root) return;\n"
if s.count(head) != 1: raise SystemExit('Script start not found')
loader_top = ("(function(){\n"
  "  var DATA_URL='" + url + "';\n"
  "  var root=document.getElementById('borp-cal'); if(!root) return;\n"
  "  var outEl=root.querySelector('#bc-out'), stEl=root.querySelector('#bc-status'), formEl=root.querySelector('.bc-filters'), done=false;\n"
  "  formEl.style.display='none'; outEl.innerHTML='<p class=\"bc-note\">Loading events...</p>';\n"
  "  function fail(){\n"
  "    if(done) return; done=true;\n"
  "    formEl.style.display='none';\n"
  "    outEl.innerHTML='<p class=\"bc-note\">The calendar could not load right now. <a href=\"" + NEON + "\">See all BORP events on the Neon event calendar</a>.</p>';\n"
  "    stEl.textContent='The calendar could not load.';\n"
  "  }\n"
  "  var timer=setTimeout(fail,15000);\n"
  "  function ok(D){\n"
  "    if(done) return;\n"
  "    if(!D) return fail(); if(!D.P) return fail(); if(!D.M) return fail(); if(!D.M.length) return fail();\n"
  "    done=true; clearTimeout(timer); formEl.style.display=''; outEl.innerHTML='';\n"
  "    start(D.P,D.M);\n"
  "  }\n"
  "  if(!window.fetch){ fail(); return; }\n"
  "  fetch(DATA_URL+'?t='+Math.floor(Date.now()/300000),{credentials:'omit'}).then(function(r){ if(!r.ok) throw new Error('HTTP '+r.status); return r.json(); }).then(ok).catch(fail);\n"
  "  function start(P,MONTHS){\n")
s = s.replace(head, loader_top)
tail = "  render();\n})();\n</script>"
if s.count(tail) != 1: raise SystemExit('Script end not found')
s = s.replace(tail, "  render();\n  }\n})();\n</script>")

# 4. safety checks, same as the builder
sa = s.index('<script>') + 8; sb = s.index('</script>')
script = s[sa:sb]
problems = []
if '&' in script: problems.append('ampersand in script')
if '\\' in script: problems.append('backslash in script')
try: s.encode('ascii')
except UnicodeEncodeError as ex: problems.append('non-ASCII: %s' % ex)
if s.count('<script>') != 1: problems.append('expected one script tag')
if problems: raise SystemExit('LOADER FAILED: ' + '; '.join(problems))
open(dst, 'w', encoding='ascii').write(s)
print('Loader snippet: %d characters, script check PASS' % len(s))
