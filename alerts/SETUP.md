# Email alerts: setup (about 10 minutes, once)

Who: someone signed in as **youthsports@borp.org** in Google, and someone who can change GitHub settings for `youthsports-pixel/borp-calendar`.

Claude never types the token. You make it and paste it in two places yourself.

## 1. Make a token

Make a long random password, 40 characters or more, letters and numbers only. A password manager's "generate password" works. Keep it open for steps 2 and 4. Don't email or chat it.

## 2. Create the Apps Script

1. Signed in as youthsports@borp.org, go to https://script.google.com and click **New project**.
2. Name it `BORP calendar alerts`.
3. Delete what is in `Code.gs` and paste all of `alerts/apps-script.gs` from this repo.
4. Click **Save**.
5. Click the gear (**Project Settings**). Under **Script Properties**, click **Add script property**:
   - Property: `ALERT_TOKEN`
   - Value: the token from step 1
   - Click **Save script properties**.

## 3. Deploy it as a web app

1. Click **Deploy**, then **New deployment**.
2. Next to "Select type", click the gear and pick **Web app**.
3. Description: `Calendar alerts`.
4. Execute as: **Me (youthsports@borp.org)**.
5. Who has access: **Anyone**. (The token is the lock. Without it, the script sends nothing.)
6. Click **Deploy**. Google asks you to allow the script to send email as you. Allow it.
7. Copy the **Web app URL** (it ends in `/exec`).

## 4. Add two GitHub Secrets

In GitHub: the repo, **Settings**, **Secrets and variables**, **Actions**, **New repository secret**.

- Name `ALERT_URL`, value: the Web app URL from step 3.
- Name `ALERT_TOKEN`, value: the token from step 1.

## 5. Test it (goes to youthsports@borp.org, not Molly)

1. In GitHub: the repo, **Actions** tab, **Send test alert**, **Run workflow**, then the green **Run workflow** button.
2. Within a minute, youthsports@borp.org gets an email called "[TEST] Website calendar alert test" from "BORP website calendar".
3. If the run shows a red X, open it. "not set up yet" means a secret is missing or misspelled. "denied" means the token in GitHub and in Script Properties are not the same.

Real alerts go to Molly only after this works. Nothing else changes when you send a test.

## Good to know

- Real alerts go only to molly@borp.org. Test alerts go only to youthsports@borp.org. To change either, edit `TO` or `TEST_TO` at the top of the script and deploy a new version.
- At most 10 emails a day.
- To turn alerts off: delete the `ALERT_URL` secret. Runs keep working, and the GitHub issue still opens.
- Weekly warnings email (Monday 9 AM Pacific, only when there were warnings): goes to Molly, plus the address in the Script Property `WEEKLY_CC` if you add one (Project Settings, Script Properties). That address is not in this repo on purpose.
- To test the weekly email without emailing Molly: Actions tab, **Send test alert**, **Run workflow**, pick **weekly**.
- If you change the script, use **Deploy**, **Manage deployments**, edit, **New version**, so the URL stays the same.
