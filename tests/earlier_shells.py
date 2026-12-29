"""The tests of the closed releases use the shells, scripts and page styles that these releases had."""

import json
from unittest.mock import patch

from tools import deploy

EARLIER = json.loads((deploy.ROOT / 'releases/earlier-shells.json').read_bytes())
COLLECTION = deploy.ROOT / 'releases/2026-12-25-history-library'
FILES = {path: deploy.file_digest((COLLECTION / path[1:]).read_bytes()) for path in deploy.COLLECTION_FILES}
SHELLS = patch.multiple(deploy, READING_SHELL=EARLIER['reading'], COLLECTION_SHELL=EARLIER['collection'], READING_SCRIPTS=EARLIER['scripts'],
                        COLLECTION_FILES=FILES)


def setUpModule():
    SHELLS.start()


def tearDownModule():
    SHELLS.stop()
