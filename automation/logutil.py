"""
Master log. Every run appends to logs/master.log at the project root so there
is always a record of what happened to each campaign (uri, image uploads with
their HTTP status + returned URL, campaign create result, and any errors) even
when nothing obvious shows on screen.
"""

import datetime
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(ROOT, "logs")
LOG_PATH = os.path.join(LOG_DIR, "master.log")


def log(msg, also_print=True):
    """Write a timestamped line to the master log (and, by default, the screen)."""
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    if also_print:
        print(msg)


def banner(title):
    """Section header in the log for a new run."""
    bar = "=" * 60
    log("", also_print=False)
    log(bar, also_print=False)
    log(title, also_print=False)
    log(bar, also_print=False)
