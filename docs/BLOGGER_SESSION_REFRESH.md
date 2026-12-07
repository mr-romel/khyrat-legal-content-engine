# Refresh the Blogger browser session

The stored GitHub Actions session for the Blogger editor has expired. The last diagnostic showed Google's account chooser with the Blogger account marked **Signed out**. Do not share passwords, cookies, or the base64 session value in chat.

## On a trusted computer

1. Open the repository locally and install its browser dependencies:

   ```bash
   python -m pip install -r requirements-browser.txt
   python -m playwright install chromium
   ```

2. Run:

   ```bash
   python scripts/capture_blogger_session.py
   ```

3. A Chromium window opens. Sign in to the Google account that owns the Blogger blog, complete any verification, then return to the terminal and press Enter.
4. The script saves:
   - `generated/blogger/browser-state.json`
   - `generated/blogger/browser-state.b64`

   Both files are excluded from Git by `.gitignore`.

## Update the GitHub secret

1. Open the repository on GitHub.
2. Go to **Settings → Secrets and variables → Actions**.
3. Edit the existing secret named `BLOGGER_UI_STORAGE_STATE_B64`.
4. Paste the complete contents of `generated/blogger/browser-state.b64` into the secret value and save.
5. Do not commit the files, paste the value into chat, or send it by email.

## Resume the paused Blogger tasks

After the secret is refreshed:

1. Open **Actions → Blogger Search Identity Settings → Run workflow** to update and verify the blog title and description.
2. The search-description backfill can then be triggered by updating `.github/BLOGGER_SEARCH_DESCRIPTION_BACKFILL_RUN_NOW` with a new timestamp/trigger line. Its workflow backs up the old values and verifies each saved description.
3. The archive image-repair workflow runs in bounded batches after a successful quality check and on its scheduled cadence.

The workflow will explicitly report authentication failure if the session expires again; it will not claim that settings or search descriptions were saved.
