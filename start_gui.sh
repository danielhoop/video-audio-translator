#!/bin/sh
# Run this file in a terminal, or choose "Run in Terminal" in your file manager.
project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 1
gui_python=
if [ -x "$project_dir/.venv/bin/python" ]; then
    gui_python="$project_dir/.venv/bin/python"
else
    for candidate in python3.13 python3.12 python3.11 python3 python; do
        if command -v "$candidate" >/dev/null 2>&1 &&
            "$candidate" -c 'import sys; sys.exit(not ((3, 11) <= sys.version_info[:2] < (3, 14)))' >/dev/null 2>&1; then
            gui_python=$candidate
            break
        fi
    done
fi
if [ -z "$gui_python" ]; then
    printf '%s\n' 'Python 3.11, 3.12 or 3.13 is required. Install Python with Tk and venv support, then run this file again.'
    gui_status=1
else
    "$gui_python" "$project_dir/start_gui.py" "$@"
    gui_status=$?
fi
if [ "$gui_status" -ne 0 ] && [ -t 0 ]; then
    printf '\nSetup or startup failed. Press Enter to close: '
    read -r gui_reply
fi
exit "$gui_status"
