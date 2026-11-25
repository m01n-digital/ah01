"""`python -m ah01`, and the script the launcher re-executes under the agent's process name.

When Python runs this file as a plain script (the PTY start does that so the process is called
`claude`, `codex` or `agy`), the package directory itself is on sys.path instead of its parent.
The two lines below put the import root back, without relying on a virtualenv being detected.
"""
import os
import sys

if __package__ in (None, ""):
    _here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or os.curdir) != _here]
    sys.path.insert(0, os.path.dirname(_here))

from ah01.cli import main  # noqa: E402  (after the path fix)

if __name__ == "__main__":
    sys.exit(main())
