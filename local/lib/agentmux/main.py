# main.py — what `agentmux` runs (local/bin/agentmux, a launcher in sh, starts this): only the part a command
# needs is imported. Python keeps a module compiled but compiles a script on every run, so this stays short.
import os, sys

sys.path.insert(0, os.path.expanduser("~/.local/lib/agentmux"))
if sys.argv[1:2] == ["limits"]:   # Claude Code's status line command, run at every change (limits.py)
    import limits
    limits.main()
elif sys.argv[1:2] == ["hint"]:   # the message hook: kept light, the agent waits for it (hint.py)
    import hint
    hint.main(sys.argv)
else:
    import cli
    cli.main(sys.argv)
