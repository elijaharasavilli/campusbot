# CampusBot guide for students and staff

Send this page (or a screenshot of your part) to the people who will use the bot.

---

## 🎒 Students

**Setup (once, 10 seconds)**
1. Tap your class's **join link** (or scan the QR poster on the notice board). On WhatsApp, send `join CODE`.
   No link? Ask your CR or class teacher.
2. Send your **ID number** from your ID card, like `24JUCS224`.
3. Tap your **section** (A, B, C…).

That's it. The bot now knows your department and year, so you only get alerts meant for your class.

**Every day**
- Type what you need, any way you like, in English, தமிழ், తెలుగు, हिन्दी, or a mix:
  `cn qb` · `dbms unit 3 notes` · `cia 1 timetable` · `வினா வங்கி` · `ప్రశ్న బ్యాంక్` · `प्रश्न बैंक`
  The bot answers in the language you typed in.
- `/myseat`: your hall, row and seat for your **next** exam, as soon as the plan is uploaded (you also get a
  message by yourself). Plans for exams that are over are never shown.
- 🚌 **College bus:** after your section, the bot asks your drop stop (type it, like `Porur`, and tap the right
  one; add more stops if you need). Every day when the bus list is posted you get **your bus number with your row
  of the list as a picture**. Type `bus` (or tap 🚌 My bus) any time. Not a bus student? Tap 🚶.
- `/myexams`: your coming exams (and your seat for each, once the plan is out). Every evening before an exam
  you get a reminder by yourself, at 7 PM.
- `/ask what are the topics in CN unit 3?`: answers only from uploaded notes, with the source file. Or send just
  `/ask` and type the question in your next message. No answer? It shows the files that may have it.
- Under every file: **🤖 Ask this file** (questions answered only from that file) and **📝 Key points** (the main
  points and likely exam questions, made by AI from the file).
- Type any word from a file's name (like `ir`) and you get **every** file with it, plus **📥 Send all**.
- 🗣 **Type the way you chat:** Tenglish (`IR ante enti`, `cn qb kavali`), Tanglish (`IR na enna`, `dbms notes
  venum`) or Hinglish (`IR kya hai`, `qb bhejo`). The bot answers the same way, in English letters. Want it fixed?
  🪪 My ID → **🌐 Language** (or `/lang`): Auto, English, Tenglish, Tanglish or Hinglish.
- 🎤 **Voice notes:** just send a voice note, like "IR ante enti?" or "CN question bank venum". The bot shows what it
  heard, then answers the question or sends the file.
- ❓ **Just type your question:** `IR ante enti`, `what is TCP` or `dbms normalization enti?` gets an answer from the
  notes (no /ask needed). Short searches like `cn qb kavali` still send the file.
- 🪑📅 **Your own info, any time:** type `my seat` / `seat ekkada` for your hall, row and seat, or `timetable` /
  `exams eppudu` for your own exam dates (📄 *Show the files* is under it if you want the PDF). When a seating plan
  or timetable is uploaded, you get yours automatically, like the bus.
- 🔁 **Repeated questions:** `cn repeated questions` (or `/repeated cn`, or 🔁 under any previous paper) lists the
  questions that came in 2+ papers, with the years.
- ⭐ **Save files:** tap ⭐ Save under a file; find them in **⭐ My files**.
- 📩 **Not uploaded yet?** Tap **📩 Request this file**: your CR/teacher is told, and the file comes to you
  automatically when it's uploaded.
- 💬 **Follow-ups:** right after an answer, type `inka vivaramga cheppu`, `example?` or `explain more` (or tap
  💬 under the answer) and it continues the same topic.
- **🔥 Popular** (menu or `/popular`): the files most students opened this week.
- `/latest`: newest files. `/alerts`: turn class alerts on or off. `/myid 24JUCS224`: change your ID.
- Got the wrong file? Tap **❌ Wrong file?** and the staff are told.

On WhatsApp: the bot replies for free. Alerts on WhatsApp only arrive if you messaged the bot in the last 24 hours
(WhatsApp's rule), so for alerts every time, use Telegram.

---

## 🧑‍🏫 Staff: college admin, HODs, class teachers, class reps

**Getting your role:** someone above you sends you an invite link made for you, with your name. Open it
(Telegram), or send `join CODE` to the bot (WhatsApp). The bot says "🎉 Welcome, Priya (CSE HOD)!".

| You are | Your files go to | You can invite |
|---|---|---|
| 🎓 College admin (Dean, Principal…) | the whole college | HODs, class teachers, class reps, students |
| 🏛 HOD | your branch (add `#all` for the whole college) | class teachers, CRs and students of your branch |
| 👩‍🏫 Class teacher | your class, e.g. CSE-B 1st year (add `#dept` for the branch) | the CR and students of your class |
| 🙋 Class rep | your class | students of your class |

**Bring your students in:** `/invite` → 🎒 Students gives a join link for your class (CRs and class teachers) or
your branch / college. Students who join with a class link are put in that class: they only type their ID. 
`/joinposter` makes a printable QR poster of it for the notice board. `/links` shows your links; turn one off any
time (people who already joined stay).

**Share a file**
1. Send the file (PDF, photo, Word, PPT) to the bot with a caption, e.g. `CIA 1 timetable #tt`.
2. The bot saves it for your class/department/college and shows a card.
3. Tap **📣 Send to 3rd year CSE-B (64)** to alert everyone in it. Each student gets it in their language,
   on Telegram or WhatsApp.

Caption tags: `#qb` question bank · `#pyq` old papers · `#seating` · `#tt` timetable · `#syllabus` · `#notes` ·
`#lab` · `#circular` · `#results`. Without a tag the bot guesses from the title.

**Seating plans:** upload with `#seating`, then tap **🪑 Tell each student their seat**. Every student who has set
their ID gets their own hall, row and seat. Keep the **DATE** on the plan (like `DATE: 30.11.2026 FN`), or put
the date in the caption (`ESE seating 30.11`): once that day is over, the bot stops showing that plan.

**Text notice (no file):** `/notice CIA 1 postponed to Monday 10 AM`. Write it in any language; each student
gets it translated into their own language (Tamil, Telugu, Hindi or English), with your original underneath.

**Bus list (every college day, about 2 PM):** send the route sheet photos (all pages, as photos) with the caption
`#bus`. The bot reads every row and, about a minute after the last photo, sends each student and staff member only
their own bus (with their row cut out of the photo). Before that you can tap ⏸ Hold or 🚌 Send now.
- Posted a wrong page? Post the corrected photo the same day: only the people whose bus changed get "🔁 Correction".
- A sheet with an old date is NOT sent automatically; the bot asks you first.
- Friday's sheet: the bot asks whether Saturday is a college day. Sunday is always off.
- No bus (holiday, strike, rain): `/nobus` and pick how many days in a row. Students who type `bus` see
  "No college bus today, back on …", and nobody is reminded to post a sheet.
- The day before a public holiday the bot asks you whether college is closed.

**Exam timetables:** upload them with `#tt` (e.g. `ESE timetable III CSE #tt`). The bot reads every exam date
into the exam calendar; the card tells you how many it found ("found 6 exams, first CN on Thu 3 Dec FN").
Students see them in `/myexams` and get a reminder the evening before, together with their seat.

**No time for a caption?** Just send the file. The AI reads it, gives it a title and a category, and you can
change the category with one tap.

**Combined classes** (two sections, or CSE-B with Cyber, for a common subject or lab):
`/combine cnlab = 3rd year CSE-B, 3rd year CYS-A`
Then add `#cnlab` to a caption, or `/notice #cnlab Lab moved to Room 204`. It reaches every class in the group.
`/groups` lists them, `/uncombine cnlab` removes one. Class teachers and HODs can make them (one class must be
theirs); CRs of those classes can post to them.

**How many of my students joined?** `/classstats` (by class, section and language).

**Invite people:** `/invite`, then tap who: the bot asks their **name**, then (for an HOD) the **branch**, or (for a
class teacher or CR) the **branch, year and section**, and shows "Invite Kumar (CSE-B 1st year class teacher)?".
Tap ✅ and send them the link: it works once, for 7 days. Shortcut: `/invite teacher 1st year CSE-B`.
`/team` shows everyone with their names; `/staffname 123456789 Kumar` renames someone below you.
**People leave or change class:** `/remove 24JUCS224` (out of the college) · `/move 24JUCS224 2nd year CSE-B`.

**Fix mistakes:** `/recent` lists files with numbers. `/rename 12 New title` · `/setcat 12 qb` · `/delete 12`
(with undo) · `/restore 12`. Uploading the same title again replaces the old version.
You can only change files of your own class/department, or your own uploads.

`/adminhelp` shows all of this inside the bot. `/studentview` shows the bot exactly as a student sees it.

---

**Files (v3.5):** open any file (search or menu) and use ✏️ Rename · 🗂 Category · 🗑 Delete under it. Delete asks
"are you sure?" first, and `/trash` brings back anything deleted in the last 30 days. Sending a file that's already
saved (same name and size, or same text) asks before making a copy.

## 🎓 College admin only

- `/settings`: your college on one page (people, files, AI used today, ID letters, sections, branches, join code,
  admins).
- `/promote` once a year: every student moves up a year; final-year students graduate (no more class alerts).
  `/years 4` sets how many years a course has.

- `/autohide 60`: timetables, circulars and seating plans older than 60 days leave search (they stay in the menu,
  and a search that finds nothing newer still shows them as older files). `/autohide off` turns it off.

- `/deptcode CS CSE, AIDS ADS, AIML AML`: what the letters in student IDs mean (many at once is fine; students
  who joined earlier are moved to the right department automatically).
- `/sections A B C D` · `/exams CIA 1, CIA 2, Semester`
- `/setrole 24JUCS224 cr 3rd year CSE-B` (give a role directly) · `/removerole 24JUCS224`
- `/broadcast message` to every user · `/stats` · `/aistatus` · `/reindex`
- `/jobs`: the automatic jobs (7 PM exam reminders, Monday report, 2 AM backup). `/jobs run reminder` runs one now;
  `/jobs reminder 20:00` changes the time.
- HODs and the college admin can teach short forms: `/alias cd computer design`

---

## 👑 Owner and 🛡 trusted admins (every college)

- `/colleges`: every college with its people, files, searches this week and AI used today; ↪️ go into one, ⏸ pause /
  ▶️ resume it, and ✅ approve / ✖️ reject requests from people who asked to add their college (`/newcollege`).
- `/go 2`: work inside college 2 (uploads, `/invite`, `/notice`, `/settings` are then for that college).
- `/addcollege ABC Engineering College`, then `/invite` → 🎓 College admin (their name and title, e.g. Principal).
- `/renamecollege 2 New name` · `/ailimit 2 500` (AI questions a day for that college; 0 = AI off) ·
  `/pausecollege 2` · `/resumecollege 2`
- Add `#allcolleges` to a caption to share one file with every college (only the owner and trusted admins can
  change or delete it).
- Owner only: `/invite` → 🛡 Trusted admin (up to 3) · `/trusted` lists them · `/untrust 123456789`.

