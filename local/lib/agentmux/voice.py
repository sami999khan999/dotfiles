"""voice.py — says out loud what happened to a thread: "Dotfiles, Claude 2, thread 3, finished."

    add()       from the process that shows the notification (cli.send_notification): one line in the queue, and a speaker
    speaker     this file run by itself: takes the queue, speaks, and ends, so nothing of it stays in memory
    voice.py get [id…]   downloads voices (none: the chosen one, and the one that speaks without internet)

Two kinds of voices (voices/voices.json, with a sample of each local one):
    online      Microsoft Edge's read-aloud voices, through edge-tts: Microsoft makes the speech, so the sentence is sent to
                it. No internet: a local voice says it
    local       Piper's, made on this PC
Both run in a Python of their own (~/.local/share/agentmux-voice, setup/setup-dev.sh).
No model of an agent is asked anything. What comes while it loads or speaks is said together ("Three threads finished: …").
Everything about it is set in the Voice panel (panels/voicegui.py, `agentmux voice panel`), kept in agentmux's settings."""
import fcntl, glob, hashlib, json, os, re, subprocess, sys, time

import lib

HOME = os.path.expanduser("~/.local/share/agentmux-voice")
PYTHON = f"{HOME}/env/bin/python"
HERE = os.path.dirname(os.path.realpath(__file__))
with open(f"{HERE}/voices/voices.json") as _f:
    _all = json.load(_f)
ONLINE, LOCAL = ({v["id"]: v for v in _all[k]} for k in ("online", "local"))
SPARE = "en_US-amy-medium"   # speaks when the online one can't
SOURCE = "https://huggingface.co/rhasspy/piper-voices/resolve/6992629d6fdfcf57cbf19cae34e747a532a390f6"
QUEUE, LOCK, SPEAKING, PLAYER = (os.path.join(lib.RUN, f"voice.{x}") for x in ("queue", "lock", "speaking", "player"))
OLD = 60   # seconds: later than this it's no news
NAMES = {"claude": "Claude", "codex": "Codex", "opencode": "Open Code", "agy": "Antigravity"}
SAMPLE = "This is how I tell you that a thread finished, or needs you."


# ---- the voices --------------------------------------------------------------------------------------
def model(voice):
    return f"{HOME}/voices/{voice}.onnx"


def have(voice):
    """It can speak now (an online one: edge-tts is installed)."""
    if voice in ONLINE:
        return bool(glob.glob(f"{HOME}/env/lib/python*/site-packages/edge_tts"))
    return voice in LOCAL and os.path.exists(PYTHON) and os.path.exists(model(voice)) and os.path.exists(model(voice) + ".json")


def local_voice(wanted=None):
    """The local voice to speak with: the wanted one, else the spare, else any there is; None without one."""
    return next((v for v in (wanted, SPARE, *LOCAL) if v in LOCAL and have(v)), None)


def installed():
    return have(next(iter(ONLINE))) or bool(local_voice())


def get(voice, progress=lambda done: None):
    """Downloads a local voice, checked by its sum. progress(0…1)."""
    import urllib.request
    v, path = LOCAL[voice], model(voice)
    lang, name, quality = voice.split("-")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for end, sha in ((".json", v["config"]), ("", v["sha256"])):   # (the model last: with it the voice is there)
        part, sums, done = f"{path}{end}.{os.getpid()}.part", hashlib.sha256(), 0
        try:
            with urllib.request.urlopen(f"{SOURCE}/en/{lang}/{name}/{quality}/{voice}.onnx{end}", timeout=30) as r, open(part, "wb") as f:
                while data := r.read(1 << 18):
                    f.write(data)
                    sums.update(data)
                    done += len(data)
                    if not end:
                        progress(done / v["size"])
            if sums.hexdigest() != sha:
                raise OSError("the download isn't the voice it should be")
            os.replace(part, path + end)
        finally:
            if os.path.exists(part):
                os.remove(part)


def remove(voice):
    for path in (model(voice), model(voice) + ".json"):
        if voice in LOCAL and os.path.exists(path):
            os.remove(path)


# ---- the queue ---------------------------------------------------------------------------------------
class Queue:
    """The waiting items, for one process at a time."""
    def __enter__(self):
        os.makedirs(lib.RUN, exist_ok=True)
        self.lock = open(LOCK, "w")
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        try:
            with open(QUEUE) as f:
                self.items = [json.loads(line) for line in f]
        except (OSError, ValueError):
            self.items = []
        self.was = list(self.items)
        return self

    def __exit__(self, *_):
        if self.items != self.was:
            with open(os.open(QUEUE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                f.writelines(json.dumps(i) + "\n" for i in self.items)
        self.lock.close()


def add(name, kind, project="", harness="", title="", **more):
    """Say what happened to thread name (kind: needs / done / error / exited, or test: a text and voice, or a sample, may be given)."""
    mine = lib.load_settings()["voice"]
    if not installed() or kind != "test" and (not lib.option("voice") or project in mine["muted"] or kind not in mine["kinds"]):
        return
    rec = lib.read_state().get("sessions", {}).get(name) or {}
    with Queue() as q:
        q.items = [i for i in q.items if i["name"] != name] + [
            {"name": name, "kind": kind, "project": project, "harness": harness, "title": title,
             "account": rec.get("account") or "main", "time": time.time(), **more}]
    me = [PYTHON if os.path.exists(PYTHON) else "python3", f"{HERE}/voice.py"]
    # a unit of its own: in the hook's place it would have the small CPU share of the agents' builds, and end with the thread
    env = [f"--setenv={k}={os.environ[k]}" for k in ("AGENTMUX_NS", "PATH") if os.environ.get(k)]
    try:
        ok = subprocess.run(["systemd-run", "--user", "--quiet", "--collect", *env, *me], capture_output=True).returncode == 0
    except OSError:
        ok = False
    if not ok:
        subprocess.Popen(me, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def forget(name):
    """You opened the thread or answered it: what waits to be said about it is old."""
    if os.path.exists(QUEUE) and os.path.getsize(QUEUE):
        with Queue() as q:
            q.items = [i for i in q.items if i["name"] != name]


def hush():
    """Stop talking: what it says now, and what waits."""
    with Queue() as q:
        q.items = []
    try:
        with open(PLAYER) as f:
            pid = int(f.read())
        with open(f"/proc/{pid}/comm") as f:
            if f.read().strip() == "pw-play":
                os.kill(pid, 15)
    except (OSError, ValueError):
        pass


# ---- the words ---------------------------------------------------------------------------------------
def spoken(name):
    """"portfolio-hub" -> "portfolio hub"; "" for one an English voice can't say."""
    name = " ".join(re.sub(r"[\W_]+", " ", name).split())
    return name if name.isascii() else ""


def place(project, mine):
    """The project, as you want it said."""
    return mine["says"].get(project) or spoken(lib.project_name(project)) or "a project"


def agent(harness, account):
    """"Claude 2": the agent, and which of its accounts by the name you gave it. A login (an address, digits) isn't read
    out: that one is its place in the list."""
    name = NAMES.get(harness, "the agent")
    shown = spoken(lib.account_label(harness, account))
    for start in (harness, name):
        if start and shown.lower().startswith(start.lower()):
            return f"{name} {shown[len(start):].strip()}".strip()
    try:
        known = lib.accounts(harness)
    except Exception:
        known = []
    if len(known) < 2:
        return name
    if shown and account != shown and not re.search(r"\d{3}", shown):
        return f"{name} {shown}"
    return f"{name} {known.index(account) + 1}" if account in known else name


def who(item, mine):
    """"dotfiles, Claude 2, thread 3": where it is, with as much as the panel says."""
    import notices
    bits = [place(item["project"], mine)]
    if "agent" in mine["parts"]:
        bits.append(agent(item["harness"], item.get("account") or "main"))
    number = item["name"].rsplit(lib.SEP, 1)[-1]   # (the # it has in the lists)
    if "number" in mine["parts"] and number.isdigit():
        bits.append(f"thread {number}")
    if "title" in mine["parts"]:
        named = lib.read_state().get("names", {}).get(item["name"])
        bits.append(spoken(named or notices.title_words(item.get("title", ""))))
    return ", ".join(b for b in bits if b)


def wants(name):
    """What the agent waits for, in a few words: which command or file it is, the notification shows."""
    import notices
    what = (notices.asked(name) or ["", ""])[0]
    if not what:
        return "needs you"
    if what == "Its plan is ready to review":
        return "has a plan ready to review"
    if what in notices.TOOLS.values():
        return "wants to " + what[0].lower() + what[1:-1].replace(" this ", " a ")
    return "wants to use a tool" if re.match(r"Use .*\?$", what) else "has a question"


def answer(name):
    """The first sentence of the thread's answer, for the ear: no code, no paths, no addresses. "" when it isn't English
    enough for the voice."""
    import notices
    rec = lib.read_state().get("sessions", {}).get(name) or {}
    text = lib.last_reply(rec.get("harness", ""), rec)
    text = re.sub(r"```.*?(```|\Z)", " ", text, flags=re.S)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"`([^`]*)`", lambda m: m[1] if re.fullmatch(r"[A-Za-z]+(-[A-Za-z]+)*", m[1]) else
                  "a file" if re.fullmatch(r"[\w~./-]*[/.][\w~./:-]+", m[1]) else "some code", text)
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"(?<![\w/])(?:[~.]{0,2}/[\w./-]*\w|[\w-]+/[\w.-]+/[\w./-]*\w|[\w-]+/[\w-]+\.\w+)", "a file", text)
    text = re.sub(r"^\s*#.*$", "", text, flags=re.M)   # (a heading says little alone)
    text = notices.first_words(text, least=20, most=200)
    letters = [c for c in text if c.isalpha()]
    if not letters or sum(c.isascii() for c in letters) < .9 * len(letters):
        return ""
    return re.sub(r" (?=[.,;:!?])", "", " ".join(re.sub(r"[^\w\s.,;:!?'’%$()-]+", " ", text).split()))


def count(n):
    return ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten")[n] if n <= 10 else str(n)


def listed(names):
    return ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else names[0]


def sentences(items, mine=None, reply=None):
    """What to say about these, what needs you first."""
    mine = mine or lib.load_settings()["voice"]
    out = []
    for kind, one, many in (("needs", "", "need you"), ("error", "stopped with an error", "stopped with an error"),
                            ("done", "finished", "finished"), ("exited", "quit", "quit")):
        these = [i for i in items if i["kind"] == kind]
        if len(these) == 1:
            told = who(these[0], mine)
            out.append(told[0].upper() + told[1:] + (", " if "," in told else " ") + (one or wants(these[0]["name"])) + ".")
            if kind == "done" and len(items) == 1 and (lib.option("voice-reply") if reply is None else reply):
                out.append(answer(these[0]["name"]))
        elif these:
            head = f"{count(len(these))} {'agents' if kind == 'exited' else 'threads'} {many}"
            places = list(dict.fromkeys(place(i["project"], mine) for i in these))
            if len(these) <= 3:   # each by its name; of more, where they are
                head += ": " + "; ".join(who(i, mine) for i in these)
            elif len(places) <= 4:
                head += ", in " + listed(places)
            out.append(head + ".")
    return " ".join(s for s in out if s)


# ---- when it's quiet ---------------------------------------------------------------------------------
def listening():
    """A program hears the microphone. (What reads the sound that plays, the bar's visualizer, has a monitor as its source.)"""
    def pactl(what):
        return json.loads(subprocess.run(["pactl", "-f", "json", "list", what], capture_output=True, text=True, timeout=3,
                                         env={**os.environ, "LC_ALL": "C.UTF-8"}).stdout or "[]")
    try:
        heard = [o["source"] for o in pactl("source-outputs") if not o.get("corked")]
        return bool(heard) and any(s["index"] in heard and not s["name"].endswith(".monitor") for s in pactl("sources"))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return False


def silenced():
    try:
        return subprocess.run(["swaync-client", "-sw", "-D"], capture_output=True, text=True, timeout=3).stdout.strip() == "true"
    except (OSError, subprocess.SubprocessError):
        return False


def night(mine, hour=None):
    """Within the quiet hours (they may go over midnight)."""
    a, b, now = mine["from"], mine["to"], time.localtime().tm_hour if hour is None else hour
    return mine["hours"] and (a <= now < b if a < b else now >= a or now < b)


def quiet(mine):
    return night(mine) or mine["dnd"] and silenced() or mine["mic"] and listening()


# ---- the speaker -------------------------------------------------------------------------------------
def load(voice):
    """A local voice, ready to speak (needs Piper's Python)."""
    import onnxruntime
    from piper_tts import PiperVoice
    from piper_tts.config import PiperConfig
    opts = onnxruntime.SessionOptions()   # two cores, for a second: the agents have the rest
    opts.intra_op_num_threads, opts.inter_op_num_threads = 2, 1
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    with open(model(voice) + ".json") as f:
        config = PiperConfig.from_dict(json.load(f))
    return PiperVoice(session=onnxruntime.InferenceSession(model(voice), opts, providers=["CPUExecutionProvider"]), config=config)


def make_local(voice, text, speed, path):
    import wave
    from piper_tts.config import SynthesisConfig
    if voice not in LOADED:
        LOADED[voice] = load(voice)
    with wave.open(path, "wb") as f:
        for i, part in enumerate(LOADED[voice].synthesize(text, SynthesisConfig(length_scale=1 / speed))):
            if not i:
                f.setnchannels(1)
                f.setsampwidth(2)
                f.setframerate(part.sample_rate)
                f.writeframes(bytes(part.sample_rate // 4 * 2))   # a sleeping headset swallows the first moment
            f.writeframes(part.audio_int16_bytes + bytes(part.sample_rate // 6 * 2))


LOADED = {}


async def fetch(voice, text, speed):
    """The sentence as an MP3 from Microsoft: it takes 1.5 s at most, but now and then a connection just hangs. So one that
    isn't done in 2.5 s gets another beside it, twice, and whichever is done first is used. (Audio Cursor tries again too.)"""
    import asyncio
    import edge_tts
    # it waits 10 s for the server's goodbye, with the whole sentence already here
    if hasattr(edge_tts.communicate, "ws_receive_timeout"):
        import aiohttp
        edge_tts.communicate.ws_receive_timeout = lambda s: {"timeout": aiohttp.ClientWSTimeout(ws_receive=s, ws_close=.5)}
    begun, got, tries, why = time.time(), [], set(), []

    async def once(n):
        got.append(b"")
        async for part in edge_tts.Communicate(text, voice, rate=f"{round((speed - 1) * 100):+d}%", connect_timeout=5, max_retries=0).stream():
            if part["type"] == "audio":
                got[n] += part["data"]
        return got[n]
    try:
        for n, wait in enumerate((2.5, 2.5, 5)):
            tries.add(asyncio.create_task(once(n)))
            ended, tries = await asyncio.wait(tries, timeout=wait, return_when=asyncio.FIRST_COMPLETED)
            for t in ended:
                if not t.exception():
                    if n:
                        print(f"{voice}: spoken at try {n + 1}, {time.time() - begun:.1f} s; received by each: {[len(g) for g in got]}", file=sys.stderr)
                    return t.result()
                why.append(repr(t.exception())[:200])
            if ended:   # it failed at once: a moment before the next
                await asyncio.sleep(.3)
        raise TimeoutError(f"{len(got)} tries, {time.time() - begun:.1f} s; received by each: {[len(g) for g in got]}; {why}")
    finally:
        for t in tries:
            t.cancel()


def make_online(voice, text, speed, path):
    import asyncio
    mp3 = path[:-4] + ".mp3"
    try:
        with open(mp3, "wb") as f:
            f.write(asyncio.run(fetch(voice, text, speed)))
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", mp3, "-af", "adelay=250:all=1", path], check=True, capture_output=True, timeout=8)
    finally:
        if os.path.exists(mp3):
            os.remove(mp3)


def make(voice, text, speed, path):
    """The sentence as a sound file; False when no voice can."""
    if voice in ONLINE and have(voice):
        try:
            make_online(voice, text, speed, path)
            return True
        except Exception as e:   # no internet, or the service is down (each library below has errors of its own)
            print(f"{voice}: {type(e).__name__}: {e}", file=sys.stderr)
    voice = local_voice(voice)
    if voice:
        make_local(voice, text, speed, path)
    return bool(voice)


def play(path, mine):
    loud = (mine["volume"] / 100) ** 2   # as the ear hears it
    p = subprocess.Popen(["pw-play", "--media-role", "Notification", "--volume", f"{loud:.3f}", path])
    with open(PLAYER, "w") as f:
        f.write(str(p.pid))
    try:
        p.wait(60)
    except subprocess.TimeoutExpired:
        p.kill()
    os.remove(PLAYER)


def speak():
    os.makedirs(lib.RUN, exist_ok=True)
    turn = open(SPEAKING, "w")
    try:
        fcntl.flock(turn, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return   # one speaks already: it takes the queue again when it's done
    path = os.path.join(lib.RUN, "voice.wav")
    time.sleep(.3)   # threads that end together are one sentence
    while True:
        mine = lib.load_settings()["voice"]
        with Queue() as q:
            if not q.items:
                turn.close()   # (still holding the queue: whoever adds next finds no speaker, and starts one)
                return
            tests = [i for i in q.items if i["kind"] == "test"]
            items = [i for i in q.items if i["kind"] != "test" and time.time() - i["time"] < OLD]
            q.items = []
        sample = tests and tests[-1].get("sample")
        if sample:   # a voice that isn't here yet
            play(f"{HERE}/voices/{sample}.ogg", mine)
            continue
        if tests:
            text, voice = tests[-1].get("text") or SAMPLE, tests[-1].get("voice") or mine["name"]
        else:
            text, voice = "" if not items or quiet(mine) else sentences(items, mine), mine["name"]
        if text and make(voice, text, mine["speed"], path):
            play(path, mine)
            os.remove(path)


if __name__ == "__main__":
    if sys.argv[1:2] == ["get"]:
        for v in sys.argv[2:] or dict.fromkeys([SPARE, lib.load_settings()["voice"]["name"]]):
            if v in LOCAL and not have(v):
                get(v)
            print(f"ok       voice {v}")
    else:
        speak()
