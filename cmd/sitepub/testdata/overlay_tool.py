"""Start tools/deploy.py against the server of the Go tests, on the loopback interface.

Arguments: repository, address of the server, waiting time, then the command line of tools/deploy.py. The caller sets
HOME to a directory with an invented token. The checks of the contents of an overlay and of the reviewed files of the
site have their own tests.
"""

import http.client
import io
import os
from pathlib import Path
import subprocess
import sys
import zipfile

root, server, wait, *command = sys.argv[1:]
sys.dont_write_bytecode = True
sys.path.insert(0, root)
from tools import deploy  # noqa: E402


class Loopback(http.client.HTTPConnection):
    def __init__(self, _host, timeout=None):
        super().__init__(server, timeout=timeout)


http.client.HTTPSConnection = Loopback
deploy.POLLS, deploy.POLL_SECONDS = 30, 0.01
deploy.SETTINGS['times']['unclearWait'] = wait
deploy.SAFE_ROLLBACKS = frozenset(['a' * 24, *(f'{number:024x}' for number in range(1, 50))])
# The packages of the test site. The name of a function stands in its program.
packages = [file.read_bytes() for file in Path(os.environ['TEST_PACKAGES']).glob('*.zip')]
programs = {zipfile.ZipFile(io.BytesIO(data)).read('bootstrap').split()[-1].decode(): data for data in packages}
deploy.build_functions = lambda: ('c' * 40, {name: programs[name] for name in deploy.FUNCTIONS})
deploy.check_contents = lambda files, published: {}
deploy.SITE_FILES = {'files': {}, 'kept': {}}  # this small site has none of the reviewed files
sys.argv = ['deploy.py', *command]
try:
    deploy.main()
except deploy.Refusal as error:
    sys.exit(f'Refused: {error}')
except (OSError, subprocess.SubprocessError, http.client.HTTPException, LookupError, ValueError, TypeError) as error:
    sys.exit(f'Refused: {type(error).__name__}: {error}')
