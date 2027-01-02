"""rules.py — what an agent may do in your Chrome without asking (my-chrome; host.py asks, the popup is
panels/mychromegui.py). Plain functions of what the page says about an element (page.js `about`), so they can be
tried without a browser. They catch mistakes and pages that try to steer an agent; in doubt they ask."""
import json
import os
import re
from urllib.parse import urlsplit

# never, whatever is allowed (yours are added in ~/.config/my-chrome/sites.json, "blocked"). A name also covers
# what's under it. It can't know every bank: "bank" anywhere in the name is enough, unless you put that site under
# "always" in the same file yourself (a Burbank)
BLOCKED = """
1password.com bitwarden.com lastpass.com dashlane.com keepersecurity.com nordpass.com pass.proton.me passwords.google.com
paypal.com wise.com payoneer.com skrill.com neteller.com venmo.com cash.app revolut.com stripe.com stripe.network
checkout.com adyen.com braintreegateway.com bkash.com nagad.com.bd rocket.com.bd sslcommerz.com
coinbase.com binance.com kraken.com metamask.io blockchain.com
pay.google.com payments.google.com wallet.google.com
chromewebstore.google.com chrome.google.com
""".split()

# an extension's pages are a site too, named by its id. These never: password managers, wallets, and Claude's own, which
# keeps what it may do; any other whose name says it's one of the kind, unless you put it under "always" yourself
EXT = "chrome-extension://"
BLOCKED_EXT = """
nngceckbapebfimnlniiiahkandclblb aeblfdkhhhdcdjpifhhbdiojplfjncoa hdokiejnpimakedhajhdlcegeplioahd fdjamakpfbbddfjaooikfcpapjohcfmg
bfogiafebfohielmmehodmfbbebbbpei eiaeiblijfjekdanodkjadfinkhbfgcd ghmbeldphafepmbegfdlkpapadhbakde
nkbihfbeogaeaoehlefnkodbefgpgknn bfnaelmomeimhlpmgjnjophhpkkoljpa hnfanknocfeofbddgcijnmhnfnkdnaad
fcoeoabgfenejglbffodgkkbkcdhcgfn
""".split()
SECRETS = re.compile(r"pass ?(word|key|wd)|wallet|authenticator|vault|bitwarden|lastpass|dashlane|metamask", re.I)
CHROME = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "google-chrome")


_names = {}


def extension(ext_id):
    """The name of an installed extension, from Chrome's own list (or its folder, for one loaded from there); "" unknown."""
    if ext_id in _names:
        return _names[ext_id]
    try:
        with open(f"{CHROME}/Local State", encoding="utf-8") as f:
            profile = json.load(f)["profile"].get("last_used") or "Default"
        with open(f"{CHROME}/{profile}/Preferences", encoding="utf-8") as f:
            known = json.load(f)["extensions"]["settings"][ext_id]
        name = (known.get("manifest") or {}).get("name")
        if not name:
            with open(os.path.join(f"{CHROME}/{profile}/Extensions", known["path"], "manifest.json"), encoding="utf-8") as f:
                name = json.load(f)["name"]
        _names[ext_id] = " ".join(str(name).split())[:60]
        return _names[ext_id]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ""


def shown(name):
    """A site's name for people: an extension's own instead of its id."""
    if not (name or "").startswith(EXT):
        return name
    ext_id = name.removeprefix(EXT)
    return f"{extension(ext_id) or ext_id} (extension)"


def site(url):
    """What permission is given to: the host (www. off, the port kept). http, unless on this PC, is a site of its
    own: anyone on the way could be answering for it. An extension's page: its id, with the scheme. None: not something an
    agent may open at all."""
    try:
        u = urlsplit(url or "")
        host, port = (u.hostname or "").rstrip(".").lower(), u.port
    except ValueError:
        return None
    if u.scheme == "chrome-extension":
        return EXT + host if re.fullmatch("[a-p]{32}", host) and u.netloc.lower() == host else None
    if u.scheme not in ("http", "https") or not host or u.username or u.password:
        return None
    try:
        host = host.encode("idna").decode() if not host.isascii() else host      # look-alike letters show as xn--
    except UnicodeError:
        return None
    local = host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")
    name = host.removeprefix("www.") + (f":{port}" if port and port != (443 if u.scheme == "https" else 80) else "")
    return name if u.scheme == "https" or local else "http://" + name


def blocked(name, blocked=(), always=()):
    if name.startswith(EXT):
        ext_id = name.removeprefix(EXT)
        return ext_id in BLOCKED_EXT or name in blocked or (bool(SECRETS.search(extension(ext_id))) and name not in always)
    host = name.removeprefix("http://").split(":")[0]
    return any(host == b or host.endswith("." + b) for b in (*BLOCKED, *blocked)) or ("bank" in host and name not in always)


# words that do something others see, that costs money or that can't be taken back
STRONG = (r"delete|remove|erase|destroy|wipe|unsubscribe|pay|buy|purchase|check ?out|place (?:the |your )?order|order now|donate|"
          r"transfer|withdraw|deactivate|revoke|log ?out|sign ?out|close (?:my |your |the )?account|"
          r"মুছুন|ডিলিট|কিনুন|পেমেন্ট|حذف|شراء|ادفع|دفع|إلغاء الاشتراك")
WORDS = (STRONG + r"|send|submit|post|publish|share|reply|comment|tweet|repost|subscribe|discard|trash|archive|confirm|approve|"
         r"accept|agree|i understand|merge|deploy|release|disable|block|report|invite|grant|allow|authori[sz]e|install|save|"
         r"book|reserve|rent|bid|apply|join|leave|follow|connect|order|cancel (?=\S)|yes|finish|complete|"
         r"পাঠান|প্রকাশ|নিশ্চিত|জমা|إرسال|نشر|تأكيد|موافق|حفظ")
EDGE = r"(?<![^\W_])(?:%s)(?![^\W_])"      # whole words, in any script
STRONG, WORDS = re.compile(EDGE % STRONG, re.I), re.compile(EDGE % WORDS, re.I)
HARMLESS = re.compile(r"^((order by|sort)\b.*|(clear|remove|apply) (the )?(all )?filters?$|cancel$|close$|accept (all )?cookies$|"
                      r"(reject|decline) )", re.I)


def elsewhere(about):
    """Is its link to something that isn't a page: another app, or an extension other than the one it's on?"""
    href, here = about.get("href") or "", site(about.get("url")) or ""
    return bool(href) and not href.startswith(("http://", "https://", "javascript:")) and not (here.startswith(EXT) and site(href) == here)


def click(about):
    """Why a click on this must be asked about, or None."""
    if not about:
        return None
    name, role = about.get("name") or "", about.get("role") or ""
    href = about.get("href") or ""
    form = about.get("form") or {}
    if about.get("tag") == "iframe":
        return "is inside a frame of the page, and can't be seen from here"
    if role == "canvas":
        return "is on a drawing, so what's there can't be told"
    if about.get("field") and about.get("type") not in ("submit", "button", "image", "reset", "file"):
        words = STRONG if about.get("type") in ("checkbox", "radio") else None
        return f'says "{words.search(name)[0]}"' if words and words.search(name) else None
    if elsewhere(about):
        return "opens another app"
    if HARMLESS.search(name):
        return None
    # a link to a page only goes there, whatever its words; but some do things on the way
    goes = role == "link" and href.startswith(("http", EXT)) and not href.endswith("#")
    hit = (STRONG if goes else WORDS).search(name)
    if hit and (not goes or len(name.split()) <= 4):
        return f'says "{hit[0]}"'
    if form.get("submits") and not form.get("search"):
        return "sends a form"
    if not name and role in ("button", "clickable", "menuitem"):
        return "has no name"
    return None


SAFE_KEYS = {"tab", "shift+tab", "escape", "esc", "up", "down", "left", "right", "arrowup", "arrowdown", "arrowleft", "arrowright",
             "home", "end", "pageup", "pagedown", "ctrl+a", "control+a", "ctrl+c", "control+c"}


def key(combo, about):
    """The same for a key, given what has the focus (None: nothing has)."""
    k = combo.lower().replace(" ", "") or combo
    if k in SAFE_KEYS:
        return None
    about = about or {}
    if about.get("tag") == "iframe":
        return "goes to a frame of the page, and can't be seen from here"
    field = about.get("field") and about.get("type") not in ("checkbox", "radio", "submit", "button", "image", "reset", "file")
    if "enter" in k.split("+"):
        if not about:
            return "may confirm something on the page"
        if not field:
            return click(about)
        form = about.get("form") or {}
        if form.get("search") or about.get("role") == "searchbox":
            return None
        if form.get("fields") or about.get("multiline"):
            return "may send what's written"
        return "may send what's written" if about.get("role") != "combobox" else None
    if field and "+" not in k.removeprefix("shift+"):
        return None                                     # writing
    if k in ("space", ""):
        return click(about) if about else None
    return "may be a shortcut that does something on this site"


# what these answer or order is another thing each time, though the button says the same
ANEW = re.compile(EDGE % (r"yes|ok(?:ay)?|confirm|continue|proceed|agree|accept|approve|allow|authori[sz]e|grant|i understand|order|book|"
                          r"reserve|rent|bid|discard|trash|install|merge|deploy|release|নিশ্চিত|تأكيد|موافق"), re.I)


def repeats(kind, about):
    """May the user be offered to allow this step again for a while (host.py Session.confirm)? Only where the same words
    are the same thing: something with a name, that can be seen from here and costs, ends or answers nothing."""
    name = (about or {}).get("name") or ""
    if kind not in ("click", "key", "upload") or not name.strip() or about.get("tag") == "iframe" or about.get("role") == "canvas":
        return False
    if elsewhere(about):
        return False
    return not STRONG.search(name) and not ANEW.search(name)


# what the user may let agents do on a site without being asked (the Browser panel, Sites): a word decides which
GROUPS = ("save", "upload", "post", "delete")
SAVING = re.compile(r"save|حفظ|সেভ", re.I)
DELETING = re.compile(r"delete|remove|erase|discard|trash|মুছুন|ডিলিট|حذف", re.I)
POSTING = re.compile(r"send|submit|post|publish|share|reply|comment|tweet|repost|subscribe|archive|invite|apply|join|leave|follow|"
                     r"connect|finish|complete|পাঠান|প্রকাশ|জমা|إرسال|نشر", re.I)
WHOLE = re.compile(EDGE % (r"accounts?|profile|projects?|organi[sz]ation|workspace|repositor(?:y|ies)|repo|database|domain|team|channel|everything|all|"
                           r"permanently|forever"), re.I)


def groups(kind, about, reason):
    """Which of GROUPS a step that would be asked about is in, or None: it's asked about whatever was set. Paying, signing
    out, an account or a whole project deleted, a Yes / OK, and what can't be seen from here never are in one."""
    name = (about or {}).get("name") or ""
    if kind not in ("click", "key", "upload") or not name.strip() or about.get("tag") == "iframe" or about.get("role") == "canvas" \
            or elsewhere(about) or "shortcut" in reason:
        return None
    out = set()
    if kind == "upload":
        out.add("upload")
        reason = click(about) or ""
        if not reason:
            return out
    if kind == "key" and reason == "may send what's written":      # the field's name says nothing of what's done
        return {"post"}
    for m in WORDS.finditer(name):
        word = m[0]
        group = next((g for g, r in (("delete", DELETING), ("save", SAVING), ("post", POSTING)) if r.fullmatch(word)), None)
        if not group or group == "delete" and WHOLE.search(name):
            return None
        out.add(group)
    if reason == "sends a form":
        out.add("post")
    return out or None


def shareable(path, mime):
    """May this file go out without being asked about, where uploads may? Pictures, videos and sound, nothing hidden."""
    return (mime or "").split("/")[0] in ("image", "video", "audio") and not any(p.startswith(".") for p in path.split("/"))


def look_alike(name):
    """A word for the popup when a site's name may fool the eye, or says nothing."""
    if name.startswith(EXT) and not extension(name.removeprefix(EXT)):
        return "Chrome's list doesn't say which extension this is"
    return "its name uses look-alike letters" if "xn--" in name else None
