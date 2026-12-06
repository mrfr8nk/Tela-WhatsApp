# Tela for WhatsApp (v3.1)

Tela's agent (app builder, shell, browser, memory, skills, scheduler, Gemini vision) running on the **official WhatsApp Business Cloud API**.
Only the Telegram layer was replaced; the agent itself is unchanged. 125 tests pass without any API keys or Meta account.

## Telegram feature -> WhatsApp version
| Telegram | WhatsApp |
|---|---|
| Chat with the agent, tools, builder, memory, skills | Same |
| Photos, documents, PDFs, voice notes, video in | Same (voice notes are transcribed, images analysed by Gemini). Replying to an earlier photo/file brings that file back in |
| Files and images out (`send_media`) | Same; JPEG/PNG up to 5 MB as image, MP4 up to 16 MB, audio up to 16 MB, anything else or bigger (up to 100 MB) as a document |
| Slash commands + Telegram command menu | `/help /stop /plan /projects /ps /tasks /notes /mode /id /reset /tools /skills /agent /gemini` still work. Send **menu** for a tap-able list; `stop` and `help` work without the slash |
| `ask_user` inline buttons | Reply buttons (up to 3 options) or a pick-list (4-6); typing the option or its number also works |
| Live status message that edits itself | WhatsApp cannot edit messages, so: typing indicator, then a few sparse progress messages only on long tasks (first after 15 s, max 6) |
| Reminders / scheduled tasks | Same, but see the 24-hour rule below |
| Groups, forum topics | Not supported (the Cloud API is 1-to-1 here); group settings were removed |
| Telegram id as owner | Your WhatsApp number (digits only, with country code) in `OWNER_IDS`; send `/id` to see yours |

## WhatsApp setup (one time, about 15 minutes)
1. Go to **developers.facebook.com > My Apps > Create App**, type *Business*. Add the **WhatsApp** product. Meta gives you a free test number and lets you add up to 5 recipient numbers; for real users add your own number and finish business verification.
2. **API Setup** page: copy the **Phone number ID** -> `WA_PHONE_NUMBER_ID`.
3. **App settings > Basic**: copy the **App secret** -> `WA_APP_SECRET`.
4. **Token**: the temporary token expires in 24 h. For a permanent one: Business Settings > Users > **System users** > add one (Admin) > assign your app and WhatsApp account > Generate token with `whatsapp_business_messaging` and `whatsapp_business_management` -> `WA_ACCESS_TOKEN`.
5. Choose any secret string for `WA_VERIFY_TOKEN`.
6. Deploy the bot (below) so it has a public **https** URL, then in **WhatsApp > Configuration** set Callback URL `https://YOUR-HOST/webhook` and the same verify token, click *Verify and save*, and **subscribe to the `messages` field**.
7. Message the number from WhatsApp. Send `/id`, put the number in `OWNER_IDS` (e.g. `263771234567`), restart.

Locally you can test with `python bot.py` plus a tunnel (`cloudflared tunnel --url http://localhost:8080` or ngrok) for the callback URL.

## Run
```
cp .env.example .env      # fill the WA_* values, AGNES_API_KEYS, GEMINI_API_KEYS
pip install -r requirements.txt
python bot.py             # dev server on $PORT (default 8080)
# production: ONE worker (chat sessions, shells and the scheduler live in the process), threads for concurrency
gunicorn -w 1 --threads 32 -b 0.0.0.0:8080 "bot:create_app()"
```
The bot refuses to start without `WA_ACCESS_TOKEN`, `WA_PHONE_NUMBER_ID`, `WA_VERIFY_TOKEN` and `WA_APP_SECRET`. Every webhook call must carry a valid `X-Hub-Signature-256`; unsigned calls are rejected (the agent can run code, so this matters). `WA_ALLOW_UNSIGNED=1` exists for local tests only.

## WhatsApp rules the bot handles for you
- **24-hour window.** Free-form messages are only allowed within 24 h of the user's last message. Outside it, reminders and scheduled-task results are **queued and delivered the moment the user writes again**. To also *reach* them, create a message template in Meta (category Utility, body such as `Reminder: {{1}}`), get it approved and set `WA_REMINDER_TEMPLATE=<name>` (and `WA_REMINDER_LANG`); the bot then sends a short template nudge.
- **Retries and duplicates.** Meta redelivers a webhook until it gets a 200, so every message id is de-duplicated (survives restarts). Messages older than `WA_STALE_SECONDS` (default 15 min), redelivered after downtime, are ignored so old requests are not replayed.
- **Order and interrupts.** Each person's messages run strictly in order; `stop` and button taps are handled immediately even while a long task runs.
- **Rate limits.** Messages to one person are spaced `WA_MIN_GAP` seconds apart; 429/pair-rate-limit/5xx errors are retried with backoff.
- **Formatting.** Markdown is converted (`**bold**` -> `*bold*`, headings -> bold, tables -> code blocks, links -> `text (url)`); answers over ~3500 characters are split without breaking code blocks.
- **Usernames (BSUIDs).** Meta can send a business-scoped user id instead of a phone number for people who use a WhatsApp username. The bot handles both and maps a BSUID to the phone number once both have been seen. If you rely on `OWNER_IDS`/`ALLOWED_NUMBERS` for such a person, list their BSUID too (`/id` shows it).
- **Cost.** Replies inside the window are free of conversation charges; template messages are billed per Meta's current pricing.

`WA_GRAPH_VERSION` defaults to `v23.0`; bump it when Meta retires that version.

## Deploy on Render (Docker + paid Web Service + disk)
1. Push this folder to a Git repo. 2. Render: New > Blueprint > pick the repo (uses `render.yaml`).
3. Fill the secret env vars when prompted. Your webhook URL is `https://<service>.onrender.com/webhook`. The disk is mounted at `/data` (`DATA_DIR`): chat memory, workspaces, the WhatsApp state database and tools made by the agent survive deploys. Free web services sleep and lose files, and would miss webhooks.
- Docker installs the CLI tools (ffmpeg, git, curl, poppler, qpdf, tesseract...) and lets the bot run agent shell commands as an unprivileged user (`SANDBOX_UID`); without that a shell command could read the bot's API keys from `/proc/<pid>/environ`. All chats share that one sandbox user.
- Any host with a public https URL works the same way (Railway, Fly.io, a VPS behind Caddy/nginx).

---


## What's new in v3.1: senior web-design skills

- **3 new skills** the agent loads on UI work: `web-design` (art direction, design tokens, 11 section patterns, motion, accessibility, anti-generic checklist), `react-vite` (Vite + React 19 + TS + Tailwind v4 + TanStack Router/Query/Table/Form, shadcn-style components) and `design-review`.
- **React Bits** (reactbits.dev, 200+ animated components/backgrounds): skill `react-bits` with the exact component catalog, install command (`npx shadcn@latest add https://reactbits.dev/r/<Name>-TS-TW`), pairing by art direction and performance/accessibility rules. The template ships `components.json` so the CLI works.
- **`project(new, template=react-vite)`**: a designed editorial starter (tokens in `src/index.css`, Button/Reveal/Section primitives, hero, bento features, work grid fed by TanStack Query with skeleton/error/empty states, process, CTA, contact form with validation, 404, SEO basics, WhatsApp/tel links). Files live in `agent/template_files/react-vite/`.
- **`preview(action=review)`**: screenshots at 390/820/1440 px + automated checks (horizontal overflow, WCAG contrast, tap targets, alt/labels, h1, fonts, JS errors) + a 0-100 score + a critique prompt for the vision model (`analyze_file`). The agent loops fix -> review, max 3 rounds.
- **Honest limits:** the React template was checked statically (imports vs package.json, tests) but not `npm install`-ed or built where I developed it (no npm access there). First run on your server: ask the bot to build a React site; if `npm install`/`npm run check` reports a version problem, the bot fixes it. The automated score only catches objective issues; taste still comes from the vision critique.

## What's new in v3

**Why requests took 2 to 10 minutes, and what changed.** The old loop waited up to 90 s for each model reply and retried
up to 4 times, so one stuck step could burn 6+ minutes, and every step re-sent ~4k tokens of tool schemas.
- Responses are **streamed**: a stalled model is detected after 35 s of silence (`MODEL_IDLE_TIMEOUT`), retries are capped at 2, and one
  step can never exceed 100 s (`MODEL_STEP_BUDGET`). If the provider rejects streaming it falls back automatically.
- Each step sends only the **tools the request needs** (browser/builder/schedule groups are added by keyword or once used), so the
  prompt is smaller. The clock moved to the end of the prompt so the static prefix stays cache-friendly.
- **`delegate`** runs up to 4 sub-agents in parallel (research several sites, build independent parts): wall-clock = slowest, not the sum.
- The status message now shows a live **elapsed timer** and the plan, appears only if the turn takes more than 2.5 s, and the turn
  budget is 10 min (`AGENT_MAX_SECONDS`): it checkpoints and "continue" resumes instead of grinding on silently.

**Owner access control: `/mode`.** Owner-only (ids in `OWNER_IDS`, or the `admins` in config.json; send `/id` to see yours).
- `/mode sandbox` (default): workspace-only files, unprivileged user, stripped environment, guarded shell.
- `/mode unrestricted`: any path, any command as the bot's user with the bot's environment, no guard except catastrophic commands
  (`rm -rf /`, mkfs, shutdown...) which still ask for confirmation, browser may reach internal hosts and run JS.
- It applies **only to messages sent by an owner**. Anyone else (including group members while the owner has it on) stays sandboxed,
  scheduled tasks stay sandboxed, and owner shell sessions are kept separate from sandboxed ones. The setting survives restarts.
- Unrestricted means the agent can read the bot's own secrets (`.env`). Use it deliberately, in a private chat.

**Web agent: `browser` tool.** Real headless Chromium (JavaScript, cookies, logins persist per chat) running in an **isolated subprocess**
(unprivileged user, clean env). The agent reads a numbered list of the page's buttons/links/inputs and acts on them: `open`, `click`, `type`,
`fill` (many fields + submit in one call), `select`, `press`, `scroll`, `extract` (links/text/tables/html), `screenshot`, tabs, downloads.
`analyze` is a full site audit: SEO, accessibility, security headers, performance, tech stack, JS errors and broken links.
Safety: private/internal addresses and non-http schemes are blocked (SSRF filter on every request) except servers the agent started itself;
page text is labelled untrusted; the agent is told to confirm irreversible actions with `ask_user`, never solve CAPTCHAs and never store credentials.

**More agentic.** `ask_user` shows tap-able buttons and waits (WhatsApp reply buttons, or a pick-list for 4-6 options; typing the option works too); `delegate` for parallel
sub-agents; plus everything from v2 (plan, parallel read-only tools, builder, `/stop`, notes, schedule).

Tests: `python -m pytest tests -q` (125 tests; the model is scripted, the browser tests run a local site).

# The agent (unchanged from Tela v3.1)

Agent loop (Agnes) + Gemini vision, file/web/shell tools, skills, self-made tools, uploads, and an **app builder**.

## What's new in this version
**Faster, stateful shell.** One persistent bash session per chat. Measured: raw process spawn is ~1.5 ms either way, so the
win is not spawn time. It is fewer model round trips (each one costs seconds): `cd`, `export`, venvs and functions carry over so
the agent stops re-typing setup, steps can be chained, and independent read-only tool calls run in parallel. Also fixed: a command
that left a background child holding the pipe stalled the old shell ~2 s (now 0.3 s, and `&`/`nohup` are refused with a pointer to
the `process` tool). Long output keeps head + tail, and a timeout or `/stop` kills only that command (the session restarts in the
same folder).

**More agentic loop.**
- `update_plan`: a live checklist shown in the status message; the agent is nudged if it tries to stop with its plan unfinished.
- Parallel tool calls: consecutive read-only calls (read_file, grep, glob, web_*, analyze_file) run concurrently.
- Repeat-call detection, 40 steps and a 25 min budget per message, `/stop` to interrupt, in-turn output compaction so long builds stay cheap.
- `grep` / `glob` for code search; `edit_file` takes several edits atomically; `write_file`/`edit_file` report Python/JSON syntax errors at once.
- `notes` (persistent, survives `/reset`) and `schedule` (reminders, one-off or recurring agent tasks).

**Builder.** `project` (templates: static, flask, fastapi, express, cli, telegram-bot, whatsapp-bot; git snapshots + safe restore; check; export zip;
Dockerfile/render.yaml), `process` (dev servers with auto port, logs, stop), `preview` (public https link via cloudflared quick tunnel;
headless-browser screenshots the agent can inspect and send). Playbook: `skills/builder/SKILL.md`.

Commands: /stop /plan /projects /ps /tasks /notes (plus the old ones).

Tests: `python -m pytest tests -q` (no API keys or Meta account needed; the model is scripted).


## CLI tools (ffmpeg, git, curl, ...)
- Replit: `.replit` already lists them under nix packages (nothing to download at runtime).
- Elsewhere: install them with your OS package manager. If `ffmpeg` is missing the bot installs a bundled static
  build via pip (`imageio-ffmpeg`) into `bin/` on startup (disable with `AUTO_SETUP_TOOLS=0`).
- `python scripts/setup_tools.py` prints what is available and what is missing. `bin/` is first on the agent's PATH,
  so you can drop any static binary there.

## Talking to the user from shell scripts
Inside any shell command the agent can run `say "ffmpeg found, converting"` (or `echo "::say:: ..."`;
Python: `print("::say:: ...")`). Those lines are sent to the chat immediately while the command runs
(max 10 per command) and removed from the output the model sees.

## Building apps (how it feels)
"Build me a landing page for a barbershop in Harare" -> plan -> scaffold -> real code -> tests -> run -> screenshot check ->
fix -> snapshot -> you get a temporary public link + a zip. Follow-ups ("make the header darker, add a pricing section") edit the
same project. Public links need `cloudflared` (installed by the Dockerfile) and expire after an hour; screenshots need Chromium
(Dockerfile installs it; skip with `--build-arg WITH_BROWSER=0`). Servers stop when the bot restarts.

## Safety
Shell commands run as an unprivileged user in Docker; dev servers, screenshots and tunnels do too. `agent/guard.py` blocks sudo, system package managers, curl|sh, scanners, etc., and requires `confirmed=true`
for `git push` / risky `rm -r`. It is a seatbelt, not a sandbox: run the bot in a container for real isolation.
The prompt rules live in `agent/prompt.py`.

## Cost control (Agnes has no auto model switching, so the bot does it)
Agnes picks the model strictly by ID and limits are per *request* (free: ~30 RPM public / ~20 effective), and every agent
step is a request that re-sends the system prompt + all tool schemas + history. So:
- Simple messages (short, no URL/file/search/action words) go to `AGNES_FAST_MODEL` (default `agnes-1.5-flash`) with
  no tools and a tiny prompt: 1 request. If it needs tools it replies `ESCALATE` and the full agent (`AGNES_MODEL`)
  takes over. If the fast model errors, routing pauses for 10 minutes and everything uses the full agent.
- `/agent <text>` always uses the full agent. `AGNES_ROUTER=0` turns routing off. `/tools` shows routing counters.
- Tool outputs from earlier turns are shortened before being re-sent (stored history stays intact).

## Several API keys / fewer 429s
- `AGNES_API_KEYS=k1,k2,k3`: keys are used round-robin. A 429 puts that key on cooldown (Retry-After if given) and the
  request moves to the next key; 401/403 disables a key; 5xx is retried; if every key is briefly cooling it waits.
- Gemini vision: `GEMINI_VISION_MODELS` is a fallback chain (default `gemini-2.5-flash, gemini-3.5-flash-lite,
  gemini-3.1-flash-lite`). A model that returns 429 / 404 / 5xx is skipped for a while; every model has its own quota.
  Identical file+question pairs are cached so they are never sent twice. Google counts limits per *project*, so
  extra `GEMINI_API_KEYS` only help if they come from different Google Cloud projects.

