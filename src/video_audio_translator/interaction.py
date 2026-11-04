"""Shared terminal/launcher input transport, including setup restart children."""

import json
import os
import sys

GUI_INPUT_ENV = "VIDEO_AUDIO_TRANSLATOR_GUI_INPUT"
PROMPT_PREFIX = "\x1eVAT_INPUT:"


def gui_input_enabled():
    return os.environ.get(GUI_INPUT_ENV) == "1"


def read_input(prompt=""):
    if not gui_input_enabled():
        return input(prompt)
    sys.stdout.flush()
    sys.stderr.flush()
    print("\n" + PROMPT_PREFIX + json.dumps(str(prompt)), flush=True)
    response = sys.stdin.readline()
    if not response:
        raise EOFError
    value = json.loads(response)
    if value is None:
        raise EOFError
    return str(value)
