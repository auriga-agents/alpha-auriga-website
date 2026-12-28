"""Read a configuration file and check it against the JSON Schema that its "$schema" key names.

python3 -m tools.settings CONFIGURATION   # print the checked configuration as JSON, for the browser test

There are no default values: a missing or unknown key is refused by name. Only the part of JSON Schema in
`KEYWORDS` is understood, and a schema with any other keyword is refused.
"""

import argparse
import json
from pathlib import Path
import re

TYPES = {'object': dict, 'array': list, 'string': str, 'integer': int, 'number': (int, float)}
NOTES = {'$schema', 'title', 'description'}
KEYWORDS = NOTES | {'type', 'properties', 'required', 'additionalProperties', 'items', 'minItems', 'minProperties', 'minimum', 'pattern'}


class ConfigurationError(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise ConfigurationError(reason)


def unique(pairs):
    for i, (key, _) in enumerate(pairs):
        require(key not in dict(pairs[:i]), f'Repeated key: {key}')
    return dict(pairs)


def read(path):
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique)


def check(value, schema, where):
    unknown = schema.keys() - KEYWORDS
    require(not unknown, f'Unknown keyword in the schema of {where}: ' + ', '.join(sorted(unknown)))
    require(isinstance(value, TYPES[schema['type']]) and not isinstance(value, bool), f'{where} must be of type {schema["type"]}')
    if isinstance(value, dict):
        known, others = schema['properties'], schema['additionalProperties']
        require('minProperties' not in schema or len(value) >= schema['minProperties'], f'Too few entries: {where}')
        for key in schema['required']:
            require(key in value, f'Missing key: {where}.{key}')
        for key, item in value.items():
            require(key in known or others, f'Unknown key: {where}.{key}')
            check(item, known[key] if key in known else others, f'{where}.{key}')
    elif isinstance(value, list):
        require(len(value) >= schema['minItems'], f'Too few entries: {where}')
        for i, item in enumerate(value):
            check(item, schema['items'], f'{where}[{i}]')
    elif isinstance(value, str):
        require(re.fullmatch(schema['pattern'], value, re.S), f'Unexpected value: {where}')
    else:
        require(value >= schema['minimum'], f'Too small: {where}')


def load(path):
    path = Path(path)
    data = read(path)
    require(isinstance(data, dict) and isinstance(data.get('$schema'), str), 'Missing key: $schema')
    check(data, read(path.parent / data['$schema']), 'configuration')
    return data


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('configuration', type=Path)
    print(json.dumps(load(parser.parse_args().configuration), ensure_ascii=False))
