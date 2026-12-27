"""Rehearse an older Compose CLI using an isolated empty project."""
from argparse import Namespace
import os
from pathlib import Path
import secrets
import tempfile
from unittest.mock import patch

import backup


def main():
    project = 'dgcompat'+secrets.token_hex(6)
    run = backup.run
    compose = ['docker','compose','-p',project]
    received = []

    def legacy(*args):
        if args[-2:]==('start','--help'):
            return 'Usage: docker compose start [SERVICE...]'
        if args[-3:]==('--wait','--wait-timeout','90'):
            received.append(args)
        return run(*args)

    with tempfile.TemporaryDirectory() as tmp:
        override = Path(tmp)/'legacy.yaml'
        override.write_text("""services:
  silverhamu:
    ports: !reset []
    network_mode: none
    image: demiglace-silverhamu:self-01
  web:
    image: demiglace-web:self-01
  worker:
    image: demiglace-web:self-01
""")
        config = os.pathsep.join([str(backup.ROOT/'compose.yaml'),str(override)])
        with patch.dict(os.environ, COMPOSE_FILE=config, COMPOSE_PATH_SEPARATOR=os.pathsep):
            try:
                run(*compose,'up','-d','--no-build','--pull','never','--wait','--wait-timeout','90')
                ids = set(run(*compose,'ps','-q').splitlines())
                with patch.object(backup,'run',legacy):
                    backup.create(Namespace(project=project,archive=Path(tmp)/'test.dgb'),os.urandom(32))
                assert len(received)==1 and '--no-recreate' in received[0]
                assert len(ids)==3 and set(run(*compose,'ps','-q').splitlines())==ids
                for container in ids:
                    assert run('docker','inspect','-f','{{.State.Health.Status}}',container)=='healthy'
                print('PASS legacy start without --wait, 3 original containers healthy')
            finally:
                run(*compose,'down','-v')


if __name__ == '__main__':
    main()
