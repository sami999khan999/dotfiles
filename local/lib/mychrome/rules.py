"""rules.py — what an agent may do in your Chrome without asking (my-chrome; host.py asks, the popup is
panels/mychromegui.py). Plain functions of what the page says about an element (page.js `about`), so they can be
tried without a browser. They catch mistakes and pages that try to steer an agent; in doubt they ask."""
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


def site(url):
    """What permission is given to: the host (www. off, the port kept). http, unless on this PC, is a site of its
    own: anyone on the way could be answering for it. None: not something an agent may open at all."""
    try:
        u = urlsplit(url or "")
        host, port = (u.hostname or "").rstrip(".").lower(), u.port
    except ValueError:
        return None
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
    if href and not href.startswith(("http://", "https://")) and not href.startswith("javascript:"):
        return "opens another app"
    if HARMLESS.search(name):
        return None
    # a link to a page only goes there, whatever its words; but some do things on the way
    goes = role == "link" and href.startswith("http") and not href.endswith("#")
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


def look_alike(name):
    """A word for the popup when a site's name may fool the eye."""
    return "its name uses look-alike letters" if "xn--" in name else None
