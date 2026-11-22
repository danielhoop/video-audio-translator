"""Schedule shutdown after a successfully completed command."""
import argparse
import os
import subprocess
import sys


def shutdown_delay(value):
    value = str(value).strip().lower()
    if value == 'true':
        return 300
    if value == 'false':
        return None
    if not value.isascii() or not value.isdigit():
        raise argparse.ArgumentTypeError('Expected true, false, or a nonnegative number of seconds.')
    return int(value)


def schedule_shutdown(seconds):
    if os.name == 'nt':
        subprocess.run(['shutdown', '/s', '/t', str(seconds)], check=True)
    elif sys.platform.startswith('linux') or sys.platform == 'darwin':
        # The native shutdown CLI accepts minute granularity. A detached helper
        # retains the requested second precision, including immediate shutdown.
        script = ('import subprocess,sys,time; time.sleep(int(sys.argv[1])); '
                  'subprocess.run(["shutdown", "-h", "now"], check=True)')
        subprocess.Popen([sys.executable, '-c', script, str(seconds)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    else:
        raise ValueError(f'Automatic shutdown is not supported on {sys.platform}.')
