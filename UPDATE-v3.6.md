# Update to CampusBot v3.6 (5 minutes)

v3.6 includes everything from v3.5. The database upgrades itself on start (one new column for the language
setting). Nothing is lost.

## 1. Unzip to a temporary folder, then copy (safe way)

```powershell
dir $HOME\Downloads\CampusBot*
Expand-Archive -Path "$HOME\Downloads\CampusBot-v3.6.zip" -DestinationPath "$HOME\Desktop\cb36" -Force
Select-String -Path "$HOME\Desktop\cb36\campusbot\campusbot\__init__.py" -Pattern version
```

It must say `3.6.0`. Then copy the three parts into your project (code, tests, docs), one at a time:

```powershell
cd C:\Projects\campusbot
Copy-Item -Path "$HOME\Desktop\cb36\campusbot\campusbot\*" -Destination .\campusbot\ -Force
Copy-Item -Path "$HOME\Desktop\cb36\campusbot\tests\*" -Destination .\tests\ -Force
Copy-Item -Path "$HOME\Desktop\cb36\campusbot\*.md" -Destination . -Force
git rm -q UPDATE-v3.5.md
Select-String -Path campusbot\__init__.py -Pattern version
git status --short
```

Again `3.6.0`. In `git status` there must be **no `D` lines**, **no `.env`** and **no `campusbot.db`**.

## 2. Test, then push

```powershell
pip install -r requirements-dev.txt
python -m pytest
```

You should see **212 passed** (use `python -m pytest`, not plain `pytest`).

```powershell
git add .
git commit -m "v3.6: Tenglish/Tanglish/Hinglish replies, language setting, voice questions, follow-ups, menu folds away"
git push
```

Wait about 3 minutes for Render, then send `/start`.

## 3. Try it on your phone

| Try this | You should see |
|---|---|
| `IR ante enti?` with `/ask` in front | the answer in Tenglish ("Mee college files nundi: …"), English letters only |
| `cn qb kavali` | the CN question bank (the Tenglish words are ignored in search) |
| Send a 🎤 voice note: "IR ante enti" | "🎤 Vinnadi: IR ante enti", then the answer |
| Right after an answer: `inka vivaramga cheppu` | more detail on the same topic |
| Tap 💬 under an answer | the same, from a button |
| Tap **Tanglish** / **Hinglish** under an answer or Key points | the same content in that style |
| 🪪 My ID → 🌐 Language → Tenglish | every reply in Tenglish, even when you type in English (`/lang` works too) |
| Tap any menu button | the menu folds away; the ⊞ icon next to the message box brings it back |

## What changed (for your notes and interviews)

- **Mixed languages:** `detect()` finds Tenglish / Tanglish / Hinglish from common words (ante, enti, kavali /
  enna, venum, sollu / kya, hai, bhejo). The AI is told to write "ONLY in English letters, never Telugu/Tamil/
  Devanagari script". Tenglish filler words are ignored in search. Native script is still understood.
- **🌐 Language setting:** new `lang_pref` column; a chosen language always wins over detection.
- **🎤 Voice:** Gemini writes the voice note down in English letters. A question (what/ante/enna/kya…, a "?",
  or 7+ words) goes to Ask mode; anything else is a normal search. Telegram and WhatsApp.
- **💬 Follow-ups:** the last answer per student is remembered for 10 minutes; a short message with
  "more / explain / example / inka / innum / aur…" continues it (the earlier question and answer go to the model,
  which still answers only from the files).
- **Menu:** folds away after a tap instead of always covering the chat.
- Bug caught by the tests: the 💬 button's hidden English instruction switched Tenglish students to English. Fixed:
  button follow-ups keep the student's language.
- Tests: 201 → 212, on SQLite and Postgres. Search benchmark still 29/30.
