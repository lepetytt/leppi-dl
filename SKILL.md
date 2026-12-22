---
name: leppi-dl
description: Downloads large files and videos reliably and, where possible, faster than a browser — splits the file into parts, resumes after a break, verifies the result, reports progress every 3 minutes and explains what was slow. Use whenever the user wants to download something large or troublesome — a link to an archive, dataset, model weights, video file or m3u8 stream, a browser download that crawls or keeps failing, "download this", "resume the download", "why is it so slow", «скачай», «докачай», «качается медленно», «обрывается» — even if they never mention connections or resuming.
---

# leppi-dl

The goal is that the person gets a whole file and understands what was in the way. Speed comes second: most of the time the trouble is a download that breaks and starts again from zero.

Answer in the person's language. The script prints English; translate its lines, don't paste them.

`scripts/dl.py` next to this file does the work. Below, `dl.py` means its full path.

```bash
python3 dl.py check "<link>"            # what the file is, can it be split and resumed
python3 dl.py check "<link>" --speed    # plus 1 / 4 / 8 connections compared, half a minute
python3 dl.py get   "<link>"            # download or resume into ~/Downloads, then verify
python3 dl.py hls   "<m3u8 link>" -o "<name>.mp4"   # a video in pieces → one mp4, 720p by default
python3 dl.py status                    # what is running now: how much, how fast, how long left
```

All options: `dl.py --help`. Exit codes: 0 — done and verified, 1 — interrupted, run the same command again, 2 — the script stopped on purpose, a person must decide.

**What it needs.** `python3` and `curl`. On a new Mac the first `git` or `python3` opens Apple's window offering the Command Line Tools: tell the person it is safe to agree, and wait. `aria2c` makes `get` use several connections; without it the download still works and resumes, one connection at a time. `ffmpeg` is needed for `hls` only. If one is missing and would help, say what it gives and ask before installing (`brew install aria2 ffmpeg` on a Mac). No Homebrew, or they say no: go on without it, don't make them set up Homebrew for one file.

## Steps

1. **See what the link is.** `check` takes a second and catches the usual trouble: a sign-in page instead of a file, an expired link, a server that cannot resume.
2. **Measure when there is a reason.** A file over a couple of gigabytes, or the question "why is it slow" at any size: `check --speed`. Use the number of connections it advises; it beats the default. Don't promise the measured speed, the real one is lower. Files under 50 MB are not compared, they end too soon to tell. The measurement downloads for half a minute at full speed and throws it away, so on mobile internet ask first.
3. **Download.** Asked to download, start right away. Longer than a couple of minutes: run it in the background, because an agent's commands have a time limit. Say roughly how long it will take, and start the watcher.
4. **It broke: same command.** It continues from the same place. Don't delete the `.aria2` and `.dl.json` files next to the download, it cannot resume without them.
5. **Trust only the `DONE` line.** The size on disk proves nothing: a file downloaded in parts looks almost full from the first seconds. If the site publishes a checksum (MD5, SHA-1, SHA-256), pass it with `--sum`.
6. **Answer briefly:** where the file is, how big, how long it took, and what slowed it down, if anything did.

## The watcher: a status every 3 minutes

For anything longer than five minutes, start it without asking. The person should not have to guess whether the download is still alive. One watcher covers all downloads.

**Claude Code.** The download runs as a background command, a reminder brings the status. Create it with `CronCreate` (load it through `ToolSearch` if you don't see it): `cron: "*/3 * * * *"`, `recurring: true`, and this prompt with the real path put in and written in the person's language:

> Download status: run `python3 <full path to dl.py> status` and answer with what it printed, translated, one line per download, nothing added. If it says "stop watching", find this reminder with CronList and delete it with CronDelete.

Make sure the reminder was created, and say when the first status will come. The background command may report the end earlier: then give the result once and delete the reminder.

**No `CronCreate`: Codex, subagents, other agents.** Repeat `python3 dl.py status --wait 180` and write the person one line each time. It waits 3 minutes, or returns at once when a download ends or breaks.

A status is one line, not a report. Say more only when something happened:

- "not moving right now" once is normal; twice in a row, say so and suggest what to do;
- `INTERRUPTED` or `FAILED`: run the same command again, it continues. If the second try fails too, stop and explain why.

The reminder lives while the session is open. If the person wants it less often, more often or not at all, do that.

## What is in the way and what to do

| Sign | Cause | What to do |
|---|---|---|
| 4–8 connections are clearly faster than one | a distant or weak server | `get -n` with the number from the measurement |
| The number of connections changes nothing | the person's internet or the server is the limit | download as is, say honestly that it cannot be made faster |
| Refusals, code 429 | the server dislikes many connections | fewer connections; the script also steps down by itself |
| "the site name is not found" | no internet, or DNS does not answer for the site | compare with `--dns 8.8.8.8` |
| A web page instead of a file, 401, 403 | a sign-in or a direct link is needed | find the direct link or ask the person; see below |
| Only whole, from the start | the archive is built on the fly | don't interrupt; better take files one by one than a folder |
| It keeps breaking | a weak connection | `get` resumes by itself; one or two connections can be steadier |

Without a measurement, 4 connections: in our tests four gave almost as much as sixteen, and it is easier on someone else's server. More than 8 only for a server that belongs to the person.

## Sign-ins and secrets

Never put passwords, tokens or cookies on the command line or in the chat: they stay in the history. Put the headers in a file with mode 600 (`Name: value`, one per line), pass it with `--headers`, and delete it after the download. Don't take cookies out of the browser yourself.

Don't download protected video (DRM, encryption) or paid content the person has no access to. The script stops on these; don't work around it.

## More

- `references/sources.md` — Hugging Face, Google Drive, Google Takeout, GitHub, archive.org and others. Read it when the link is from there.
- `references/findings.md` — what was measured. Read it when asked whether splitting helps at all.
- `references/personal.md` — the person's own notes, if they made such a file. Git ignores it.

In Codex the network and writing to `~/Downloads` are closed by default: ask for permission for the command, don't look for a way around. In Claude Code run a long download as a background command: an ordinary one is cut off after 10 minutes at most.

After changing the script, run `python3 tests/run.py`: half a minute, no internet needed.
