"""Inherited Windows settings for the review worker's child processes."""
import os


_WINDOWS = frozenset("""
SYSTEMROOT WINDIR SYSTEMDRIVE COMSPEC PATH PATHEXT TEMP TMP
USERPROFILE APPDATA LOCALAPPDATA HOMEDRIVE HOMEPATH
PROGRAMDATA PROGRAMFILES PROGRAMFILES(X86) PROGRAMW6432
PROCESSOR_ARCHITECTURE NUMBER_OF_PROCESSORS
""".split())


def child_env():
    return {key: value for key, value in os.environ.items() if key.upper() in _WINDOWS}
