"""The tests of the closed releases use the shells and scripts that these releases had."""

import json
from unittest.mock import patch

from tools import deploy

EARLIER = json.loads((deploy.ROOT / 'releases/earlier-shells.json').read_bytes())
SHELLS = patch.multiple(deploy, READING_SHELL=EARLIER['reading'], COLLECTION_SHELL=EARLIER['collection'], READING_SCRIPTS=EARLIER['scripts'])


def setUpModule():
    SHELLS.start()


def tearDownModule():
    SHELLS.stop()
