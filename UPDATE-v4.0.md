# Update to v4.0: one bot, many colleges

## What's new

- **Many colleges on one bot.** Each college sees only its own files, people, seats, buses, notices and stats.
  Your current data becomes college #1, and you stay the owner.
- **The hierarchy:** 👑 you → 🛡 up to 3 trusted admins (they manage every college) → 🎓 college admin
  (Dean, Principal…) → 🏛 HOD → 👩‍🏫 class teacher → 🙋 CR → students.
- **Named invites:** `/invite` asks the person's name, then their title (college admin), branch (HOD) or
  branch + year + section (class teacher, CR). Names show everywhere: "Uploaded by Kumar (CSE-B 1st year class
  teacher)". The bot warns if a class already has a class teacher.
- **Student join links:** whole college, a branch, or one class (a class link puts the student in that class, so
  they only type their ID). `/links` lists them; turn one off any time. `/joinposter` makes a printable QR poster.
- **New colleges:** `/addcollege Name` (you or a trusted admin), or anyone sends `/newcollege` and you approve it
  in `/colleges`.
- **`/colleges` dashboard:** people, files, searches and AI used today for every college; go into one, pause or
  resume it. `/go 2`, `/renamecollege 2 Name`, `/ailimit 2 500`.
- **Daily AI limit per college** (300 questions a day by default). After that: "Today's AI limit for your college
  is used up. Search still works. Try tomorrow."
- **Files for every college:** add `#allcolleges` to a caption.
- **People tools:** `/remove`, `/move`, `/staffname`, `/promote` (new academic year) with `/years 4`, and
  `/settings` (your college on one page).
- **Fixes:** Tanglish answers say "na", not the Telugu "ante" (Hinglish says "matlab"); a ⭐ on its own opens
  My files; Help mentions ⭐ My files and 🔁 repeated questions.
- **Safety:** a staff member can't lose their role by tapping someone else's invite; a student who joins another
  college starts fresh there.

## Install (about 5 minutes, same safe steps as v3.7)

```powershell
cd C:\Projects\campusbot
Expand-Archive "$HOME\Downloads\CampusBot-v4.0.zip" -DestinationPath "$HOME\Desktop\cb40" -Force
Get-Content "$HOME\Desktop\cb40\campusbot\campusbot\__init__.py"     # must say 4.0.0
Copy-Item "$HOME\Desktop\cb40\campusbot\campusbot\*" .\campusbot\ -Force
Copy-Item "$HOME\Desktop\cb40\campusbot\tests\*" .\tests\ -Force
Copy-Item "$HOME\Desktop\cb40\campusbot\*.md" . -Force
Copy-Item "$HOME\Desktop\cb40\campusbot\requirements.txt" . -Force
Copy-Item "$HOME\Desktop\cb40\campusbot\pyproject.toml" . -Force
Copy-Item "$HOME\Desktop\cb40\campusbot\.env.example" . -Force
git rm -q UPDATE-v3.7.md
pip install -r requirements-dev.txt                                        # adds qrcode (the QR poster)
python -m pytest 2>&1 | Select-Object -Last 1                              # must say 242 passed
git add .
git status                                                                 # no .env, no campusbot.db
git commit -m "v4.0: one bot, many colleges"
git push
```

- The test count: one test upgrades a real v3.7 database, and it reads the v3.7 code from your git history. In
  your project folder that works, so you see **242 passed**. (In a folder without git it says 241 passed, 1 skipped.)
- Render installs `qrcode` and deploys by itself in about 3–5 minutes. The database upgrades itself on start:
  everything you have becomes college #1, nothing is lost. Its nightly backup keeps working.

## After it's live (2 minutes, in Telegram)

1. `/renamecollege 1 JPR University`: your college's name (it's saved in the database only, never in the code).
2. `/settings`: check your college page (people, files, AI today, join code).
3. `/myid 24JUCS224` if `my seat` doesn't find you (you're the owner **and** a student).
4. `/colleges`: the dashboard (just your college for now).
5. Try `/invite` → 🎒 Students → 🏫 Whole college, then `/joinposter`.
6. Your current staff keep their roles. Give them their names: `/team`, then `/staffname 123456789 Name`.
