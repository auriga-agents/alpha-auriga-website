"""Start tools/deploy.py against the server of the Go tests, on the loopback interface.

Arguments: repository, configuration of the test site, then the command line of tools/deploy.py. OVERLAY_END ends the
program before a change on the disk with this number, and OVERLAY_STEPS names a file for the list of these changes. The
checks of the contents of an overlay and of the reviewed files of the site have their own tests.
"""

import http.client
import json
import os
from pathlib import Path
import signal
import sys

root, configuration, *command = sys.argv[1:]
sys.dont_write_bytecode = True
sys.path.insert(0, root)
from tools import deploy, kept  # noqa: E402

http.client.HTTPSConnection = http.client.HTTPConnection
deploy.SETTINGS.clear()
deploy.SETTINGS.update(json.loads(Path(configuration).read_text()))
# The schemas of the test site allow HTTP.
deploy.SCHEMA, deploy.HOST_SCHEMA = (json.loads((Path(configuration).parent / deploy.SETTINGS[name]).read_text()) for name in ('$schema', 'hostSchema'))
try:  # the program does this when it reads its own configuration
    kept.check_configuration(deploy.SETTINGS)
except kept.Refusal as error:
    sys.exit(f'Refused: {error}')
deploy.check_contents = lambda files, published: {}
deploy.SITE_FILES = {'files': {}, 'kept': {}}  # this small site has none of the reviewed files
steps = []


def step(name):
    steps.append(name)
    if os.getenv('OVERLAY_STEPS'):
        Path(os.environ['OVERLAY_STEPS']).write_text('\n'.join(steps))
    if str(len(steps)) == os.getenv('OVERLAY_END'):
        os.kill(os.getpid(), signal.SIGKILL)


kept.step = step
sys.argv = ['deploy.py', *command]
deploy.start()
