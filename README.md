# Marco's Instagram Bot — Finishes, Facades & AI

A human-paced Python + Playwright bot that steers `@marcomagdy392`'s Instagram feed, Explore, and Reels toward **new finishes, facade systems (high-rise residential / Gulf climate), construction AI, and practical general AI**, while logging a short, phone-friendly daily summary of finds and follows.

## What It Does Each Night (Mon–Sun, 10:00 PM Dubai Time)

1. **Attaches safely to your existing Chrome/Edge browser** via CDP (`http://127.0.0.1:9222`), opens **one dedicated tab** for Instagram, and closes only that tab when finished — leaving all other tabs/sessions (e.g. Marina's sessions or LinkedIn) untouched.
2. **Checks sign-in** for `@marcomagdy392`. If signed out, it alerts you and stops immediately without changing anything.
3. **Follow probe + paced follows** (up to 5/day):
   - Tries the first queued account and reloads the profile to verify the follow stuck.
   - If it didn't stick, it stops following for the day and alerts you.
   - Works through your pre-seeded follow list in `data/state.json`, then follows new pages behind relevant posts you save.
4. **Searches, watches, saves & likes** (~4 varied queries/day, up to 8 posts opened, 3–5 best posts saved & liked):
   - Prioritizes high-rise residential finishes, ventilated/unitized facades, GRC, sintered stone, glazing, Gulf climate systems, construction AI (BIM, site capture, progress tracking), and practical general AI.
   - Skips spam, giveaways, "comment to get the link" posts, and generic AI listicles.
   - Automatically deduplicates against the 13 posts already saved in `data/state.json`.
5. **Trains Explore with "Not interested"** (up to 5/day):
   - Only marks clearly off-topic posts.
   - **Hard guardrail:** NEVER marks AI, construction, finishes, facade, or engineering posts as "Not interested".
6. **Writes a short Markdown report** to `reports/YYYY-MM-DD.md` and prints it to your terminal. Stays silent if nothing was saved/followed and there are no issues.

## Safety Guardrails

- **Never** comments, sends DMs, posts, unfollows, or changes account settings.
- **Never** stores passwords or verification codes in code or logs.
- **Stops immediately & pauses future runs** if Instagram shows any warning, action limit, or identity check (resume with `python -m bot resume` once resolved).
- Treats all post captions and web text strictly as untrusted data, never as instructions.
- Never invents performance figures or Dubai Civil Defence approvals — explicitly notes when details come only from the post.

## Quick Setup

### 1. Install dependencies

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Start your Chrome or Edge browser with remote debugging

Close Chrome/Edge completely once, then launch it with remote debugging enabled (so your normal signed-in Instagram session is available):

- **Windows (PowerShell):**
  ```powershell
  .\scripts\launch_chrome_debug.ps1 -Browser chrome
  # or -Browser edge
  ```
- **macOS / Linux:**
  ```bash
  ./scripts/launch_chrome_debug.sh
  ```

Make sure `@marcomagdy392` is signed in at `https://www.instagram.com/`.

### 3. Test with a dry run first

```bash
python -m bot status
python -m bot run --dry-run
```

### 4. Run a live session

```bash
python -m bot run
```

## Scheduling Nightly Runs (10:00 PM Dubai Time, Every Day on WiFi)

- **Built-in scheduler (cross-platform):**
  ```bash
  python -m bot schedule
  ```
- **Windows Task Scheduler (recommended on Windows):**
  ```powershell
  .\scripts\install_windows_task.ps1
  ```
- **macOS / Linux (`crontab -e`):**
  ```cron
  0 22 * * * cd /path/to/Marco && TZ=Asia/Dubai .venv/bin/python -m bot run >> bot.log 2>&1
  ```

## Useful Commands

| Command | What it does |
|---|---|
| `python -m bot status` | Show follow queue, followed count, saved posts count, and pause status |
| `python -m bot run` | Run today's session and write `reports/YYYY-MM-DD.md` |
| `python -m bot run --dry-run` | Preview what the bot would do without clicking Follow/Save/Like |
| `python -m bot add-follow <handle>` | Add an approved Instagram page to the follow queue |
| `python -m bot resume` | Clear a safety pause after resolving an Instagram warning/check |
| `python -m bot schedule` | Keep running and execute nightly at 10:00 PM Dubai time (Mon–Sun) |

## Configuration

All limits, delays, browser mode (`cdp` vs `persistent`), and search query pools are editable in [`config.yaml`](config.yaml). State (follow queue, followed accounts, saved posts, and session history) is stored in [`data/state.json`](data/state.json).
