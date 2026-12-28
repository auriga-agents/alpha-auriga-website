"""The tests of the finished website need its build. Without one they are left out here, and they fail in the pipeline."""

import json
import os
import unittest

from tools import deploy

BUILD = deploy.ROOT / '_site'
LISTING = json.loads((deploy.ROOT / 'configuration/site.json').read_bytes())['listing']
PIPELINE = 'CI'  # Gitea and GitHub set this variable in every run


def needs(ready, reason):
    """Leave a class or a test out if something is not ready. In the pipeline this is an error."""
    if ready or not os.environ.get(PIPELINE):
        return unittest.skipUnless(ready, reason)

    def refuse(*_):
        raise AssertionError(f'The pipeline must not leave out this test: {reason}')

    def decorate(test):
        if isinstance(test, type):
            test.setUpClass = classmethod(refuse)
            return test
        return refuse
    return decorate


def build():
    """tools/site.py writes the list of the text copies last, so a build with this list is complete."""
    return needs((BUILD / LISTING).is_file(), 'needs the website build: bash build-all.sh')
