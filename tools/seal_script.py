"""Make the script that seals and sends an entry of the survey: its source, its libraries and the settings in one file.

python3 -m tools.seal_script CONFIGURATION

The finished script lies in the repository, because the publisher cannot make it. A test makes it again and compares.
This needs npm ci --ignore-scripts in functions/. The same sources give the same bytes.
"""

import argparse
import json
from pathlib import Path
import subprocess
import sys

from tools import settings

ROOT = Path(__file__).resolve().parents[1]
KEYS = ('survey', 'format', 'keyId', 'infoPrefix', 'sealingKey', 'paddedBytes', 'apiPath', 'answersPath', 'requestSeconds', 'replies', 'unsealed')


def check_times(config):
    """The cleaning begins after the last writing of a day and the last collection, and before the promised end."""
    day = 24
    settings.require(day < config['cleanCounterHours'] < config['counterHours'], 'cleanCounterHours must lie between one day and counterHours')
    settings.require(day + config['drainHours'] < config['cleanEntryDays'] * day and config['cleanEntryDays'] < config['holdingDays'],
                     'cleanEntryDays must lie between the end of the collection (one day and drainHours) and holdingDays')


def script(configuration):
    config = settings.load(configuration)
    check_times(config)
    own = config['sealScript']
    for name in own['needs']:
        settings.require(config[name], f'The script needs the setting {name}')
    given = {key: config[key] for key in KEYS} | {'tooLong': config['page']['returns'], 'unclear': config['page']['unclear']}
    command = [ROOT / own['bundler'], own['source'], *own['arguments'], f'--define:{own["name"]}={json.dumps(given)}', f'--footer:js=/*! {own["notice"]} */']
    return subprocess.run(command, cwd=ROOT, check=True, capture_output=True).stdout


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('configuration', type=Path)
    given = parser.parse_args()
    try:
        data = script(given.configuration)
        (ROOT / settings.read(given.configuration)['sealScript']['output']).write_bytes(data)
    except (settings.ConfigurationError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f'Refused: {error}')
