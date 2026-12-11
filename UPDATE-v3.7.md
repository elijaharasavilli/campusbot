# Update to CampusBot v3.7 (5 minutes)

v3.7 includes everything from v3.5 and v3.6. The database upgrades itself on start (new tables for saved files and requests, one
column for the language setting). Nothing is lost.

## 1. Unzip to a temporary folder, then copy (safe way)

```powershell
dir $HOME\Downloads\CampusBot*
Expand-Archive -Path "$HOME\Downloads\CampusBot-v3.7.zip" -DestinationPath "$HOME\Desktop\cb37" -Force
Select-String -Path "$HOME\Desktop\cb37\campusbot\campusbot\__init__.py" -Pattern version
```

It must say `3.7.0`. Then copy the three parts into your project (code, tests, docs), one at a time:

```powershell
cd C:\Projects\campusbot
Copy-Item -Path "$HOME\Desktop\cb37\campusbot\campusbot\*" -Destination .\campusbot\ -Force
Copy-Item -Path "$HOME\Desktop\cb37\campusbot\tests\*" -Destination .\tests\ -Force
Copy-Item -Path "$HOME\Desktop\cb37\campusbot\*.md" -Destination . -Force
git rm -q --ignore-unmatch UPDATE-v3.5.md UPDATE-v3.6.md
Select-String -Path campusbot\__init__.py -Pattern version
git status --short
```

Again `3.7.0`. In `git status` there must be **no `D` lines** (except the old `UPDATE-v3.6.md`), **no `.env`** and **no `campusbot.db`**.

## 2. Test, then push

```powershell
pip install -r requirements-dev.txt
python -m pytest
```

You should see **222 passed** (use `python -m pytest`, not plain `pytest`).

```powershell
git add .
git commit -m "v3.7: personal seat/timetable pop-ups, repeated questions, My files, file requests, typed questions, Tenglish/Tanglish/Hinglish, voice, follow-ups"
git push
```

Wait about 3 minutes for Render, then send `/start`.

## 3. Try it on your phone

| Try this | You should see |
|---|---|
| Type `IR ante enti` (no /ask) | an answer in daily-chat Tenglish, not the PDF |
| Type `cn qb kavali` | the CN question bank (searches stay searches) |
| 🎤 Voice note: "IR ante enti" | "🎤 Vinnadi: …", then the answer |
| Right after an answer: `inka vivaramga cheppu` | more on the same topic |
| Upload a seating plan (#seating) | "In about a minute, N student(s) each get their own…" with 📣 Send now / ⏸ Hold |
| As a student: `my seat`, `seat ekkada` | your own hall, row and seat, and 📄 Show the files |
| As a student: `timetable`, `exams eppudu` | your own exam dates |
| Upload 2+ papers with #pyq, then type `ir repeated questions` | questions that came in 2+ papers, with years |
| Open a file → ⭐ Save, then tap ⭐ My files | your saved files |
| Search something missing → 📩 Request this file | "Requested!"; upload it later and the student gets it |
| `/requests` (staff) | what students asked for |
| 🪪 My ID → 🌐 Language → Tenglish | every reply in Tenglish (`/lang` works too) |

## What changed (for your notes and interviews)

- **Personal pop-ups:** seating plans and timetables are scheduled per file (`pending_sends`) and the scheduler
  sends each student THEIR seat / exam dates (`PersonalNotify`) a minute later, like the bus. Hold, Send now,
  `#nosend`. Typing `my seat` / `timetable` gives the same again.
- **Repeated questions (no AI):** question lines cut out of each paper's text by numbering, marks and
  "explain/define…" rules; grouped with rapidfuzz token_set_ratio ≥ 85; counted per paper with years.
- **Typed questions:** 3+ words with a question word (what / enti / enna / kya…) or a "?" go to Ask mode when AI
  chat is on; everything else is a search.
- **Daily-chat Tenglish/Tanglish/Hinglish:** technical terms in English, the rest in Telugu/Tamil/Hindi words,
  English letters only, with an example sentence in the instruction.
- **⭐ My files** (`saved` table) and **📩 requests** (`requests` table; told to the student's CR/teacher/HOD, or
  the admins; fulfilled automatically by a matching upload in the right class).
- Also from v3.6: Tenglish/Tanglish/Hinglish detection, 🌐 language setting, 🎤 voice notes, 💬 follow-ups, menu
  folds away.
- Bug caught by the tests: 3-word exam questions ("Define information retrieval") were skipped; fixed.
- Tests: 201 → 222, on SQLite and Postgres. Search benchmark still 29/30.
