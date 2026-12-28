"""Make the script that seals and sends an entry of the survey: ts/seal.ts, its libraries and the settings in one file.

python3 -m tools.seal_script CONFIGURATION OUTPUT

It needs npm ci in the main directory (the libraries) and in functions/ (the program that puts them together), both with
--ignore-scripts. The same sources give the same bytes.
"""

import argparse
import json
from pathlib import Path
import subprocess
import sys

from tools import settings

ROOT = Path(__file__).resolve().parents[1]
KEYS = ('survey', 'format', 'keyId', 'infoPrefix', 'sealingKey', 'paddedBytes', 'apiPath', 'answersPath', 'requestSeconds', 'replies')


def script(configuration):
    config = settings.load(configuration)
    own = config['sealScript']
    for name in own['needs']:
        settings.require(config[name], f'The script needs the setting {name}')
    given = {key: config[key] for key in KEYS} | {'tooLong': config['page']['returns'], 'unclear': config['page']['unclear']}
    command = [ROOT / own['bundler'], own['source'], *own['arguments'], f'--define:{own["name"]}={json.dumps(given)}', f'--footer:js=/*! {own["notice"]} */']
    return subprocess.run(command, cwd=ROOT, check=True, capture_output=True).stdout


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('configuration', type=Path)
    parser.add_argument('output', type=Path)
    given = parser.parse_args()
    try:
        given.output.write_bytes(script(given.configuration))
    except (settings.ConfigurationError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(f'Refused: {error}')
