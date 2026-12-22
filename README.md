# leppi-dl

A skill for Claude Code and Codex: say "download this" with a link, and the agent brings back a whole file. It splits big files into parts, continues after a break, checks the result, tells you every 3 minutes how it is going, and explains what was slow.

[По-русски ↓](#по-русски)

Made after a 17 GB file kept crawling in the browser. There is no app to install and nothing to configure: the agent runs one small script.

## Install

Tell your agent:

> Install this skill for me: https://github.com/lepetytt/leppi-dl

Or do it yourself:

```bash
git clone https://github.com/lepetytt/leppi-dl ~/.agents/skills/leppi-dl
mkdir -p ~/.claude/skills && ln -s ~/.agents/skills/leppi-dl ~/.claude/skills/leppi-dl
```

The first line is for Codex, the second lets Claude Code see the same folder. Then open a new session. To update: `git -C ~/.agents/skills/leppi-dl pull`.

You need a Mac with Claude Code or Codex. The chat on claude.ai will not do: the script has to run on your computer.

Two free programs make it better, and the agent asks before installing them: `aria2` downloads in several connections (without it the file comes in one, but still resumes), `ffmpeg` joins videos that come in pieces.

```bash
brew install aria2 ffmpeg
```

## Use

- "Download this: `<link>`"
- "This download keeps breaking, can you get it?"
- "Why is it so slow?"

In Codex it is safer to name the skill: "download with leppi-dl: `<link>`".

While a long file is on its way, you get a line like this every 3 minutes:

```
video.mp4: 3.20 GB of 17.19 GB (18%), 7.2 MB/s, about 32 min left
```

## What it does and does not do

| Yes | No |
|---|---|
| Big files by a direct link: archives, datasets, models, video | YouTube |
| Resumes after a break, a restart or a lost connection, if the server allows it | Encrypted or paid video you have no access to |
| Videos in pieces (`.m3u8`) into one `.mp4` | Live streams |
| Checks the size, and the checksum if the site has one | Signing in for you |
| Says honestly when nothing can be made faster | Miracles: if your internet is the limit, it stays the limit |

It helps most with distant and weak servers. On GitHub or Hugging Face expect no extra speed, only the resuming. [What was measured](references/findings.md).

Download only what you have the right to download.

## Without an agent

```bash
python3 ~/.agents/skills/leppi-dl/scripts/dl.py check "<link>" --speed
python3 ~/.agents/skills/leppi-dl/scripts/dl.py get "<link>"
python3 ~/.agents/skills/leppi-dl/scripts/dl.py status
```

## Privacy

The script talks only to the server in your link. No accounts, no statistics. Progress is kept in `~/.cache/leppi-dl` without the link, because links can carry keys.

## What's in the folder

```
SKILL.md                  ← what the agent reads
scripts/dl.py             ← the tool: one Python file, no packages
tests/run.py              ← 20 tests against a local server that misbehaves on purpose
references/sources.md     ← Hugging Face, Google Drive, archive.org and others
references/findings.md    ← what was measured
```

Your own notes for the agent can go into `references/personal.md`; git ignores that file.

After a change: `python3 tests/run.py`, half a minute, no internet needed (the tests use `aria2` and `ffmpeg`).

## Not tested yet

Linux (it should mostly work), Windows (it will not), and a full download started from Codex.

## По-русски

Скилл для Claude Code и Codex. Пишешь «скачай» и ссылку, а агент приносит целый файл: делит его на части, продолжает после обрыва, проверяет, каждые 3 минуты пишет, сколько осталось, и объясняет, что тормозило.

**Поставить.** Напиши своему агенту:

> Поставь мне этот скилл: https://github.com/lepetytt/leppi-dl

Потом открой новый чат и попробуй: «скачай `<ссылка>`». В Codex лучше назвать скилл: «скачай через leppi-dl `<ссылка>`».

**Что нужно.** Mac и приложение Claude Code или Codex. Обычный чат на claude.ai не подойдёт. Агент может предложить поставить `aria2` и `ffmpeg`: это бесплатные программы, с первой файлы качаются в несколько потоков, вторая склеивает видео из кусков.

**Чего не умеет.** YouTube, защищённое и платное видео, вход на сайты за тебя. Если всё упирается в твой интернет, быстрее не станет, и агент так и скажет.

## License

MIT — see [LICENSE](LICENSE). Take it, change it, use it anywhere; keep the copyright line.
