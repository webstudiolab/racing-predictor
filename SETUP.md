# Setting up Racing Predictor

These are the one-off steps to get the system running. They're written for a Mac. Each step only needs doing once.

## 1. GitHub repository
1. Create a free GitHub account if you don't have one.
2. Create a **public** repository called `racing-predictor`. It must be public, because scheduled workflows on public repositories are free and unlimited. No data, models or keys are ever stored in it.
3. Push this code to it (`git push origin main`).

## 2. Cloudflare R2 storage
1. Create a free Cloudflare account and open **R2**.
2. Create a bucket called `racepred`. Leave it private.
3. Create two R2 API tokens:
   - **Object Read and Write**, limited to the `racepred` bucket. GitHub uses this one.
   - **Object Read only**, limited to the `racepred` bucket. The dashboard uses this one.
4. Write down your **Account ID** (shown on the R2 overview page) and both pairs of keys.

## 3. GitHub secrets
In the repository go to **Settings → Secrets and variables → Actions → New repository secret** and add:

- `R2_ACCOUNT_ID`
- `R2_ACCESS_KEY_ID` (from the read and write token)
- `R2_SECRET_ACCESS_KEY` (from the read and write token)
- `R2_BUCKET` set to `racepred`

All four are required. In GitHub Actions the jobs never fall back to local storage: if any of them is missing, every job fails at once with `Missing R2 secret: <name>`, before it contacts Racing Post.

Optional:
- `RACINGAPI_USER` and `RACINGAPI_PASS`: a free account at The Racing API. If its free cards include prices, they become the live price source.
- `RP_EMAIL` and `RP_PASSWORD`: not used. The current rpscrape version has no Racing Post login (see DECISIONS.md).

## 4. Start the workflows
1. Open the **Actions** tab and enable workflows if GitHub asks.
2. Choose **daily → Run workflow** (leave **force** ticked). Manual runs skip the time check and run straight away. The first manual run also records whether Racing Post can be reached from GitHub's servers (Probe F).
3. You can also start **backfill** by hand. After that the Cloudflare Worker (section 4a) starts it every two hours.
4. Check the **Data status** page once step 5 is done.

## 4a. Cloudflare Worker scheduler
GitHub's own schedules start jobs hours late, so a small Cloudflare Worker (`worker/`) starts them on time: daily at 08:07, backfill every 2 hours and retrain on Sunday night, all in London time. The live price refresh is **off** for now (`price_refresh_enabled: false` in `config.yaml`, and `PRICES_ENABLED = false` in `worker/src/schedule.js`), because Racing Post's forecast prices barely move. To turn it back on, set both to true, then run `npx wrangler deploy` from `worker/`. It then runs every 15 minutes from 10:00 to 22:30; it has no GitHub schedule. Daily, backfill and retrain keep a slow GitHub schedule as a fallback.

1. **Make a GitHub token.** On GitHub go to **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**:
   - Name: `racepred-scheduler`. Pick an expiry and note the date; the Worker stops dispatching when it expires.
   - Repository access: **Only select repositories →** this repository.
   - Permissions → Repository permissions → **Actions: Read and write**. Nothing else.
   - Generate it and copy it. GitHub shows it once.
2. **Log in to Cloudflare** (a free account is enough). It opens a browser:
   ```bash
   cd worker
   npx wrangler login
   ```
3. **Store the token as a Worker secret.** Paste it when asked; it goes to Cloudflare only, never into the repository:
   ```bash
   npx wrangler secret put GITHUB_TOKEN
   ```
   If wrangler asks to create the Worker `racepred-scheduler` first, answer yes.
4. **Deploy:**
   ```bash
   npx wrangler deploy
   ```
   It should list the trigger `7,22,37,52 * * * *` and the variables `GITHUB_REPO` and `GITHUB_REF`.
5. **Check it.** Run `npx wrangler tail` and wait for the next tick (:07, :22, :37 or :52 past the hour). Each tick logs one JSON line: `"event":"dispatch"` with status 204 for each workflow started, or `"event":"github_error"` with GitHub's reply. Logs are also in the Cloudflare dashboard under **Workers & Pages → racepred-scheduler → Logs**. In GitHub's **Actions** tab, Worker runs show as *workflow_dispatch* runs. Outside racing hours most ticks dispatch nothing, and a job that is not due ends quickly with "not due".

To change the token later, run `npx wrangler secret put GITHUB_TOKEN` again. To stop the Worker, run `npx wrangler delete`, or remove the trigger in the Cloudflare dashboard.

## 5. Dashboard (Streamlit Community Cloud)
1. Sign in to Streamlit Community Cloud with your GitHub account.
2. **Create app**: choose this repository, branch `main`, main file `app/Home.py`.
3. Under **Advanced settings → Secrets**, paste the read only keys:
   ```toml
   R2_ACCOUNT_ID = "..."
   R2_ACCESS_KEY_ID = "..."
   R2_SECRET_ACCESS_KEY = "..."
   R2_BUCKET = "racepred"
   ```
4. Deploy. Then go to **Settings → Sharing**, choose **Only specific people can view this app**, and add your own email.

## 6. What to expect
- The backfill collects history newest first, 2 days per run every 2 hours: about 24 days a day, so about 3 months back to 2021 if Racing Post never blocks it. After a block it pauses for 24 hours and resumes from the blocked day; the Data status page shows progress and any pause.
- Predictions start once 6 months of history exist. Until the backfill finishes, models are marked **provisional**, retrained every week as history arrives, their health shows amber and every dashboard page shows a provisional banner.
- When the backfill finishes, a full retrain runs on its own. After that, a retrain runs every Sunday night.
- Racing Post racecards only carry a forecast price, not live odds. Unless The Racing API supplies prices, the dashboard says **No live price source**.

## 7. If the dashboard shows "Racing Post is blocking the cloud runner"
Switch to Mac mode, which runs the same jobs on your Mac every 15 minutes:
1. Install Python 3.12 if needed: `brew install python@3.12`.
2. From the repository folder run `mac/install_mac_mode.sh`. It also installs `libomp`, which LightGBM needs on macOS.
3. Create `.env` in the repository folder with the **read and write** R2 keys (the installer prints the exact lines).
4. In **System Settings → Battery** (or Energy), stop the Mac sleeping while it's on power during racing hours (10:00 to 22:30).
5. In GitHub **Actions**, disable the `daily`, `prices` and `backfill` workflows (open each one, then **… → Disable workflow**). Leave `retrain` and `ci` on.

Logs are written to `~/Library/Logs/racepred/`. To remove Mac mode, run the command the installer prints at the end.

## 8. Failure emails
GitHub emails the repository owner when a scheduled workflow fails, as long as Actions notifications are turned on in GitHub **Settings → Notifications**.

## Running locally
```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
brew install libomp                                    # LightGBM on macOS
.venv/bin/python -m racepred.cli probe                 # build probes, writes DECISIONS.md
.venv/bin/python -m racepred.cli backfill-range --start 2026-11-01 --end 2026-11-02   # keep manual ranges small
.venv/bin/python -m racepred.cli retrain --provisional
.venv/bin/python -m racepred.cli predict --date 2026-12-18
.venv/bin/streamlit run app/Home.py
```
With no R2 keys, everything is stored under `./data`. Setting `RACEPRED_SOURCE=fake` uses synthetic data instead of Racing Post.

Tests: `.venv/bin/python -m pytest -q`. pytest never reads `.env` and always uses local storage in a temporary folder that it deletes afterwards, so it never touches `./data` or the R2 bucket. The three R2 storage tests run only with `RUN_R2_TESTS=1 .venv/bin/python -m pytest -q tests/test_storage.py`. They take the R2 keys from the shell or `.env`, work under `pytest-racepred/<run>/` in the bucket (`R2_TEST_PREFIX` changes the folder), and delete what they write.

Racing Post blocked this Mac with HTTP 406 after about 7 days of backfill (see DECISIONS.md, Phase 9). A blocked run stops by itself, all backfill pauses for 24 hours (even `--force` does not lift it), and it then resumes from the blocked day. Do not shorten rpscrape's pacing or raise `days_per_run` to go faster. After a parser fix, `racepred.cli reparse --start --end` rebuilds the clean tables from the stored raw files without scraping again.
