#!/usr/bin/python3 -IS
# host.py — the playing tab's video, from Chrome to the bar's player card. Chrome starts it (native messaging, sami.card_video,
# registered by `downloads enable`) while a tab with a video is heard, and ends it after: that its socket is there says there
# is a video. The card (config/waybar/bartips/video.c) connects while it's on screen; then the extension (local/lib/chrome/video.js)
# is told {"watch": true} and sends a small JPEG at a time, passed on as its length (4 bytes, big-endian) and itself.
# Nothing is kept or written; only this user can open the socket.
import base64, json, os, selectors, socket, struct, sys

SOCK = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "card-video.sock")
BEHIND = 1 << 19   # bytes a card may be behind before pictures are left out for it


def tell(watch):
    said = json.dumps({"watch": watch}).encode()
    os.write(1, struct.pack("=I", len(said)) + said)


def main():
    server = socket.socket(socket.AF_UNIX)
    mine = f"{SOCK}.{os.getpid()}"
    os.umask(0o177)
    server.bind(mine)
    server.listen(4)
    server.setblocking(False)
    os.rename(mine, SOCK)   # (one that is just ending may still have its own there)
    inode = os.stat(SOCK).st_ino
    sel, cards, got = selectors.DefaultSelector(), {}, bytearray()   # cards: socket -> what it hasn't taken yet
    sel.register(0, selectors.EVENT_READ)
    sel.register(server, selectors.EVENT_READ)

    def gone(card):
        sel.unregister(card)
        card.close()
        del cards[card]
        if not cards:
            tell(False)

    def push(card):
        try:
            del cards[card][:card.send(cards[card])]
        except BlockingIOError:
            pass
        except OSError:
            return gone(card)
        sel.modify(card, selectors.EVENT_READ | (selectors.EVENT_WRITE if cards[card] else 0))

    try:
        while True:
            for key, what in sel.select():
                if key.fileobj == 0:
                    data = os.read(0, 1 << 18)
                    if not data:
                        return
                    got += data
                    while len(got) >= 4 and len(got) >= 4 + (size := struct.unpack_from("=I", got)[0]):
                        picture = base64.b64decode(json.loads(bytes(got[4:4 + size])))
                        del got[:4 + size]
                        for card in list(cards):
                            if len(cards[card]) < BEHIND:
                                cards[card] += struct.pack(">I", len(picture)) + picture
                                push(card)
                elif key.fileobj is server:
                    card = server.accept()[0]
                    card.setblocking(False)
                    cards[card] = bytearray()
                    sel.register(card, selectors.EVENT_READ)
                    if len(cards) == 1:
                        tell(True)
                elif key.fileobj in cards:
                    if what & selectors.EVENT_READ:   # a card says nothing: it went
                        gone(key.fileobj)
                    else:
                        push(key.fileobj)
    finally:
        try:
            if os.stat(SOCK).st_ino == inode:
                os.unlink(SOCK)
        except OSError:
            pass


try:
    main()
except (BrokenPipeError, KeyboardInterrupt):
    sys.exit(0)
