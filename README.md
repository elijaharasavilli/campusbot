<div align="center">

# CampusBot

**Every college file, one search away, on Telegram and WhatsApp. One bot, many colleges.**
Each college's admin, HODs, class teachers and class reps upload question banks, seating plans, timetables, notes
and notices once. Students type a word like `cd qb` (or Tenglish, Tanglish, Hinglish) and get the file, and every
student is told their own exam room and bus, without asking anyone in a group. Every college sees only its own files
and people.

[![CI](https://github.com/elijaharasavilli/campusbot/actions/workflows/ci.yml/badge.svg)](https://github.com/elijaharasavilli/campusbot/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-0b0b0c?logo=python&logoColor=C6F432)
![Telegram](https://img.shields.io/badge/Telegram-bot-C6F432?labelColor=0b0b0c&logo=telegram)
![WhatsApp](https://img.shields.io/badge/WhatsApp-Cloud%20API-C6F432?labelColor=0b0b0c&logo=whatsapp)
![Tests](https://img.shields.io/badge/tests-242%20passing-C6F432?labelColor=0b0b0c)
![Search](https://img.shields.io/badge/search%20benchmark-29%2F30%20without%20AI-C6F432?labelColor=0b0b0c)
![Cost](https://img.shields.io/badge/running%20cost-%E2%82%B90-C6F432?labelColor=0b0b0c)

</div>

## The problem

Before every exam, the same messages flood class WhatsApp groups: *"anyone has CD question bank?"*, *"send seating plan
pls"*, *"which room is my seat?"*. Files get lost under hundreds of messages, and the same PDF is forwarded fifty
times. Searching is hard too: students type `cd qb` while the file is called *Computer Design Question Bank*.

## What CampusBot does

**For students**
- 🪪 **One-time setup is just your ID number** (`24JUCS224`). The bot reads your batch, department and year from
  it, asks your section with one tap, and from then on sends you only what's meant for your class.
- 🌐 **Four languages, no settings:** write in English, Tamil, Telugu, Hindi or a mix (`cn qb anupu`, `வினா வங்கி`,
  `ప్రశ్న బ్యాంక్`, `प्रश्न बैंक`). Each reply comes in the language of your message.
- 💬 **Telegram or WhatsApp:** the same bot, files and alerts on both apps.
- 🔎 **Type anything:** `cd qb`, `dbms unt 3`, `os pyq 2024`, `where do I sit for exams`. A 4-layer search (below)
  understands short forms, typos, meaning and messy mixed-language searches.
- 🪑 **Your seat comes to you:** when a seating plan is uploaded, every student gets a personal message with their
  own hall, row and seat ("Lecture Hall 8 · Row 5 · Seat 34"), read from the real two-halls-per-page PDF tables.
  `/myseat` any time, or type any roll number to look one up.
- 🚌 **Your bus, every day:** bus numbers change daily, your stop doesn't. Set your stop once (several allowed);
  when an admin posts the day's route-sheet photos with `#bus`, the AI reads the table and every student (and staff
  member) gets their own bus within a minute, with **their row cut out of the photo** as proof. "⚠️ Changed!
  Yesterday: 1A" when it differs; a corrected sheet only messages the people whose bus changed; a stop that isn't on
  today's sheet gets the nearest buses. Type `bus` or tap 🚌 My bus any time.
- 🏖 **Holidays handled:** `/nobus` asks "how many days?"; on Friday the admin is asked if Saturday is a college
  day; the day before a public holiday (Tamil Nadu list built in) admins are asked if college is closed; if no
  sheet is posted by 2:30 PM on a college day, admins get a reminder.
- ⏰ **Reminded the evening before:** at 7 PM every student gets tomorrow's exams and their own seat, in their
  language ("நாளை, Thu 3 Dec: 📝 Computer Networks (FN) · 🪑 Lecture Hall 8 · Row 5 · Seat 34").
- 📚 **Your classes (v4.1):** `today` / `tomorrow` gives your own periods from your class timetable (read by AI,
  checked by the teacher), `/timetable` the timetable itself, and `/brief` turns on a 7:30 morning message with
  your day: classes, exams on, "CIA I in 3 days", a holiday tomorrow. Only on college days.
- 🗓 **The college calendar (v4.1):** `is tomorrow holiday`, `cia eppudu`, `/holidays`, `/schedule`, from the
  academic schedule (working days, holidays, CIA and semester exams, reopening, fee date, events), with separate
  dates for I year and II-IV years. The evening before a holiday, and 3 days before your exams, you get a message.
  Bus reminders follow the same working days (working Saturdays included).
- 💰 **Fees (v4.1):** "Have you paid?" once, a 6 PM reminder while it's pending, nothing more after "I paid"
  (optionally with the receipt photo or transaction ID). Your fee status is private to you and your teachers.
- 📅 `/myexams`: the exam calendar, read automatically from the exam timetables staff upload (AI, with a plain
  line reader as backup), with the seat for each day once the seating plan is out.
- 📅 **Never an old room:** the bot reads the exam date on each plan ("DATE: 30.11.2026 FN"). Finished exams are
  never shown; on 2 Dec you get the 3 Dec plan, not the 30 Nov one. If the next plan isn't out yet, it says so.
  It also understands ranges like `21A91A0501 – 0560 : Room 204` and JNTU-style numbers like `05A1`.
- 📄 **It searches inside files:** the text inside PDF, Word, PowerPoint and Excel files, and photos and scanned
  notices read by AI.
- 🎓 **Profile:** set your branch and year once; your files come first and alerts only bring files meant for you.
- 🤖 **Ask the notes:** `/ask what are the topics in CN unit 3?` answers **only from the uploaded files** and attaches
  the source files. Passages are found with **hybrid retrieval**: BM25 keywords (exact terms like "information
  retrieval" always count, no AI needed) merged with Gemini meaning search by reciprocal rank fusion. If the files
  don't contain the answer, it says so and offers the files that may have it, instead of guessing.
- 📝 **Under every file:** 🤖 *Ask this file* (questions answered from that file only) and 📝 *Key points* (main
  points + likely exam questions, made once per language and cached).
- 📥 **Every match:** any word from a file's name lists every file that has it, with *Send all*. One file is sent
  straight away only when it is the only one whose name has all the words.
- 🗣 **Tenglish, Tanglish, Hinglish:** students mix Telugu/Tamil/Hindi with English in English letters
  (`IR ante enti`, `dbms notes venum`, `qb bhejo`). The bot detects the mix from the words and replies the same way,
  never in native script. A 🌐 language setting fixes it per student.
- 🎤 **Voice questions:** a voice note is written down by Gemini (in English letters), then answered from the notes
  or turned into a file search. Works on Telegram and WhatsApp.
- 🪑📅 **Personal, like the bus:** a seating plan or exam timetable goes to every student as *their own* seat /
  exam dates a minute after upload (⏸ Hold, `#nosend`); typing `my seat` or `timetable` later gives the same again.
- 🔁 **Repeated questions:** questions cut out of every previous paper of a subject (numbering, marks and
  "explain/define…" rules) and grouped by fuzzy matching (rapidfuzz ≥ 85): "3× · 2022, 2023, 2024". No AI.
- ⭐ **My files** and 📩 **file requests** (the right CR/teacher/HOD is told; the file is sent to the student
  automatically when a matching upload arrives).
- ❓ **Typed questions** (`IR ante enti`) go to Ask mode automatically; short searches stay searches.
- 💬 **Follow-ups:** "inka vivaramga cheppu" / "explain more" right after an answer continues the same topic (the
  earlier question and answer go to the model, still answering only from the files).
- 🔥 **Popular this week:** most opened files, counted by different students (one student tapping 10 times = 1).
- 🤔 **Never a dead end:** if the bot isn't sure, it asks *"Did you mean…?"* with 2–3 choices. If the file truly isn't
  there, it says so and tells the admins.
- 🔔 **Alerts** for new files and updated versions. 👥 Works in class groups with `/find cn qb`.

**Many colleges, one bot (v4)**

```
👑 Owner (you)  ── only you add or remove trusted admins
 └─ 🛡 Trusted admins (up to 3) ── every college: approve new colleges, AI limits, pause, /colleges
     ├─ 🏫 College A ── 🎓 College admin "Rohit (Dean)"
     │                   ├─ 🏛 HOD "Priya (CSE HOD)"
     │                   │   ├─ 👩‍🏫 Class teacher "Kumar (CSE-B 1st year class teacher)"
     │                   │   │   └─ 🙋 CR "Asha (CSE-B 1st year CR)" ── students of CSE-B 1st year
     └─ 🏫 College B ── 🎓 College admin … (the same tree; nothing crosses between colleges)
```

- 🧱 **Walls between colleges:** every database read is filtered by college and every write is stamped with it
  (`Store.scoped(college)`), so search, Ask mode, Popular, Latest, seats, buses, exams, notices, requests and stats
  never see another college. Tests try to break the wall (search, delete by number, notices, Ask passages).
- 🚪 **Joining:** a student taps their college's (or class's) join link, scans its QR poster, or types
  `join CODE` (WhatsApp). A class link puts them straight into their class, so they only type their ID.
  Someone without a code can ask to add their college (`/newcollege`); the owner or a trusted admin approves it,
  and the person becomes its college admin.
- 🌍 **Files for every college** (`#allcolleges`), a **daily AI limit per college** (`/ailimit 2 500`), **pause** a
  college without deleting anything, and a **dashboard** (`/colleges`: people, files, searches, AI used today).

**For staff: named roles, set up with invite links**

| Role | Their uploads go to | Can invite |
|---|---|---|
| 👑 Owner (`ADMIN_IDS`) | anyone, any college | trusted admins, college admins and everyone below |
| 🛡 Trusted admin (≤ 3) | anyone, any college | college admins and everyone below |
| 🎓 College admin (Dean, Principal…) | the whole college | HODs, class teachers, CRs, students |
| 🏛 HOD | their branch (`#all` for everyone) | class teachers, CRs and students of their branch |
| 👩‍🏫 Class teacher | their class (`#dept` for the branch) | the CR and students of their class |
| 🙋 Class rep | their class | students of their class |

- ✉️ `/invite` asks step by step: the role, the person's **name**, then a college admin's **title** (Dean, Principal,
  Director…), an HOD's **branch**, or a class teacher's / CR's **branch, year and section**. Staff links work once
  for 7 days; the bot warns if a class already has a class teacher. Names show everywhere: "Uploaded by Kumar
  (CSE-B 1st year class teacher)". `/staffname`, `/team`, `/remove`, `/move`, `/promote` (new academic year).
- 🎒 Student join links (whole college, a branch or a class) work for everyone until turned off (`/links`), and
  `/joinposter` makes a printable QR poster for one.
- 📣 Every upload card has **Send to 3rd year CSE-B (64)**, and `/notice CIA 1 postponed to Monday` sends a text
  notice. **The AI translates it into each student's language** (Tamil, Telugu, Hindi, English) with the original
  underneath, on Telegram or WhatsApp.
- 👥 **Combined classes:** `/combine cnlab = 3rd year CSE-A, 3rd year CYS-A`, then `#cnlab` in a caption or
  `/notice #cnlab …` reaches every class in it. Staff of any class in the group can post and manage.
- 🗓 **Timetables (v4.1):** the bot asks **exam or class timetable** and **which class**. An HOD gets one-tap
  buttons for their branch's years and sections only; the dean picks branch → year → section, a whole year, the
  branch or the college. A caption like `CIA 1 timetable CSE-B 1st year` skips the questions. **🎯 Change class**
  works on any file.
- 📋 **Class lists (v4.1):** when a class teacher joins, the bot asks the class strength and the list of IDs and
  names (Excel, PDF, photo or typed). From then on only students on the list can join that class (one Telegram
  account per ID); anyone else waits for the teacher's ✅. `/notjoined` lists who hasn't joined yet.
- 💰 **Fee checks (v4.1):** on Wednesday and Saturday at 8 PM each class teacher gets the students who said "I paid"
  (with the receipt) and taps ✅ or ❌; the office's paid / unpaid list can be sent with `#fees`. After the deadline
  the teacher chooses who keeps getting reminders. Unchecked claims for 2 check days reach the HOD. Saturday
  report: the dean sees every department and year, each HOD their own.
- 📅 **College calendar (v4.1):** the dean sends the academic schedule with `#schedule`, checks what the bot read
  and taps ✅. Next year's schedule (or a change) goes in the same way.
- 🤖 **Send a file with no caption:** the AI reads it and files it ("CIA 1 Timetable 3rd year" under Timetable).
- 📊 `/classstats`: each teacher/HOD sees how many of their students joined, by class, section and language.
- 📬 **Monday report** for each HOD, the dean and the owner: students joined, new files, and what students searched
  for but didn't find (so staff know what to upload).
- 💾 **Nightly backup** of the whole database to your private Telegram channel; `python -m campusbot.backup restore`.
  `/jobs` shows the schedule, runs a job now or changes its time.
- 🔒 Everyone can only rename, delete or send files of their own scope (a CR can't touch the HOD's files).
  College-wide tools (`/broadcast`, `/stats`) are for the owner and the dean.
- ⚙️ Works for any college: `/deptcode CS CSE, AIDS ADS` (ID letters → department; students who joined earlier
  are moved automatically), `/sections A B C D E`,
  `/exams CIA 1, CIA 2, Semester`. CIA-style searches are understood (`cia 1 tt`, `cia-ii`, `internal 1`).

**Upload tools**
- 📤 Send a file with a caption like `DBMS question bank unit 1-5 #qb #sem5 #cse`. CampusBot saves it, reads the text
  inside (with AI for photos and scans) and guesses the category if there's no hashtag.
- 🔁 **New versions:** upload a corrected timetable with the same title and the old one is retired; old share links
  open the new one, and subscribers get *"Updated"*.
- 🔤 **Teach short forms:** `/alias cd computer design`. Your college's meaning overrides the built-in one
  (`cd` = Compiler Design).
- 🧠 **It learns:** when 3 different students pick the same file for the same search, that search finds it straight
  away from then on. Admins can review this with `/aliases` and undo it with `/forget`.
- 🕳 `/missing` shows what students searched for and didn't find. Admins get a ping when 3 students miss the same thing.
- 👥 In class groups, files an admin shares are saved only when the caption has a `#hashtag`, so normal chatting
  never fills the library by accident.
- 🔗 Share links, delete with undo, `/aistatus`, and `/studentview` to see the bot exactly as a student does.

## The 4-layer search (cheapest first)

```mermaid
flowchart TD
  Q[Student types a search] --> R{Roll number?}
  R -- yes --> S[🪑 Seat lookup in seating plans]
  R -- no --> L0[Layer 0: learned picks<br/>3+ students chose the same file]
  L0 -- miss --> L12[Layers 1-2: admin aliases + built-in short forms<br/>+ fuzzy words, unit/sem spellings, text inside files]
  L12 -- one clear winner --> SEND[📄 Send the file]
  L12 -- several --> LIST[📋 List]
  L12 -- not confident --> L3[Layer 3: meaning search<br/>Gemini embeddings, in-memory cosine]
  L3 -- clear --> DYM[🤔 Did you mean…?]
  L3 -- unsure --> L4[Layer 4: LLM picks among the top 5<br/>or rewrites the search · Gemini → Groq backup]
  L4 --> DYM
  L4 -- nothing --> NONE[😕 Not uploaded yet → /missing + admin ping]
```

- **Layers 0–2 are instant and free**, and they handle most searches. On the benchmark below they get **29 of 30**
  messy searches right with **no AI at all**.
- **Layers 3–4 only run when layers 0–2 aren't confident**, so the bot stays fast and inside free AI limits.
- **Meaning search without a vector database:** a college library has hundreds to a few thousand files. Comparing a
  search against 5,000 vectors in memory with numpy takes milliseconds, and works the same on SQLite and Postgres.
- **The AI never breaks the bot:** every AI call has a timeout, a circuit breaker and a per-minute budget, and
  returns nothing on failure, so search falls back to layers 0–2. This is chaos-tested with
  [ChaosLLM](https://github.com/elijaharasavilli/chaosllm) (outages, hangs, rate limits, broken replies).

### Search benchmark

`python evals/search_eval.py` runs 30 realistic student searches (`netwroks qb`, `dbms unt 3`, `bro send dbms qb pdf
pls`, `21A91A0502`, `sankranthi holidays`…) over a sample library of 20 files:

| Layers | Correct |
|---|---|
| 1–2 only (no AI, no keys) | **29 / 30 (97%)** |
| all 4 (`--ai`, with your keys) | run it with your keys |

## Design

```mermaid
flowchart LR
  T[Telegram] <--> A[telegram_app.py<br/>adapter, webhook server]
  WA[WhatsApp Cloud API] <--> W[whatsapp_app.py<br/>signed webhook, file bridge]
  A <--> B[core.py<br/>Brain: menus, roles, flows]
  W <--> B
  B --> O[outbox.py<br/>alerts to both apps, 24 h rule]
  B --> R[roles.py + ids.py + i18n.py<br/>scopes, student IDs, 4 languages]
  B --> F[finder.py<br/>4 layers + seat lookup]
  F --> S[search.py<br/>aliases, fuzzy, profile ranking]
  F --> V[semantic.py<br/>embeddings index]
  F --> AI[ai.py<br/>Gemini + Groq, never raises]
  B --> K[ask.py<br/>Ask mode: passages + cited answers]
  B --> D[(store.py<br/>SQLite or Postgres, auto-upgrades)]
  A --> X[extract.py<br/>PDF/DOCX/PPTX/XLSX text]
```

- **One Brain per college, behind a Hub.** The Hub routes each message to the Brain of the person's college; that
  Brain's store is the same database seen through `Store.scoped(college)`. A college that's paused, or a person who
  hasn't joined one yet, never reaches a Brain.
- **The Brain knows nothing about Telegram or WhatsApp.** It returns plain replies (text, buttons, files,
  per-person notifications). Each adapter turns them into its app's format (WhatsApp gets reply buttons or a list,
  `*bold*` instead of HTML).
- **One user list, two apps:** WhatsApp users are stored with a negative id (the phone number), so the outbox picks
  the right app from the id alone. WhatsApp alerts are only sent inside the free 24-hour window, so it never costs money.
- **WhatsApp files come from Telegram:** a file is downloaded from Telegram once, uploaded to WhatsApp, and the
  WhatsApp media id is reused for 25 days. Files admins send on WhatsApp are copied into a private Telegram channel.
- **Files stay on Telegram's servers.** CampusBot stores only Telegram's `file_id`, title, tags, the text inside, and
  an embedding, so storage is free and sending a file is instant.
- **Runs free:** Render free web service (webhook mode) + Neon free Postgres + free Gemini/Groq tiers. On a laptop it
  runs in polling mode with a local SQLite file.
- **Safe by default:** HTML-escaped output, per-user rate limits, a webhook secret (Telegram) and an HMAC signature
  check (WhatsApp), role scopes, one-time invites, soft delete with undo, learned results only after 3 different students agree, and automatic database upgrades.

## Run it

See **[START-HERE.md](START-HERE.md)** (Windows-friendly, about 10 minutes) and **[GUIDE.md](GUIDE.md)** for students and staff.

```bash
python -m venv .venv && .venv\Scripts\activate   # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                           # fill TELEGRAM_BOT_TOKEN, ADMIN_IDS (+ optional AI keys)
python -m campusbot
```

## Tests

```bash
pip install -r requirements-dev.txt
pytest                                    # 264 tests on SQLite
CAMPUSBOT_TEST_DB=postgresql://... pytest  # the same tests on Postgres (CI does both)
```

The tests cover:
- **end to end:** the real bot (python-telegram-bot, both polling and webhook mode) talking to a fake Telegram
  server, which checks valid HTML, message length limits and button data limits on every message
- every search layer (with a fake AI)
- the real AI client against fake HTTP servers and ChaosLLM chaos scenarios
- seat lookup: rooms, table rows, ranges, JNTU numbering
- Ask mode: answers only from passages, rejects answers that cite nothing
- roles, invites and scopes; student ID parsing; class and combined-class audiences, notices and personal seat alerts
- seating plans: hall/row/seat from a real-format two-halls-per-page table, exam dates, finished exams never shown
- the AI features with a fake model: notice translation, auto-filing uploads; every command in the help is wired up
- the bus: stop matching (typos, "BUS STOP" suffixes, one stop on two buses), cutting rows out of a sheet photo by
  its table lines, the 40-second album wait, corrections, old-date protection, holidays and the reminders
- scheduled jobs: exam calendar reading, evening reminders, weekly reports, backup + restore (SQLite and Postgres),
  the scheduler's once-per-day rule, and cloud mode running the start-up work
- the four languages (every text exists in all four, replies follow the message language)
- **v4, many colleges:** the wall between colleges (search, delete by number, notices, Ask passages, stats), the
  invite wizard (names, titles, branches, classes, the duplicate-teacher warning), one-time and expiring staff links,
  class links, trusted admins (owner only, at most 3), new-college requests, pause, the daily AI limit, promote /
  remove / move, the QR poster, files for every college, the scheduler running every college with one backup, and
  upgrading a real v3.7 database (and a v3.7 backup) into the first college on SQLite and Postgres
- **v4.1:** class lists (parsing typed / Excel / PDF lists, locked classes, approvals, an ID moved to a new phone),
  the academic schedule (answers by year group, evening news, bus working days, upload with a check), exam vs class
  timetables and the class picker (an HOD stays inside the department), reading periods, `today` / `tomorrow`, the
  morning brief, and every fee rule (ask, pending, "I paid", the Wednesday/Saturday check, the office list, after
  the deadline, the Saturday report, unchecked claims reaching the HOD)
- the WhatsApp adapter against a fake Meta Graph API: signatures, buttons and lists, the file bridge, the 24 h rule
- profiles, new versions, learning from taps, and student view
- upgrading an old database
- text extraction, the Telegram adapter, the webhook server, and the search benchmark

## Roadmap

- A web stats page for the HOD
- Polls for CRs, "ask your CR" doubt box
- WhatsApp for the college (waiting for the college's approval)

MIT licensed. Made by Elijah Arasavilli.
