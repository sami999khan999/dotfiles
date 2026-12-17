"""imgrelay.py — agentmux's middle pane: runs the nested tmux client and lets pictures through.

  python3 -IS imgrelay.py tmux -L agents attach -t =<thread>

An agent wraps a picture (kitty graphics, ESC _ G … ESC \\) to get through one tmux. The agents server
takes that wrapping off, so the workspace's tmux would get the picture bare and drop it: an empty box
where Claude Code's thumbnail should be. The agents can't wrap twice, the kitty beside VS Code shows the
same threads through one tmux only. So the client runs on a pty of its own here, and its pictures are
wrapped again on the way out; everything else goes through untouched, both ways.
"""
import errno
import fcntl
import os
import pty
import select
import signal
import sys
import termios
import tty

START, END = b"\x1b_G", b"\x1b\\"
LIMIT = 1 << 20   # a picture command that never ends (kitty's are 4 KB pieces): let it go as it is


def wrap(cmd):
    return b"\x1bPtmux;" + cmd.replace(b"\x1b", b"\x1b\x1b") + END


class Pictures:
    """Wraps the picture commands in a stream that comes in arbitrary pieces."""

    def __init__(self):
        self.held = b""   # an unfinished command, or the first bytes of what may be one

    def feed(self, data):
        data, self.held = self.held + data, b""
        out, at = [], 0
        while True:
            i = data.find(START, at)
            if i < 0:
                keep = next((n for n in (2, 1) if data.endswith(START[:n])), 0)
                stop = max(len(data) - keep, at)
                out.append(data[at:stop])
                self.held = data[stop:]
                break
            out.append(data[at:i])
            j = data.find(END, i + len(START))
            if j < 0:
                if len(data) - i > LIMIT:
                    out.append(data[i:])
                else:
                    self.held = data[i:]
                break
            at = j + len(END)
            out.append(wrap(data[i:at]))
        return b"".join(out)


def write(fd, data):
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


def main(cmd):
    size = fcntl.ioctl(0, termios.TIOCGWINSZ, b"\0" * 8)
    before = termios.tcgetattr(0)
    ready, go = os.pipe()
    pid, fd = pty.fork()
    if pid == 0:
        os.close(go)
        os.read(ready, 1)   # the client starts once its pty has the pane's size
        os.execvp(cmd[0], cmd)
    os.close(ready)

    def resize(*_):
        fcntl.ioctl(fd, termios.TIOCSWINSZ, fcntl.ioctl(0, termios.TIOCGWINSZ, b"\0" * 8))

    fcntl.ioctl(fd, termios.TIOCSWINSZ, size)
    signal.signal(signal.SIGWINCH, resize)
    resize()   # a resize between the first look and the handler
    tty.setraw(0)
    os.close(go)
    pictures = Pictures()
    try:
        while True:
            ready_fds = select.select([0, fd], [], [])[0]
            if fd in ready_fds:
                try:
                    data = os.read(fd, 65536)
                except OSError as e:   # EIO: the client has gone
                    if e.errno != errno.EIO:
                        raise
                    break
                if not data:
                    break
                write(1, pictures.feed(data))
            if 0 in ready_fds:
                data = os.read(0, 65536)
                if not data:
                    break
                write(fd, data)
    except OSError:
        pass   # the pane was closed; the client goes with its pty
    finally:
        os.close(fd)
        try:
            termios.tcsetattr(0, termios.TCSADRAIN, before)
        except termios.error:
            pass
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
