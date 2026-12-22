#!/usr/bin/env python3
"""Download large files reliably: find what is in the way, download, resume, verify.

  dl.py check <url> [--speed]            what the server allows; --speed compares 1 / 4 / 8 connections
  dl.py get   <url> [-o PATH] [-n 4]     download or resume, then verify
  dl.py hls   <m3u8 url> [-o PATH] [-q 720] [--list]
  dl.py status [--wait 180]              one line per download running now or just finished

Common: --dns 8.8.8.8      resolve names through this DNS server instead of the system one
        --headers FILE     request headers, one "Name: value" per line (keeps secrets off the command line)

Needs curl; aria2c for `get` with several connections; ffmpeg for `hls`. Standard library only.
Exit codes: 0 done and verified, 1 failed (run again to resume), 2 stopped on purpose, a person must decide.
"""
import argparse, concurrent.futures as cf, hashlib, json, os, re, shutil, signal, subprocess, sys, tempfile, threading, time
from urllib.parse import unquote, urljoin, urlsplit

UA = "Mozilla/5.0 (leppi-dl)"
ARGS = None
TMP = tempfile.TemporaryDirectory(prefix="dl-")  # mode 700, holds header files


def say(*a):
    print(*a, flush=True)


def stop(msg, code=2):
    say("STOP:", msg)
    if LOG:
        LOG.end("failed", msg)
    sys.exit(code)


def human(n):
    if n is None:
        return "size unknown"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.2f} {unit}"
        n /= 1000


def span(sec):
    m = max(1, round(sec / 60))
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"


# --- status --------------------------------------------------------------------------------------
# A download writes its progress to a small file every few seconds; `status` only reads those files,
# so any agent or terminal can ask, whoever started the download. The link is never written there:
# it may carry a key.

STATE = os.environ.get("DL_STATE") or os.path.expanduser("~/.cache/leppi-dl")
LOG = None


class Log:
    def __init__(self, path, size, done, unit="bytes"):
        """done() returns how much is ready, in bytes or in pieces."""
        os.makedirs(STATE, mode=0o700, exist_ok=True)
        self.file = os.path.join(STATE, hashlib.sha1(path.encode()).hexdigest()[:16] + ".json")
        self.done, self.seen, self.over = done, [], threading.Event()
        self.d = {"path": path, "size": size, "unit": unit, "pid": os.getpid(), "state": "running",
                  "start": time.time(), "first": done()}
        self.write()
        threading.Thread(target=self.loop, daemon=True).start()

    def write(self):
        now, v = time.time(), self.done()
        self.seen = [x for x in self.seen if now - x[0] <= 60] + [(now, v)]
        t0, v0 = self.seen[0]
        self.d.update(done=v, at=now, speed=max(0, v - v0) / (now - t0) if now - t0 >= 1 else None)
        with open(self.file + ".tmp", "w") as f:
            json.dump(self.d, f)
        os.replace(self.file + ".tmp", self.file)

    def loop(self):
        while not self.over.wait(3):
            try:
                self.write()
            except OSError:
                pass  # progress is a courtesy, it must not break the download

    def end(self, state, note=""):
        if self.over.is_set():
            return
        self.over.set()
        self.d.update(state=state, note=note)
        try:
            self.write()
        except OSError:
            pass


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def status_lines():
    """(lines, how many are still running). A finished or broken download is reported once."""
    lines, running = [], 0
    for f in sorted(os.listdir(STATE)) if os.path.isdir(STATE) else []:
        if not f.endswith(".json"):
            continue
        f = os.path.join(STATE, f)
        try:
            with open(f) as h:
                d = json.load(h)
        except (OSError, ValueError):
            continue
        name = os.path.basename(d["path"])
        if d["state"] == "running" and alive(d["pid"]) and time.time() - d["at"] < 60:
            running += 1
            if d["unit"] == "pieces":
                got, pace = f"{d['done']} of {d['size']} pieces", ""
            else:
                got = f"{human(d['done'])} of {human(d['size'])}" if d["size"] else human(d["done"])
                pace = f", {d['speed'] / 1e6:.1f} MB/s" if d["speed"] else ""
            if d["size"]:
                got += f" ({min(99, int(100 * d['done'] / d['size']))}%)"
            # The last minute sets the pace: the average since the start hides a line that just died.
            if d["speed"]:
                left = max(0, (d["size"] or 0) - d["done"]) / d["speed"]
                pace += "" if not d["size"] else ", less than a minute left" if left < 60 else f", about {span(left)} left"
            elif d["speed"] == 0:
                pace = ", not moving right now"
            lines.append(f"{name}: {got}{pace}")
            continue
        took = span(d["at"] - d["start"])
        if d["state"] == "done":
            lines.append(f"DONE in {took}: {d['path']}")
        elif d["state"] == "running":
            lines.append(f"INTERRUPTED: {name}, the download was closed at {human(d['done']) if d['unit'] == 'bytes' else str(d['done']) + ' pieces'}. "
                         "The same command continues from here")
        else:
            lines.append(f"FAILED: {name}: {d.get('note') or 'stopped'}")
        os.remove(f)
    return lines, running


def cmd_status():
    until = time.time() + ARGS.wait
    while time.time() < until:
        # Come back early when something ends: nobody wants to learn about a failure 3 minutes late.
        time.sleep(min(3, max(0, until - time.time())))
        if not any_running():
            break
    lines, running = status_lines()
    for x in lines or ["No downloads."]:
        say(x)
    if not running:
        say("Nothing else is running, stop watching.")


def any_running():
    ds = []
    for f in os.listdir(STATE) if os.path.isdir(STATE) else []:
        if f.endswith(".json"):
            try:
                with open(os.path.join(STATE, f)) as h:
                    ds.append(json.load(h))
            except (OSError, ValueError):
                pass
    return bool(ds) and all(d["state"] == "running" and alive(d["pid"]) for d in ds)


# --- requests ------------------------------------------------------------------------------------

_dns = {}


def resolve(host):
    if host not in _dns:
        out = subprocess.run(["dig", "+short", "+time=3", "+tries=2", f"@{ARGS.dns}", host, "A"],
                             capture_output=True, text=True).stdout.split()
        ips = [x for x in out if re.fullmatch(r"[\d.]+", x)]
        if not ips:
            stop(f"{ARGS.dns} does not know the address of {host}", 1)
        _dns[host] = ips[0]
    return _dns[host]


def read_headers():
    if not ARGS.headers:
        return []
    with open(ARGS.headers) as f:
        return [x.strip() for x in f if ":" in x]


def curl(url, *extra, own=True):
    """curl command for one URL. own=False: another host, so the person's headers stay home."""
    u = urlsplit(url)
    cmd = ["curl", "-sS", "--globoff", "--connect-timeout", "15", "-A", UA]
    if ARGS.dns and u.hostname:
        port = u.port or (443 if u.scheme == "https" else 80)
        cmd += ["--resolve", f"{u.hostname}:{port}:{resolve(u.hostname)}"]
    if own and ARGS.headers:
        cfg = os.path.join(TMP.name, "curl.cfg")
        if not os.path.exists(cfg):
            with open(os.open(cfg, os.O_WRONLY | os.O_CREAT, 0o600), "w") as f:
                for h in read_headers():
                    f.write('header = "%s"\n' % h.replace("\\", "\\\\").replace('"', '\\"'))
        cmd += ["-K", cfg]
    return cmd + list(extra) + ["--", url]


def probe(url):
    """Follow redirects by hand and ask for one byte from the middle.

    Not `bytes=0-0`: some WebDAV servers read a zero end as "no end" and send the whole file.
    """
    first_host = urlsplit(url).hostname
    hdr = os.path.join(TMP.name, "head")
    for _ in range(10):
        own = urlsplit(url).hostname == first_host
        r = subprocess.run(curl(url, "-r", "1-1", "-D", hdr, "-o", os.devnull, "--max-filesize", "65536",
                                "--max-time", "30", "-w", "%{http_code}\n%{redirect_url}", own=own),
                           capture_output=True, text=True)
        code, _, nxt = r.stdout.partition("\n")
        if code in ("", "000"):
            return {"error": r.stderr.strip() or "no answer", "curl": r.returncode, "url": url}
        if nxt.strip() and code.startswith("3"):
            url = nxt.strip()
            continue
        break
    h = {}
    with open(hdr, errors="replace") as f:
        for line in f:
            if line.upper().startswith("HTTP/"):
                h = {}
            elif ":" in line:
                k, v = line.split(":", 1)
                h[k.strip().lower()] = v.strip()
    cr = re.match(r"bytes (\d+)-\d+/(\d+)", h.get("content-range", ""))
    code = int(code)
    size = int(cr.group(2)) if cr else (int(h["content-length"]) if code == 200 and "content-length" in h else None)
    return {"code": code, "url": url, "same_host": urlsplit(url).hostname == first_host,
            "ranges": bool(code == 206 and cr and cr.group(1) == "1"), "size": size,
            "type": h.get("content-type", "").split(";")[0].lower(),
            "etag": h.get("etag", ""), "modified": h.get("last-modified", ""),
            "disposition": h.get("content-disposition", ""), "retry_after": h.get("retry-after", "")}


def file_name(p, url):
    d = p["disposition"]
    m = re.search(r"filename\*\s*=\s*[^']*'[^']*'([^;]+)", d, re.I)
    name = unquote(m.group(1)) if m else ""
    if not name:
        m = re.search(r'filename\s*=\s*"?([^";]+)', d, re.I)
        name = m.group(1) if m else ""
    name = name or unquote(urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]) or "download"
    return re.sub(r'[/\\:\x00-\x1f]', "_", name).lstrip(".") or "download"


def explain(p):
    """One plain sentence about a reply that cannot be downloaded, or None."""
    if "error" in p:
        if p.get("curl") == 6:
            return "the site name is not found: either there is no internet or DNS does not answer for this site. Compare with --dns 8.8.8.8"
        return f"the server did not answer: {p['error']}"
    c = p["code"]
    if c in (401, 403):
        return f"no entry (code {c}): it needs a sign-in, the link has expired, or there is no access"
    if c == 404:
        return "there is no file at this link (code 404)"
    if c == 429:
        return "the server asks to wait (code 429)" + (f", {p['retry_after']} s" if p["retry_after"] else "")
    if c not in (200, 206):
        return f"the server answered with code {c}"
    return None


def looks_like_page(p, name):
    return p["type"] in ("text/html", "application/xhtml+xml") and not re.search(r"\.x?html?$", name, re.I)


# --- check ---------------------------------------------------------------------------------------

def speed(p, n, secs=5):
    """n separate connections at once, bytes thrown away; MB/s over the window and how many were refused."""
    step = p["size"] // n
    procs = [subprocess.Popen(curl(p["url"], "--http1.1", "--max-time", str(secs), "-r", f"{k * step}-",
                                   "-o", os.devnull, "-w", "%{http_code} %{size_download}", own=p["same_host"]),
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) for k in range(n)]
    got = refused = 0
    for x in procs:
        code, size = (x.communicate()[0].split() + ["0", "0"])[:2]
        if code == "206":
            got += int(size)
        else:
            refused += 1
    return got / secs / 1e6, refused


def cmd_check():
    p = probe(ARGS.url)
    bad = explain(p)
    if bad:
        stop(bad)
    name = file_name(p, ARGS.url)
    say(f"File:      {name}")
    say(f"Size:      {human(p['size'])}")
    say(f"Type:      {p['type'] or 'not given'}")
    say(f"In parts:  {'yes, can be split and resumed' if p['ranges'] else 'no, only whole and from the start'}")
    if looks_like_page(p, name):
        stop("the link leads to a web page, not a file: a sign-in, a warning or a preview page")
    if not ARGS.speed:
        return
    if not p["ranges"] or not p["size"] or p["size"] < 50e6:
        say("Speed not compared: the file is small or cannot be split.")
        return
    # There and back, so a drifting line does not favour one of the counts.
    res = {}
    for n in (1, 4, 8, 8, 4, 1):
        res.setdefault(n, []).append(speed(p, n))
    best = max(sum(v for v, _ in r) / len(r) for r in res.values())
    for n in sorted(res):
        v = [x for x, _ in res[n]]
        refused = max(r for _, r in res[n])
        say(f"{n} conn.:   {sum(v) / len(v):5.2f} MB/s  (runs: {', '.join(f'{x:.2f}' for x in v)})"
            + (f"  refused: {refused} of {n}" if refused else ""))
    usable = [n for n in sorted(res) if not any(r for _, r in res[n])] or [1]
    pick = next((n for n in usable if sum(v for v, _ in res[n]) / len(res[n]) >= 0.8 * best), usable[-1])
    one = sum(v for v, _ in res[1]) / len(res[1])
    say(f"Advice:    -n {pick}. " + (
        "One connection does not fill the line, splitting helps." if best > 1.5 * max(one, 0.01) else
        "Splitting gives almost nothing: the limit is the line or the server itself."))
    if pick > 1 and not shutil.which("aria2c"):
        say("Note:      aria2 is not installed, so `get` will use one connection. `brew install aria2` gives the rest.")
    if p["size"] and best > 0:
        t = p["size"] / best / 1e6
        say(f"Estimate:  {f'{t:.0f} s' if t < 90 else span(t)} or more for the whole file; usually longer, the line varies and the end goes slower")


# --- get -----------------------------------------------------------------------------------------

def on_disk(path):
    """Bytes really written. st_size lies while several parts are in flight: the file is sparse."""
    try:
        return os.stat(path).st_blocks * 512
    except FileNotFoundError:
        return 0


def stay_awake():
    if shutil.which("caffeinate"):
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])


def run_child(cmd):
    """Run the downloader; when we are told to stop, stop it too and let it save its progress."""
    child = subprocess.Popen(cmd)
    try:
        return child.wait()
    except KeyboardInterrupt:
        child.terminate()
        try:
            child.wait(15)
        except subprocess.TimeoutExpired:
            child.kill()
        raise


def aria(p, url, path, n, fresh):
    conf = os.path.join(TMP.name, "aria2.conf")
    with open(os.open(conf, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        # Headers go only to the host the person named, never to a redirect target.
        if p["same_host"]:
            f.writelines(f"header={h}\n" for h in read_headers())
    link = url if p["same_host"] or not ARGS.headers else p["url"]
    cmd = ["aria2c", f"--conf-path={conf}", "-x", str(n), "-s", str(n), "-k", "1M", "-U", UA,  # small, so free connections can take over a slow tail
           "--file-allocation=none", "--auto-file-renaming=false", "--max-tries=10", "--retry-wait=5",
           "--timeout=30", "--connect-timeout=15", "--console-log-level=warn", "--download-result=hide",
           # No live counter in a log: it would flood the agent's context, and `status` tells the same.
           "--summary-interval=0", *([] if sys.stdout.isatty() else ["--show-console-readout=false"]),
           f"--continue={'false' if fresh else 'true'}", f"--allow-overwrite={'true' if fresh else 'false'}",
           "-d", os.path.dirname(path), "-o", os.path.basename(path)]
    if ARGS.dns:
        cmd += ["--async-dns=true", f"--async-dns-server={ARGS.dns}", "--disable-ipv6=true"]
    return run_child(cmd + ["--", link])


def curl_get(p, path, fresh):
    extra = ["-f", "--speed-limit", "1", "--speed-time", "30", "-o", path] + ([] if fresh else ["-C", "-"])
    return run_child(curl(p["url"], *extra, own=p["same_host"]))


def cmd_get():
    p = probe(ARGS.url)
    bad = explain(p)
    if bad:
        stop(bad)
    name = file_name(p, ARGS.url)
    out = os.path.expanduser(ARGS.output or "~/Downloads/")
    path = os.path.abspath(os.path.join(out, name) if os.path.isdir(out) or out.endswith("/") else out)
    if looks_like_page(p, name):
        stop("the link leads to a web page, not a file: a sign-in, a warning or a preview page")
    os.makedirs(os.path.dirname(path), exist_ok=True)

    note = path + ".dl.json"  # says which file the partial download belongs to
    mine = {"size": p["size"], "etag": p["etag"], "modified": p["modified"]}
    if os.path.exists(path) and not os.path.exists(note):
        stop(f"the file is already there: {path} ({human(os.path.getsize(path))}). Not writing over it, give another name with -o")
    resuming = os.path.exists(note) and os.path.exists(path)
    if resuming:
        with open(note) as f:
            if json.load(f) != mine:
                stop(f"the file on the server has changed since last time, resuming would glue two versions together. "
                     f"Delete {path}, {path}.aria2 and {note} and start again")
    free = shutil.disk_usage(os.path.dirname(path)).free
    if p["size"] and p["size"] - on_disk(path) > free - 1e9:
        stop(f"not enough space: {human(p['size'])} needed, {human(free)} free")
    with open(note, "w") as f:
        json.dump(mine, f)

    has_aria = bool(shutil.which("aria2c"))
    n = min(ARGS.n, 16) if p["ranges"] and has_aria else 1
    # A server that cannot resume would send the file from the start again, so start clean.
    fresh = not p["ranges"]
    say(f"{'Resuming' if resuming and not fresh else 'Downloading'} {name}, {human(p['size'])}, connections: {n}")
    say(f"To: {path}")
    if p["ranges"] and not has_aria and ARGS.n > 1:
        say("aria2 is not installed, so one connection only")
    global LOG
    LOG = Log(path, p["size"], lambda: min(on_disk(path), p["size"] or 1 << 62))
    t0, idle, rc = time.time(), 0, 1
    while True:
        before = on_disk(path)
        rc = aria(p, ARGS.url, path, n, fresh) if has_aria else curl_get(p, path, fresh)
        if rc == 0:
            break
        idle = 0 if on_disk(path) > before + 1e6 and not fresh else idle + 1
        if idle >= 5:
            LOG.end("failed", f"five tries in a row without progress (code {rc})")
            say(f"FAILED: five tries in a row without progress (code {rc}). "
                + ("Run the same command again, it continues from the same place." if p["ranges"] else
                   "The server cannot resume, the next try starts from zero."))
            sys.exit(1)
        if n > 1:
            n = max(1, n // 2)  # 429 and friends: the server wants fewer connections
        wait = min(60, 5 * 2 ** idle)
        say(f"Interrupted (code {rc}), waiting {wait} s and going on, connections: {n}")
        time.sleep(wait)
    verify(p, path, name)
    os.remove(note)
    took = max(time.time() - t0, 1)
    size = os.path.getsize(path)
    LOG.end("done")
    say(f"DONE: {path}")
    say(f"{human(size)} in {took / 60:.1f} min" + ("" if resuming else f", {size / took / 1e6:.2f} MB/s on average"))


SUMS = {32: "md5", 40: "sha1", 64: "sha256", 128: "sha512"}


def verify(p, path, name):
    if os.path.exists(path + ".aria2"):
        stop("an .aria2 file is still there, the download is not finished. Run the same command again", 1)
    size = os.path.getsize(path)
    if p["size"] is not None and size != p["size"]:
        stop(f"wrong size: {size} bytes instead of {p['size']}", 1)
    with open(path, "rb") as f:
        head = f.read(512).lstrip().lower()
    if head.startswith((b"<!doctype html", b"<html")) and not re.search(r"\.x?html?$", name, re.I):
        stop("there is a web page inside the file, not what was asked for", 1)
    if ARGS.sum:
        h = hashlib.new(SUMS[len(ARGS.sum)])
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        if h.hexdigest() != ARGS.sum.lower():
            stop(f"wrong checksum: {h.hexdigest()}", 1)
        say("Verified: size and checksum match")
    else:
        say("Verified: " + ("size matches" if p["size"] is not None else
                             "finished without errors, but the server gave no size to compare with"))


# --- hls -----------------------------------------------------------------------------------------

def text(url):
    r = subprocess.run(curl(url, "-f", "-L", "--compressed", "--max-time", "40", "--retry", "3",
                            own=urlsplit(url).hostname == urlsplit(ARGS.url).hostname), capture_output=True)
    if r.returncode:
        stop(f"could not open {urlsplit(url).hostname}: {r.stderr.decode(errors='replace').strip()}", 1)
    return r.stdout.decode("utf-8", errors="replace")


def attrs(line):
    return {k: v.strip('"') for k, v in re.findall(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)', line)}


def media(url, folder, final):
    """Download every piece of one playlist and join them. Finished pieces are kept for a rerun."""
    t = text(url)
    if re.search(r"#EXT-X-(?:SESSION-)?KEY:(?!METHOD=NONE)", t):
        stop("the video is encrypted, those are not downloaded")
    if "#EXT-X-ENDLIST" not in t:
        stop("this is a live stream, it has no end yet")
    if "#EXT-X-BYTERANGE" in t:
        stop("the pieces lie inside one file, this script cannot do that")
    m = re.search(r"#EXT-X-MAP:(.*)", t)
    parts = ([attrs(m.group(1))["URI"]] if m else []) + [x.strip() for x in t.splitlines() if x.strip() and x[0] != "#"]
    secs = sum(float(x) for x in re.findall(r"#EXTINF:([\d.]+)", t))
    os.makedirs(folder, exist_ok=True)
    global LOG
    if LOG:
        LOG.over.set()  # the sound track comes second and gets its own count
    LOG = Log(final, len(parts), lambda: sum(1 for x in os.listdir(folder) if x.isdigit()) if os.path.isdir(folder) else len(parts), "pieces")

    def one(i):
        dst = os.path.join(folder, f"{i:06d}")
        src = urljoin(url, parts[i])
        if not os.path.exists(dst):
            r = subprocess.run(curl(src, "-f", "-L", "--retry", "5", "--retry-all-errors", "--retry-delay", "2",
                                    "--speed-limit", "1", "--speed-time", "30", "-o", dst + ".part",
                                    own=urlsplit(src).hostname == urlsplit(ARGS.url).hostname), capture_output=True)
            if r.returncode:
                return False
            os.replace(dst + ".part", dst)
        return True

    bad = done = 0
    ex = cf.ThreadPoolExecutor(min(ARGS.n, 8))
    try:
        for ok in ex.map(one, range(len(parts))):
            done += 1
            bad += not ok
            if done % max(1, len(parts) // 10) == 0:
                say(f"  pieces {done} of {len(parts)}")
    finally:
        ex.shutdown(cancel_futures=True)  # on a stop, finish only the pieces already in flight
    if bad:
        LOG.end("failed", f"pieces missing: {bad}, the rest are kept")
        say(f"FAILED: pieces missing: {bad}. Run the same command again, finished pieces are kept.")
        sys.exit(1)
    joined = folder + ".joined"
    with open(joined, "wb") as w:
        for i in range(len(parts)):
            with open(os.path.join(folder, f"{i:06d}"), "rb") as r:
                shutil.copyfileobj(r, w, 1 << 20)
    return joined, secs


def cmd_hls():
    url = ARGS.url
    t = text(url)
    if "#EXTM3U" not in t[:200]:
        stop("the link is not a video playlist (m3u8)")
    audio = None
    if "#EXT-X-STREAM-INF" in t:
        lines, variants = t.splitlines(), []
        for i, line in enumerate(lines):
            if line.startswith("#EXT-X-STREAM-INF"):
                a = attrs(line.split(":", 1)[1])
                link = next((x.strip() for x in lines[i + 1:] if x.strip() and x[0] != "#"), "")
                h = int((a.get("RESOLUTION") or "0x0").lower().split("x")[1])
                variants.append((h, int(a.get("BANDWIDTH", 0)), urljoin(url, link), a.get("AUDIO")))
        variants.sort(key=lambda v: v[:2])
        if ARGS.list:
            for h in sorted({v[0] for v in variants}):
                say(f"  {h or '?'}p")
            return
        fit = [v for v in variants if v[0] <= ARGS.quality] or variants[:1]
        best = fit[-1]
        for line in lines:
            a = attrs(line.split(":", 1)[1]) if line.startswith("#EXT-X-MEDIA:") else {}
            if a.get("TYPE") == "AUDIO" and a.get("URI") and a.get("GROUP-ID") == best[3]:
                if audio is None or a.get("DEFAULT") == "YES":
                    audio = urljoin(url, a["URI"])
        say(f"Quality: {best[0] or '?'}p")
        url = best[2]
    elif ARGS.list:
        say("Only one quality, nothing to choose from.")
        return
    if not shutil.which("ffmpeg"):
        stop("ffmpeg is needed")

    out = os.path.expanduser(ARGS.output or "~/Downloads/")
    path = os.path.abspath(os.path.join(out, "video.mp4") if os.path.isdir(out) or out.endswith("/") else out)
    if os.path.exists(path):
        stop(f"the file is already there: {path}. Not writing over it, give another name with -o")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    work = path + ".parts"
    os.makedirs(work, exist_ok=True)
    video, secs = media(url, os.path.join(work, f"v{ARGS.quality}"), path)
    inputs = ["-i", video]
    if audio:
        inputs += ["-i", media(audio, os.path.join(work, "a"), path)[0], "-map", "0:v", "-map", "1:a"]
    tmp = os.path.join(work, "out.mp4")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-c", "copy", "-movflags", "+faststart", tmp],
                       capture_output=True, text=True)
    if r.returncode:
        stop(f"ffmpeg could not build the file: {r.stderr[-400:]}", 1)
    got = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", tmp],
                               capture_output=True, text=True).stdout.strip() or 0)
    if abs(got - secs) > max(3, secs * 0.005):
        stop(f"wrong length: {got:.0f} s instead of {secs:.0f} s. The pieces are kept in {work}", 1)
    os.replace(tmp, path)
    LOG.end("done")
    shutil.rmtree(work)
    say(f"DONE: {path}")
    say(f"{human(os.path.getsize(path))}, {int(got // 3600)}:{int(got % 3600 // 60):02d}:{int(got % 60):02d}, length matches")


def main():
    global ARGS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "get", "hls"):
        s = sub.add_parser(name)
        s.add_argument("url")
        s.add_argument("--dns")
        s.add_argument("--headers")
        if name == "check":
            s.add_argument("--speed", action="store_true")
        else:
            s.add_argument("-o", "--output", metavar="PATH", help="an existing folder, a new folder ending in /, or the full file name; default ~/Downloads")
            s.add_argument("-n", type=int, default=4 if name == "get" else 8)
        if name == "get":
            s.add_argument("--sum", "--sha256", metavar="HEX", help="published MD5, SHA-1, SHA-256 or SHA-512, told apart by length")
        if name == "hls":
            s.add_argument("-q", "--quality", type=int, default=720)
            s.add_argument("--list", action="store_true")
    s = sub.add_parser("status")
    s.add_argument("--wait", type=float, default=0, metavar="SEC", help="report after this long, or as soon as something ends")
    ARGS = ap.parse_args()
    if ARGS.cmd == "status":
        return cmd_status()
    if urlsplit(ARGS.url).scheme not in ("http", "https"):
        stop("an http or https link is needed")
    if getattr(ARGS, "sum", None) and (len(ARGS.sum) not in SUMS or re.search(r"[^0-9a-fA-F]", ARGS.sum)):
        stop("this does not look like an MD5, SHA-1, SHA-256 or SHA-512 checksum")
    if getattr(ARGS, "n", 1) < 1:
        stop("at least one connection is needed")
    # Explicit handlers: a background job inherits "ignore Ctrl+C" from its shell, and a plain
    # SIGTERM would kill this script but leave aria2 downloading on its own.
    def halt(*_):
        raise KeyboardInterrupt
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, halt)
    if ARGS.cmd != "check":
        stay_awake()
    {"check": cmd_check, "get": cmd_get, "hls": cmd_hls}[ARGS.cmd]()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        if LOG:
            LOG.end("stopped", "stopped, the same command continues from here")
        say("\nStopped. The same command continues from here.")
        sys.exit(130)
