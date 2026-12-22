#!/usr/bin/env python3
"""Runs dl.py against a local server that misbehaves on purpose. No internet needed. About a minute."""
import concurrent.futures as cf, hashlib, http.server, os, re, shutil, signal, subprocess, sys, tempfile, threading, time
DL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "dl.py")
ROOT = tempfile.mkdtemp(prefix="dl-test-")
DATA = os.urandom(1 << 20) * 24
SHA = hashlib.sha256(DATA).hexdigest()
live, etag, lock = {}, {"v": "one"}, threading.Lock()

class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        name = self.path.split("?")[0].strip("/")
        if name.startswith("hls/"):
            if "slow=1" in self.path or "slow" in self.headers.get("X-Slow", ""): time.sleep(2)
            return self.reply(200, open(os.path.join(ROOT, name), "rb").read(), {})
        if name == "redir": return self.reply(302, b"", {"Location": "/ok.bin"})
        if name == "login.zip": return self.reply(200, b"<!DOCTYPE html><html>login</html>", {"Content-Type": "text/html"})
        if name == "secret.bin" and self.headers.get("X-Key") != "42": return self.reply(403, b"no", {})
        if name == "gone": return self.reply(404, b"no", {})
        with lock: live[name] = live.get(name, 0) + 1
        try:
            if name == "limit.bin" and live[name] > 2: return self.reply(429, b"", {})
            h = {"ETag": '"%s"' % (etag["v"] if name == "change.bin" else "x"), "Content-Type": "application/octet-stream"}
            if name == "named": h["Content-Disposition"] = "attachment; filename*=UTF-8''%D0%B2%D0%B8%D0%B4%D0%B5%D0%BE%2F1.mov"
            data = DATA * 3 if name == "slow.bin" else DATA
            m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
            if not m or name == "norange.bin": return self.reply(200, data, h, name)
            a, b = int(m[1]), int(m[2] or 0) or len(data) - 1   # a zero end is ignored, like sabre/dav does
            b = min(b, len(data) - 1); h["Content-Range"] = f"bytes {a}-{b}/{len(data)}"
            self.reply(206, memoryview(data)[a:b + 1], h, name)
        finally:
            with lock: live[name] -= 1
    def reply(self, code, body, h, name=""):
        self.send_response(code)
        for k, v in h.items(): self.send_header(k, v)
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        pause = {"slow.bin": .064, "change.bin": .03, "resume.bin": .03, "term.bin": .03, "watch.bin": .05, "dead.bin": .05, "bare.bin": .02, "limit.bin": .01}.get(name, 0)
        try:
            for i in range(0, len(body), 65536):
                if name == "drop.bin" and i >= 3 << 20: self.close_connection = True; self.connection.close(); return
                self.wfile.write(body[i:i + 65536]); time.sleep(pause)
        except (BrokenPipeError, ConnectionResetError): self.close_connection = True

class S(http.server.ThreadingHTTPServer):
    request_queue_size = 64
    def handle_error(self, *a): pass
srv = S(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
U = f"http://127.0.0.1:{srv.server_port}/"

def run(*a, kill=None, term=None, state="state", path=None, home=None):
    p = subprocess.Popen([sys.executable, DL, *a], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True,
                         env={**os.environ, "DL_STATE": os.path.join(ROOT, state), **({"PATH": path} if path else {}), **({"HOME": home} if home else {})})
    if kill:
        time.sleep(kill); os.killpg(p.pid, signal.SIGINT)
    if term:   # only the script itself gets the signal, as when an agent stops a background job
        time.sleep(term); p.terminate()
    out = p.communicate(timeout=100)[0]
    return p.returncode, out
def d(n): p = os.path.join(ROOT, n); os.makedirs(p, exist_ok=True); return p + "/"
def same(p, data=DATA): return os.path.exists(p) and open(p, "rb").read() == data
def clean(dirname, only): return sorted(os.listdir(dirname)) == [only]

def t_plain(): c, o = run("get", U + "ok.bin", "-o", d("a"), "--sha256", SHA); return c == 0 and "connections: 4" in o and same(ROOT + "/a/ok.bin") and clean(ROOT + "/a", "ok.bin"), o
def t_no_downloads_folder():
    """A new home without ~/Downloads: make the folder, don't name the file after it."""
    c, o = run("get", U + "ok.bin", home=d("w")); return c == 0 and "DONE" in o and same(ROOT + "/w/Downloads/ok.bin"), o
def t_redirect(): c, o = run("get", U + "redir", "-o", d("b")); return c == 0 and same(ROOT + "/b/redir"), o
def t_norange(): c, o = run("get", U + "norange.bin", "-o", d("c")); return c == 0 and "connections: 1" in o and same(ROOT + "/c/norange.bin"), o
def t_limit(): c, o = run("get", U + "limit.bin", "-o", d("d"), "-n", "8"); return c == 0 and same(ROOT + "/d/limit.bin"), o
def t_drop(): c, o = run("get", U + "drop.bin", "-o", d("e"), "-n", "8"); return c == 0 and same(ROOT + "/e/drop.bin"), o
def t_login(): c, o = run("get", U + "login.zip", "-o", d("f")); return c == 2 and "web page" in o and not os.listdir(ROOT + "/f"), o
def t_gone(): c, o = run("get", U + "gone", "-o", d("g")); return c == 2 and "404" in o, o
def t_name(): c, o = run("get", U + "named", "-o", d("h")); return c == 0 and same(ROOT + "/h/видео_1.mov"), o
def t_badsum(): c, o = run("get", U + "ok.bin", "-o", d("i"), "--sum", "0" * 40); return c == 1 and "wrong checksum" in o, o
def t_md5():
    c, o = run("get", U + "ok.bin", "-o", d("i2"), "--sum", hashlib.md5(DATA).hexdigest()); c2, o2 = run("get", U + "ok.bin", "-o", d("i3"), "--sum", "xyz")
    return c == 0 and "checksum match" in o and c2 == 2 and not os.listdir(ROOT + "/i3"), o + o2
def t_keep():
    p = d("j") + "ok.bin"; open(p, "w").write("mine"); c, o = run("get", U + "ok.bin", "-o", d("j"))
    return c == 2 and open(p).read() == "mine", o
def t_resume():
    c1, o1 = run("get", U + "resume.bin", "-o", d("k"), "-n", "2", kill=3); part = os.stat(ROOT + "/k/resume.bin").st_blocks * 512
    c, o = run("get", U + "resume.bin", "-o", d("k"), "-n", "2")
    return c1 == 130 and part > 1e6 and c == 0 and "Resuming" in o and same(ROOT + "/k/resume.bin"), o1 + o
def t_stop_background():
    c1, o1 = run("get", U + "term.bin", "-o", d("q"), "-n", "2", term=3)
    left = subprocess.run(["pgrep", "-f", "aria2c.*term.bin"], capture_output=True, text=True).stdout.split()
    mine = [x for x in left if ROOT in subprocess.run(["ps", "-o", "args=", "-p", x], capture_output=True, text=True).stdout]
    c, o = run("get", U + "term.bin", "-o", d("q"), "-n", "2")
    return c1 == 130 and not mine and c == 0 and "Resuming" in o and same(ROOT + "/q/term.bin"), o1 + o
def t_no_aria2():
    """Without aria2 everything still works, one connection at a time."""
    p = d("bin"); [os.symlink(shutil.which(x), p + x) for x in ("curl",)]
    c1, o1 = run("get", U + "bare.bin", "-o", d("u"), kill=4, path=p); part = os.stat(ROOT + "/u/bare.bin").st_blocks * 512
    c, o = run("get", U + "bare.bin", "-o", d("u"), path=p)
    return c1 == 130 and 1e6 < part < len(DATA) and c == 0 and "connections: 1" in o and "aria2 is not installed" in o and "Resuming" in o and same(ROOT + "/u/bare.bin") and clean(ROOT + "/u", "bare.bin"), o1 + o
def t_status():
    c0, o0 = run("status", state="s1")
    with cf.ThreadPoolExecutor(1) as ex:
        f = ex.submit(run, "get", U + "watch.bin", "-o", d("s"), "-n", "2", state="s1"); time.sleep(6)
        c1, o1 = run("status", state="s1"); t0 = time.time()
        c2, o2 = run("status", "--wait", "180", state="s1"); quick = time.time() - t0 < 40; f.result()
    c3, o3 = run("status", state="s1")
    leak = any("127.0.0.1" in open(os.path.join(ROOT, "s1", x)).read() for x in os.listdir(ROOT + "/s1"))
    return ("No downloads" in o0 and re.search(r"watch\.bin: .* of 25\.17 MB \(\d+%\), [\d.]+ MB/s, (about|less)", o1) and "stop watching" not in o1
            and quick and "DONE" in o2 and "stop watching" in o2 and "No downloads" in o3 and not leak), o0 + o1 + o2 + o3
def t_status_dead():
    e = {**os.environ, "DL_STATE": os.path.join(ROOT, "s2")}
    p = subprocess.Popen([sys.executable, DL, "get", U + "dead.bin", "-o", d("t"), "-n", "2"], env=e, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    time.sleep(6); os.killpg(p.pid, signal.SIGKILL); p.wait()
    c, o = run("status", "--wait", "60", state="s2"); return "INTERRUPTED: dead.bin" in o and "stop watching" in o, o
def t_changed():
    run("get", U + "change.bin", "-o", d("l"), "-n", "2", kill=3); etag["v"] = "two"
    c, o = run("get", U + "change.bin", "-o", d("l")); return c == 2 and "has changed" in o, o
def t_headers():
    f = os.path.join(ROOT, "h.txt"); open(f, "w").write("X-Key: 42\n")
    c0, _ = run("get", U + "secret.bin", "-o", d("m")); c, o = run("get", U + "secret.bin", "-o", d("m"), "--headers", f)
    return c0 == 2 and c == 0 and same(ROOT + "/m/secret.bin"), o
def t_speed(): c, o = run("check", U + "slow.bin", "--speed"); return c == 0 and "-n 8" in o and "helps" in o, o
def t_hls():
    h = os.path.join(ROOT, "hls"); os.makedirs(h)
    for q, s in ((720, "1280x720"), (360, "640x360")):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size={s}:rate=25:duration=40", "-f", "lavfi", "-i", "sine=duration=40",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "-hls_time", "4", "-hls_list_size", "0",
            "-hls_segment_filename", f"{h}/{q}_%03d.ts", f"{h}/{q}.m3u8"], check=True)
    open(h + "/master.m3u8", "w").write("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=9,RESOLUTION=1280x720\n720.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=3,RESOLUTION=640x360\n360.m3u8\n")
    open(h + "/locked.m3u8", "w").write('#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="k"\n#EXTINF:4,\n720_000.ts\n#EXT-X-ENDLIST\n')
    c, o = run("hls", U + "hls/master.m3u8", "-o", d("n") + "v.mp4")
    c2, o2 = run("hls", U + "hls/master.m3u8", "--list"); c3, o3 = run("hls", U + "hls/locked.m3u8", "-o", d("o") + "v.mp4")
    os.rename(h + "/360_003.ts", h + "/x"); c4, o4 = run("hls", U + "hls/360.m3u8", "-o", d("p") + "v.mp4"); os.rename(h + "/x", h + "/360_003.ts")
    c5, o5 = run("hls", U + "hls/360.m3u8", "-o", d("p") + "v.mp4")
    f = os.path.join(ROOT, "slow.txt"); open(f, "w").write("X-Slow: slow\n"); t0 = time.time()
    c6, o6 = run("hls", U + "hls/360.m3u8", "-o", d("r") + "v.mp4", "-n", "1", "--headers", f, term=5); quick = time.time() - t0 < 12
    c7, o7 = run("hls", U + "hls/360.m3u8", "-o", d("r") + "v.mp4")
    return (c6 == 130 and quick and c7 == 0 and c == 0 and "720p" in o and clean(ROOT + "/n", "v.mp4") and "360p" in o2 and c3 == 2 and "encrypted" in o3
            and c4 == 1 and c5 == 0 and clean(ROOT + "/p", "v.mp4")), o + o2 + o3 + o4 + o5 + o6 + o7

tests = {k[2:]: v for k, v in list(globals().items()) if k.startswith("t_")}
fails = 0
with cf.ThreadPoolExecutor(6) as ex:
    fs = {k: ex.submit(v) for k, v in tests.items()}
    for k, f in fs.items():
        try: ok, out = f.result()
        except Exception as e: ok, out = False, repr(e)
        fails += not ok
        print(("ok    " if ok else "FAIL  ") + k, flush=True)
        if not ok: print("      " + out.strip().replace("\n", "\n      "))
shutil.rmtree(ROOT)
print("all passed" if not fails else f"failed: {fails}"); sys.exit(bool(fails))
