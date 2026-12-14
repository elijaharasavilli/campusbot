# Update to v4.1: timetables, class lists, the college calendar and fees

## What's new
- **Timetables ask two questions:** exam or class timetable, and which class. An HOD gets their own branch's
  years and sections (1st to 4th year, a section, all sections of a year, or the whole branch). The dean / owner
  picks branch → year → section. A caption like `CIA 1 timetable CSE-B 1st year #tt` skips the questions.
  - Exam timetable: the exam dates reach only that class (calendar, pop-up, evening reminder).
  - Class timetable: the AI reads the periods, the uploader checks them, then students type `today` / `tomorrow`
    (or `/today`, `/tomorrow`, `/timetable`).
  - 🎯 **Change class** on any file's card, and HOD uploads offer the year buttons right away.
- **Class lists:** a class teacher who joins is asked the class strength and the ID + name list (Excel, PDF,
  photo or typed). Only students on the list can join that class; others wait for the teacher's ✅.
  `/roster`, `/roster add 24JUCS201 Ravi`, `/roster remove 24JUCS201`, `/roster new`, `/notjoined`.
  HODs and the dean: `/roster 1st year CSE-B`.
- **The college calendar:** working days, holidays, CIA / model / practical / end sem dates (I year and II-IV
  years separately), reopening, the fee date and events. Students: `is tomorrow holiday`, `cia eppudu`,
  `holidays`, `/schedule`, `/holidays`. 5:30 PM news: a holiday or reopening tomorrow, exams in 3 days. Bus
  reminders follow the calendar's working days (working Saturdays included, holidays skipped).
- **Fees** (the fee and its date come from the calendar): "Have you paid?" once; 6 PM reminders while pending;
  "I paid" stops them (receipt photo or transaction ID optional); class teachers check on **Wednesday and Saturday
  at 8 PM**; the office's paid / unpaid list with `#fees`; after the deadline the teacher chooses who keeps getting
  reminders; 2 missed check days → the HOD is told; Saturday 8:30 PM report to the dean (everything) and each HOD
  (their branch). Fee status is only seen by the student and their staff.
- **Morning brief:** `/brief` (students turn it on): 7:30 on college days, today's classes and what's coming.
- **Oracle server:** `deploy/oracle-install.sh` and `deploy/MOVE-TO-ORACLE.md` move the bot off Render.
- **Fixes:** role changes were ignored for 30 s right after a server restart (the bot now sees them at once);
  JSON files can be uploaded (for the calendar).

## Install (about 5 minutes, same steps as v4.0)
```powershell
cd C:\Projects\campusbot
Expand-Archive "$HOME\Downloads\CampusBot-v4.1.zip" -DestinationPath "$HOME\Desktop\cb41" -Force
Get-Content "$HOME\Desktop\cb41\campusbot\campusbot\__init__.py"     # must say 4.1.0
Copy-Item "$HOME\Desktop\cb41\campusbot\campusbot\*" .\campusbot\ -Force
Copy-Item "$HOME\Desktop\cb41\campusbot\tests\*" .\tests\ -Recurse -Force
Copy-Item "$HOME\Desktop\cb41\campusbot\deploy" . -Recurse -Force
Copy-Item "$HOME\Desktop\cb41\campusbot\*.md" . -Force
Copy-Item "$HOME\Desktop\cb41\campusbot\pyproject.toml" . -Force
git rm -q UPDATE-v4.0.md
python -m pytest 2>&1 | Select-Object -Last 1                              # must say 264 passed
git add .
git status                                                                 # no .env, no campusbot.db
git commit -m "v4.1: timetables with class picker, class lists, college calendar, fees, morning brief"
git push
```
No new packages. The database adds its two new tables (class lists, fees) by itself on start; nothing else changes.
Render deploys by itself in 3 to 5 minutes (until you move to the Oracle server).

## After it's live (Telegram)
1. Send the calendar file (`college-calendar-2026-27-even.json`) to the bot with the caption `#schedule`, check
   the summary and tap ✅. (The fee questions start 30 days before the fee date, so from 19 Dec.)
2. Class teachers: `/roster` (or they're asked when they join).
3. Try `today` and `cia eppudu` as a student (`/studentview`).
4. When you're at the laptop: move to the Oracle server with `deploy/MOVE-TO-ORACLE.md`.
