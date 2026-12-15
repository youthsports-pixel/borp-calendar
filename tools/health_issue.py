#!/usr/bin/env python3
"""Robot health note for Raph: one GitHub issue (label calendar-health) while a health problem is open.

Usage: python3 -I tools/health_issue.py run-result.json RUN_URL [--dry-run]
Needs GH_TOKEN and the gh command (both are there in GitHub Actions). --dry-run prints what it would do.

- A health problem opened and there is no open calendar-health issue: open one.
- Another problem opened while the issue is open: add one comment.
- No problem open any more: add one comment and close the issue.
- Nothing new: do nothing. So at most one notice per problem, and one when all is well again.
  (If Raph closes the issue by hand, it is not opened again for the same problems.)
This never emails Molly: the stop alert (tools/send_alert.py) is the only thing that does.
It always exits 0, so a hiccup here can never fail a calendar update.
Only when config health "notify" is "issue". ("weekly" = no issue, the Monday email note only.)
"""
import json, subprocess, sys

LABEL = 'calendar-health'
TITLE = 'For Raph: the calendar robot needs a look (the website is fine)'

def gh(args, dry):
    if dry:
        print('gh ' + ' '.join(a if len(a) < 60 else a[:57] + '...' for a in args)); return 0, ''
    p = subprocess.run(['gh'] + args, capture_output=True, text=True)
    return p.returncode, (p.stdout or '').strip()

def body(open_items, run_url, first):
    lines = ['Hi Raph,', '',
             'The borp.org calendar is still updating and the website is fine. Nothing here is for Molly.',
             'But the calendar robot is off its normal pattern:' if first else 'One more thing is off its normal pattern. Open now:', '']
    lines += ['- %s' % it['text'] for it in open_items]
    lines += ['', 'What to do: paste this into the "Website calendar" Claude thread and ask it to look into it.',
              'This issue closes by itself when everything is back to normal.', '', 'Latest run: ' + run_url]
    return '\n'.join(lines)

def main():
    dry = '--dry-run' in sys.argv
    args = [a for a in sys.argv[1:] if a != '--dry-run']
    try: health = (json.load(open(args[0])).get('health') or {})
    except (OSError, ValueError, IndexError):
        print('No run result to read. Nothing done.'); return
    run_url = args[1] if len(args) > 1 else ''
    if health.get('notify') != 'issue':
        print('Robot health notes are not set to GitHub issues (config health "notify"). Nothing done.'); return
    open_items, new = health.get('open') or [], health.get('new') or []
    code, num = gh(['issue', 'list', '--label', LABEL, '--state', 'open', '--json', 'number', '--jq', '.[0].number'], dry)
    num = num if code == 0 else ''
    if new:
        gh(['label', 'create', LABEL, '--color', 'C28100', '--description', 'The calendar robot is running but off its normal pattern'], dry)
        if num: gh(['issue', 'comment', num, '--body', body(open_items, run_url, False)], dry)
        else: gh(['issue', 'create', '--label', LABEL, '--title', TITLE, '--body', body(open_items, run_url, True)], dry)
        print('Robot health: told Raph about %s.' % ', '.join(new))
    elif num and not open_items:
        gh(['issue', 'close', num, '--comment', 'The calendar robot is back to its normal pattern. Nothing else to do.\n\nLatest run: ' + run_url], dry)
        print('Robot health: back to normal, issue closed.')
    else:
        print('Robot health: %d open, nothing new.' % len(open_items))

if __name__ == '__main__':
    try: main()
    except Exception as ex:
        print('Robot health note skipped (%s).' % type(ex).__name__)
    sys.exit(0)
