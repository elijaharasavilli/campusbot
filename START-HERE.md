# START HERE: CampusBot v4 on your laptop, then on the cloud (+ WhatsApp)

Total time: about 20 minutes for Telegram, plus about 40 minutes for WhatsApp (Part E, optional). Everything is free.

> **Your bot runs on Render now?** Then updating is: unzip over `C:\Projects\campusbot` (as below), then
> `git add .`, `git commit -m "update"`, `git push`. Render redeploys by itself in about 2 minutes.
>
> **Upgrading from v3.x?** Stop the bot (Ctrl+C), then in PowerShell:
> `Expand-Archive -Path "$HOME\Downloads\CampusBot-v3.2.zip" -DestinationPath C:\Projects -Force`
> (extract to `C:\Projects`, NOT into `C:\Projects\campusbot`), then `python -m campusbot`. The log must say 3.2.0.
>
> **Upgrading from v2?** Stop the bot (Ctrl+C), unzip v3 **over** `C:\Projects\campusbot` (replace all files; your
> `.env` and `campusbot.db` are not in the zip, so they stay). Then `.venv\Scripts\activate`,
> `pip install -r requirements.txt`, `python -m campusbot`. The database upgrades itself. Jump to step 4.

> ⚠️ Never paste your **bot token**, **Neon connection string**, **Gemini key** or **Groq key** in chats,
> screenshots or GitHub. They live only in `.env` (laptop) and Render's Environment page (cloud).

---

## Part A: run it on your laptop (10 min)

### 1. Get your bot token and your ID
1. In Telegram, open **@BotFather** → `/newbot` → pick a name and a username ending in `bot`.
   Copy the **token** (looks like `123456789:AAF...`).
2. Open **@userinfobot** → Start. Copy your **Id** number.

### 2. Install
Unzip to `C:\Projects\campusbot`, then in **PowerShell**:

```powershell
cd C:\Projects\campusbot
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
notepad .env
```

In Notepad, fill in the following, then save and close:

```
TELEGRAM_BOT_TOKEN=123456789:AAF...your token...
ADMIN_IDS=your id number
COLLEGE_NAME=Your College Name   (only the first college's name; rename any college later with /renamecollege)
GEMINI_API_KEY=your Gemini key
GROQ_API_KEY=your Groq key
```

Leave `DATABASE_URL` and `WEBHOOK_URL` empty on the laptop. The two AI keys are optional: without them the bot
still works, but it can't read photos or use AI search.

### 3. Start it
```powershell
python -m campusbot
```
You should see `logged in as @your_bot`. Keep this window open while you test (Ctrl+C stops it).

### 4. Test it in Telegram
1. Open your bot → **Start**. You see the menu and "🛠 You are 👑 Owner".
2. Send any PDF with a caption like `CN question bank unit 1-5 #qb #sem5`.
   You get a ✅ Saved card with a share link.
3. Type `cn qb`. Your file appears; tap it and the PDF arrives.
4. From a friend's phone: Start → type `cn qb` → tap. Now it works for students too.
5. Try `/stats`, `/recent`, `/missing`, `/adminhelp`.
6. **Check the AI:** send `/aistatus`. You should see ✅ for Embeddings, the chat models and Photo reading.
   If anything shows ❌, send me a screenshot of that message (it shows the reason, never your key).
7. **Try the v3 features** (use a friend's phone as the student):
   - Student: Start → sends their ID `24JUCS224` → taps their section. Done, that's the whole setup.
   - Student: type `வினா வங்கி` (Tamil) or `ప్రశ్న బ్యాంక్` (Telugu). The reply comes in that language.
   - You: `/invite cr 3rd year CSE-B` → send the link to the friend → they open it → they're a CR now.
     `/team` shows everyone. `/removerole 24JUCS224` takes it back.
   - The CR sends a PDF with `CN unit 2 notes #notes` → it's saved for 3rd year CSE-B → they tap
     **📣 Send to 3rd year CSE-B**. Only students of that class get it.
   - `/notice CIA 1 postponed to Monday` (add `#all` as owner/dean for everyone).
   - Upload a seating plan with `#seating` → tap **🪑 Tell each student their seat**. Each student gets their own room.
   - `/deptcode AD ADS` so IDs like `24JUAD015` mean the ADS department. Do this once for every department code.
8. **Try the v2 features:**
   - Send a **photo** of any printed notice with the caption `test notice #circular`. The bot says
     "Reading its text with AI", then shows how many characters it read.
   - Upload a seating plan (PDF or photo) with `#seating`, then type a roll number that's in it. You get the room.
   - `/alias cd computer design`, then search `cd qb`.
   - `/profile`: pick your branch and year.
   - `/studentview`: see exactly what students see. Send it again to switch back.
   - `/ask what are the topics in cn unit 3?` after uploading some notes (needs both AI keys).
   - Upload a file with the same title as an existing one: it says "Replaces #…".
9. **Search benchmark** (optional, for your resume):
   ```powershell
   python evals/search_eval.py          # no AI: about 29/30
   python evals/search_eval.py --ai     # all 4 layers with your keys
   ```

Category hashtags: `#qb #pyq #seating #tt #syllabus #notes #lab #circular #results`.
Without a hashtag, CampusBot guesses from the title (for example "seating plan" goes to Exam Seating).

---

## Part B: put the code on GitHub (3 min)

Create a new **public** repo named `campusbot` on github.com (no README), then:

```powershell
cd C:\Projects\campusbot
git init
git add .
git status
```

**Check `git status`:** `.env`, `.venv` and `campusbot.db` must NOT be listed (`.gitignore` hides them).

```powershell
git commit -m "CampusBot v1: search-first Telegram library for college files"
git branch -M main
git remote add origin https://github.com/elijaharasavilli/campusbot.git
git push -u origin main
```

GitHub Actions runs 222 tests on SQLite and again on Postgres (including chaos tests of the AI layer with ChaosLLM).
Wait for the green tick.

---

## Part C: run it 24/7 on the cloud (7 min)

### 1. Free database (Neon)
**neon.tech** → sign up with GitHub → **New project** `campusbot`, region **Singapore** → copy the
**connection string** (starts with `postgresql://`, ends with `sslmode=require`).

### 2. Render
1. **Stop the laptop bot first** (Ctrl+C). Only one copy of the bot can run at a time.
2. **render.com** → **New → Blueprint** → pick the `campusbot` repo → it reads `render.yaml`.
3. Fill in the secret values:
   - `TELEGRAM_BOT_TOKEN`: your token
   - `ADMIN_IDS`: your ID
   - `DATABASE_URL`: the Neon string
   - `COLLEGE_NAME`: the first college's name (more colleges are added inside the bot with /addcollege)
   - `GEMINI_API_KEY` and `GROQ_API_KEY`: your AI keys
   - the five `WHATSAPP_…` / `STORAGE_CHAT_ID` values: leave empty for now (Part E)
4. Click **Apply** and wait for "Live".
5. Open `https://<your-service>.onrender.com/health`. It should show `{"ok": true, ...}`.
6. Test in Telegram again. Note: files you uploaded on the laptop were saved in the laptop's database, so upload
   them again on the cloud version.

### 3. Keep it awake (free)
Render's free plan sleeps after 15 minutes without visits. The first message after sleeping still arrives, but
the reply can take up to a minute. To keep it awake:

**cron-job.org** → sign up → **Create cronjob** → URL `https://<your-service>.onrender.com/health` →
every **10 minutes** → Save.

---

## How your own AI keys are used (all free tiers, nothing from Claude)

The bot runs on YOUR laptop or YOUR Render service and calls only the two keys in your `.env`:
`GEMINI_API_KEY` (Google) and `GROQ_API_KEY`. Without them the bot still works (layers 1-2 of search,
seat lookup, roles, alerts); with them it gets smarter.

| Feature | Which AI | When it runs | What students/staff feel |
|---|---|---|---|
| Meaning search (layer 3) | Gemini embeddings | once per uploaded file, then free | `dbms normal forms` finds "Unit 3 Normalization" |
| Search rescue (layer 4) | Groq first (about 1 s), Gemini backup | only when layers 0-3 aren't sure | typos and Tanglish still find the file |
| Photo / scan reading | Gemini (switches model if one is busy) | once per photo or scanned PDF | a photo of a notice becomes searchable |
| Ask mode (`/ask`) | Gemini embeddings + Groq/Gemini chat | when a student asks | answers from your notes, with the source file |
| Key points (📝 under a file) | Groq/Gemini chat | once per file and language, then cached | main points + likely exam questions |
| Voice notes (🎤) | Gemini (audio) | once per voice note | "IR ante enti?" spoken → written down → answered |
| Auto-filing uploads | Groq/Gemini chat | upload with no caption | staff just send the file; it gets a title + category |
| Notice translation | Groq/Gemini chat | one call per `/notice` | each student reads it in Tamil/Telugu/Hindi/English |
| Bus sheet reading | Gemini (switches model if busy) | once per `#bus` photo | every student gets their own bus row |
| Exam calendar | Groq/Gemini chat (plain line reader as backup) | once per exam timetable upload | `/myexams` and the 7 PM reminders know every exam date |

Ask mode finds passages with keywords first (no AI needed) and adds Gemini meaning search when the key is set,
so `/ask` still works if embeddings are slow or used up; only writing the answer needs Groq or Gemini chat.

Safety: every AI call has a time limit and a per-minute budget, failures never crash the bot (it falls back to
the non-AI way), and `/aistatus` tests each model live. Seat lookups never use AI: they read the PDF directly,
so they're instant and can't be "hallucinated".

## Automatic jobs and backups

The bot does three things by itself (India time). `/jobs` shows them; `/jobs run backup` runs one now.

- **7 PM:** every student with an exam or a seat tomorrow gets a reminder in their language.
- **Monday 9 AM:** each HOD and college admin gets the weekly report for their part of the college.
- **2:30 PM (college days):** if the day's bus sheet (`#bus` photos) isn't posted yet, admins get a reminder.
- **5 PM:** the day before a public holiday, admins are asked whether college is closed.
- **2 AM:** a backup of the whole database is sent to your private storage channel (`STORAGE_CHAT_ID`, the same
  one WhatsApp uses), or to you if it isn't set. Files themselves are safe on Telegram anyway.

To restore a backup (only if Neon ever loses your data), download the `.json.gz` from Telegram, then on your laptop:
```
python -m campusbot.backup restore campusbot-backup-2026-12-12-0200.json.gz
```
(It uses the `DATABASE_URL` in your `.env`. It refuses a database that already has files; add `--force` to replace.)

If the server is asleep at 7 PM, the reminder goes out when it wakes (until 10:30 PM), which is why the
cron-job.org ping every 10 minutes matters. Set `JOBS=off` on Render to stop all three.

## Part D: set up your college (10 min, once)

Do this in Telegram as the owner. Full details for staff are in **GUIDE.md** (send it to them).

1. **Department codes.** Student IDs look like `24JUCS224` (batch 24, college JU, department CS, number 224).
   Tell the bot what each code means, once per department:
   `/deptcode CS CSE` · `/deptcode AD ADS` · `/deptcode AM AML` … (use the real letters printed on ID cards).
2. **Sections:** `/sections A B C D` (the buttons students tap after sending their ID).
3. **Exams:** `/exams CIA 1, CIA 2, Semester`.
4. **The team, top down** (`/invite` asks the person's name, then their title, branch or class, then makes the link):
   - You: `/invite` → 🎓 College admin → their name → their title (Dean, Principal…). Send them the link.
   - The college admin: `/invite` → 🏛 HOD → name → branch (CSE, ADS…).
   - Each HOD: `/invite` → 👩‍🏫 Class teacher → name → year → section.
   - Each class teacher: `/invite` → 🙋 CR → name.
   Staff links work once and expire after 7 days. On WhatsApp, people send `join CODE` instead of opening the link.
5. **Students:** each CR or class teacher sends `/joinposter` (a QR poster for their class) or `/invite` → 🎒
   Students (a link) to the class group. Students tap it and send their ID once. That's all.
6. **More colleges (optional):** `/addcollege ABC Engineering College` → `/invite` → 🎓 College admin. That college
   gets its own files, people and settings; `/colleges` shows all of them, `/go 1` takes you back to yours.
   Up to 3 **trusted admins** can manage every college for you: `/invite` → 🛡 Trusted admin.

## Daily use

- Upload with a caption: `CIA 1 timetable #tt`. It goes to your class/department/college automatically
  (from your role). Tap **📣 Send to…** to alert them.
- Same title + same category + same class = a new version: the old file is retired automatically.
- Check `/missing` every week and upload what students are searching for. HODs/dean: teach short forms with
  `/alias cd computer design`.
- In a class group, add the bot; files shared there by staff with a `#hashtag` in the caption are saved.
- Use **the same Telegram bot** forever. Telegram file IDs belong to one bot. If your token leaks, revoke it in
  @BotFather (`/revoke`): that's the same bot, so nothing breaks.

---

## Part E: WhatsApp (optional, about 40 min, cloud only)

WhatsApp needs the cloud version (Part C) because Meta sends messages to a web address. It's free for replies:
students message the bot, and every reply within 24 hours is free. The bot never sends paid messages: alerts
only go to WhatsApp students who messaged the bot in the last 24 hours (Telegram students always get them).
That's why Telegram stays the main app, and WhatsApp is the door for students who don't have Telegram.

**What you need:** a Facebook account, and (to go live for everyone) a spare SIM number that is **not** on
WhatsApp already.

1. **Meta app.** developers.facebook.com → My Apps → **Create app** → name `CampusBot` → use case
   **Connect with customers through WhatsApp** → pick or create a business portfolio → **Create app**.
2. **Test number first.** WhatsApp → **API Setup**. Meta gives a free test number. Copy:
   - **Phone number ID** (a long number under the test number; NOT the phone number itself) → `WHATSAPP_PHONE_NUMBER_ID`
   - Add your own phone under "To" and verify it (test numbers can only message up to 5 verified phones).
3. **Permanent token.** business.facebook.com → Settings → **Users → System users** → Add → name `campusbot`,
   role **Admin** → **Add assets** → Apps → CampusBot → Full control → **Generate new token** → app CampusBot →
   expiry **Never** → tick `business_management`, `whatsapp_business_messaging` and `whatsapp_business_management`
   (also give the system user the WhatsApp account under Add assets, with full control) → copy it →
   `WHATSAPP_TOKEN`. (The 24-hour token on the API Setup page stops working tomorrow; don't use it.)
4. **App secret.** developers.facebook.com → your app → **App settings → Basic** → App secret → Show → copy →
   `WHATSAPP_APP_SECRET`.
5. **Your own verify word.** Invent any word, e.g. `campus-ju-2026` → `WHATSAPP_VERIFY_TOKEN`.
6. **Storage channel** (so files sent on WhatsApp are kept in Telegram). In Telegram: New Channel → `CampusBot
   storage` → **Private** → add your bot as **admin**. Post any message in it, forward that message to
   @userinfobot: it shows the channel id like `-1001234567890` → `STORAGE_CHAT_ID`.
7. **Render.** Your service → **Environment** → fill the five values → Save (it redeploys). Logs show
   `WhatsApp is on: webhook https://…/whatsapp`.
8. **Connect the webhook.** Meta → WhatsApp → **Configuration** → Webhook → Edit:
   Callback URL `https://<your-service>.onrender.com/whatsapp`, Verify token = your word from step 5 →
   **Verify and save**. Then under Webhook fields → **messages** → Subscribe.
9. **Test.** From your verified phone, send `hi` to the test number. You get the welcome with a **Menu** button.
   Send your ID, try `cn qb`, try a Tamil search.
10. **Go live** (for all students). API Setup → **Add phone number** → use the spare SIM → display name like
    `CampusBot JU` (don't use only the college's name; Meta may reject it because you're not the college) →
    verify by SMS. Then App → **Publish** (switch to Live; Meta asks for a privacy policy URL: your GitHub README
    link works). Update `WHATSAPP_PHONE_NUMBER_ID` on Render to the new number's ID.

Never share the token, the app secret or the verify word in chats or screenshots.

## Troubleshooting

| You see | Fix |
|---|---|
| `CampusBot can't start yet` | `.env` is missing the token or ADMIN_IDS |
| `Conflict: terminated by other getUpdates request` | The bot is running twice. Stop the laptop copy. |
| Laptop bot stopped answering after you deployed | Normal: the cloud copy took over. Use only one. |
| Cloud bot silent | Open `/health`; check Render → Logs; check that the 4 env values are set |
| "Only class reps, teachers, HODs and the dean can add files" | Your ID in `ADMIN_IDS` is wrong (recheck with @userinfobot), or you left `/studentview` on: send it again. For staff: they haven't opened their invite yet. |
| A student's department shows as `CS` instead of `CSE` | Set the code once: `/deptcode CS CSE`. The student sends `/myid 24JUCS224` again. |
| Invite says "doesn't work" | Used already or older than 7 days. Make a new one. |
| WhatsApp: Meta says "callback URL couldn't be validated" | Render isn't live, the URL doesn't end with `/whatsapp`, or the verify word differs from `WHATSAPP_VERIFY_TOKEN`. |
| WhatsApp: no reply | Render → Logs. "forbidden" means `WHATSAPP_APP_SECRET` is wrong. Check you subscribed to **messages** in step 8. |
| WhatsApp alert report says "skipped" | Those students haven't messaged the bot in 24 h. Free WhatsApp rules; they still find everything when they search. |
| `/aistatus` shows ❌ | Check the key in `.env`/Render (no spaces or quotes). 429 = free limit reached, so wait a minute. 404 = model name changed; send me the screenshot. |
| Photos say "No text found" | `GEMINI_API_KEY` is missing or wrong. After fixing it, send `/reindex` to read old photos. |
