"""Exercise both timeline workflows against separate synthetic databases."""
from pathlib import Path
import subprocess
import sys

if __name__ == '__main__':
    scope=['--scope'] if '--scope' in sys.argv else []
    for args in (['ops/wordmark_test.py'], ['ops/justice_test.py','--ui']):
        subprocess.run([sys.executable,'-u','-B','-X','utf8',*args,*scope],
                       cwd=Path(__file__).resolve().parents[1],check=True)
    if scope:
        print('PASS review scope 71')
