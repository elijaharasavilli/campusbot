# Update to CampusBot v3.5 (5 minutes)

Your bot runs on Render, so you only push the new code. Render redeploys by itself, and the database
upgrades itself on start (new tables for downloads and key points, one new column for the trash). Nothing is lost.

## 1. Copy the new code over the old one

In PowerShell (the zip has a `campusbot` folder at the top, so extract to `C:\Projects`):

```powershell
Expand-Archive -Path "$HOME\Downloads\CampusBot-v3.5.zip" -DestinationPath C:\Projects -Force
cd C:\Projects\campusbot
Select-String -Path campusbot\__init__.py -Pattern version
```

You should see `3.5.0`.

## 2. Test, then push

```powershell
pip install -r requirements-dev.txt
pytest
git status
```

`pytest` should say **201 passed**. In `git status`, make sure there is **no `.env`** and **no `campusbot.db`**.

```powershell
git add .
git commit -m "v3.5: every match + Send all, hybrid Ask mode, Ask this file, Key points, delete confirm + trash, auto-hide, duplicate check, Popular"
git push
```

Wait about 3 minutes for Render to finish deploying, then send `/start` to the bot.

## 3. Try the new things (on your phone)

| Try this | You should see |
|---|---|
| Type `ir` | every IR file, and **📥 Send all** at the bottom (when you have 2+ IR files) |
| `/ask what is information retrieval` | an answer from your IR notes, with the file under it |
| Send just `/ask`, then the question as the next message | the answer (send `cancel` to stop) |
| Open a file → **📝 Key points** | main points + likely exam questions (the second time it's instant) |
| Open a file → **🤖 Ask this file** → type a question | an answer from that file only |
| Open a file as owner → **🗑 Delete** | "Delete …?" with Yes / Keep it. Then `/trash` → tap it to bring it back |
| Send the same PDF again | "This looks like a file that's already saved…" with Save anyway / Don't save |
| Tap **🔥 Popular** | the files opened most this week |
| `/autohide` | auto-hide is after 60 days (change with `/autohide 90` or `/autohide off`) |

If `/ask` still finds nothing, ask it as the owner: the bot then adds a 🛠 line saying how many files have
readable text. A scanned PDF with no text needs `/reindex` (AI reads it).

## What changed (for your notes and interviews)

- **Search:** a file is sent straight away only when it's the one file whose *name* has every word. Two or more
  such files: the full list plus Send all (up to 10). Files that only mention the words inside are one tap away.
- **Ask mode = hybrid retrieval:** BM25 keyword search over the same passages + Gemini meaning search, merged
  with reciprocal rank fusion. Keywords need no AI, so `/ask` works even when embeddings are missing or busy.
  Long files: up to 150 pages / 150 passages per file (was 40 / 60).
- **No dead ends:** when there's no answer, the files that came closest are offered.
- **Key points:** cached per file and language in a new `summaries` table.
- **Admin:** delete asks first, `/trash` (30 days), duplicate check (same name + size, or same text), `/autohide`.
- **🔥 Popular:** a `downloads_log` table; counted by different students, not taps.
- Tests: 187 → 201, all passing on SQLite and Postgres. Search benchmark still 29/30 without AI.
