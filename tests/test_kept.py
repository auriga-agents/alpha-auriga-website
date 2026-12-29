"""tools/kept.py: reading and writing the kept states, the packages, and the literals. The rules run in cmd/sitepub/overlay_test.go, with both programs."""

import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
import zipfile

from tests import test_literals as literals
from tests.test_deploy import Computer, DEPLOY, FILES, LIVE, NEW, ZIPS, function, program
from tools import deploy as d, kept, pack_functions, settings

NODE = 'nodejs24.x'
CASES = d.ROOT / 'cmd/sitepub/testdata'  # cases that the Go tests read, too


def zipped(name, *more, mode=0o100755, size=10):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for one in (name, *more):
            entry = zipfile.ZipInfo(one)
            entry.create_system, entry.external_attr = 3, mode << 16
            bundle.writestr(entry, b'x' * size, compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()


class KeptTest(unittest.TestCase):
    def setUp(self):
        self.computer = Computer(self)
        self.computer.state.mkdir(mode=0o700)
        approved = patch.dict(d.SETTINGS['functions'], approved={name: [f] for name, f in LIVE.items()})
        approved.start()
        self.addCleanup(approved.stop)
        self.known = self.computer.known(FILES)
        self.good, self.own = self.computer.state / 'good', self.computer.state / 'packages'

    def test_files_and_directories_are_private_and_no_links(self):
        self.known.write('good', 'x.json', b'text')
        file = self.good / 'x.json'
        self.assertEqual((self.known.read('good', 'x.json'), file.stat().st_mode & 0o777, self.good.stat().st_mode & 0o777), (b'text', 0o600, 0o700))
        self.assertEqual(os.listdir(self.good), ['x.json'])  # nothing unfinished
        with self.assertRaises(FileNotFoundError):
            self.known.read('good', 'y.json')
        with self.assertRaises(FileNotFoundError):
            self.known.read('packages', 'x.json')
        for mode in (0o644, 0o640, 0o400, 0o700):
            file.chmod(mode)
            with self.subTest(mode=oct(mode)), self.assertRaisesRegex(kept.Refusal, 'only its owner'):
                self.known.read('good', 'x.json')
        file.chmod(0o600)
        with patch.object(kept.os, 'geteuid', return_value=os.geteuid() + 1), self.assertRaisesRegex(kept.Refusal, 'only its owner'):
            self.known.read('good', 'x.json')
        for mode in (0o755, 0o750, 0o500):
            self.good.chmod(mode)
            with self.subTest(directory=oct(mode)), self.assertRaisesRegex(kept.Refusal, 'only its owner'):
                self.known.read('good', 'x.json')
        self.good.chmod(0o700)
        (self.good / 'link.json').symlink_to('x.json')
        (self.good / 'directory.json').mkdir(mode=0o700)
        os.mkfifo(self.good / 'pipe.json', 0o600)
        for name, reason in (('link.json', 'regular file'), ('directory.json', 'regular file'), ('pipe.json', 'regular file')):
            with self.subTest(name=name), self.assertRaisesRegex(kept.Refusal, reason):
                self.known.read('good', name)
        self.good.rename(self.computer.state / 'elsewhere')
        self.good.symlink_to('elsewhere')
        with self.assertRaisesRegex(kept.Refusal, 'cannot be opened as a directory'):
            self.known.read('good', 'x.json')
        with self.assertRaisesRegex(kept.Refusal, 'cannot be opened as a directory'):
            self.known.write('good', 'x.json', b'other')
        self.assertEqual((self.computer.state / 'elsewhere/x.json').read_bytes(), b'text')

    def test_a_file_that_is_exchanged_after_the_look_is_not_read(self):
        """The look is at the open file. So another file under the name changes nothing, before or after it."""
        self.known.write('good', 'x.json', b'text')
        real = os.open

        def exchange(name, *args, **more):
            handle = real(name, *args, **more)
            if name == 'x.json':
                os.unlink(self.good / 'x.json')
                (self.good / 'x.json').write_text('other')
            return handle
        with patch.object(kept.os, 'open', exchange):
            self.assertEqual(self.known.read('good', 'x.json'), b'text')

    def test_a_file_has_a_limit(self):
        self.known.write('good', 'x.json', b'text')
        for limit, reason in ((3, 'too large'), (4, None)):
            with patch.dict(d.SETTINGS['limits'], file=limit):
                if reason:
                    with self.assertRaisesRegex(kept.Refusal, reason):
                        self.known.read('good', 'x.json')
                else:
                    self.known.read('good', 'x.json')

    def test_a_write_does_not_follow_a_link_and_replaces_a_half_file(self):
        self.known.write('good', 'x.json', b'text')
        bait = self.computer.root / 'bait'
        bait.write_text('keep')
        (self.good / 'x.json.new').symlink_to(bait)
        self.known.write('good', 'x.json', b'next')
        self.assertEqual((bait.read_text(), (self.good / 'x.json').read_bytes(), os.listdir(self.good)), ('keep', b'next', ['x.json']))

    def test_a_state_is_what_the_journal_says(self):
        self.computer.keep(FILES)
        entry = d.journal(self.computer.state)[-1]
        self.assertEqual(self.known.state(entry)['files'], FILES)
        file = self.good / f'{DEPLOY}.{entry["good"]}.json'
        for digest in (entry['good'], '0' * 64):
            (self.good / f'{NEW}.{digest}.json').write_bytes(file.read_bytes())
            (self.good / f'{NEW}.{digest}.json').chmod(0o600)
        for change, reason in (({'good': '0' * 64}, 'is damaged'), ({'manifest': '0' * 64}, 'not the one that the journal describes'), ({'settings': '0' * 64}, 'not the one that the journal describes'),
                               ({}, 'not the one that the journal describes')):  # the last one has only another ID
            with self.subTest(change=change), self.assertRaisesRegex(kept.Refusal, f'the kept state of deploy {NEW} {reason}|the kept state of deploy {NEW} is {reason}'):
                self.known.state(entry | {'deploy': NEW} | change)
        with self.assertRaises(FileNotFoundError):  # the name has the digest, so another one is another file
            self.known.state(entry | {'good': '0' * 64})
        for field in ('manifest', 'settings'):
            with self.subTest(field=field), self.assertRaises(kept.Refusal):
                self.known.state(entry | {field: '0' * 64})
        with self.assertRaises(FileNotFoundError):
            self.known.state(entry | {'good': ''})

    def test_packages(self):
        f = LIVE['chat']
        file = self.computer.root / f'packages/{f["package"]}.zip'
        self.assertEqual(self.known.packages({'chat': f}), {'chat': ZIPS['chat']})
        self.known.save_packages(ZIPS)
        self.assertEqual({p.name for p in self.own.iterdir()}, {f'{d.sha256(data)}.zip' for data in ZIPS.values()})
        file.unlink()
        self.assertEqual(self.known.package('chat', f), ZIPS['chat'])
        (self.own / file.name).write_bytes(program('other'))  # another package with the right form under this name
        with self.assertRaisesRegex(kept.Refusal, 'no approved package for function chat$'):
            self.known.package('chat', f)
        self.known.save_packages(ZIPS)  # writes it again
        self.assertEqual(self.known.package('chat', f), ZIPS['chat'])
        file.symlink_to(self.own / file.name)  # the right bytes, but a link: the own copy counts, and a person hears of it
        with patch('sys.stderr', new_callable=io.StringIO) as out:
            self.assertEqual(self.known.package('chat', f), ZIPS['chat'])
        self.assertIn('The approved package of function chat cannot be used: it is no regular file', out.getvalue())
        (self.own / file.name).unlink()
        with self.assertRaisesRegex(kept.Refusal, 'no approved package for function chat: it is no regular file'):
            self.known.package('chat', f)
        with self.assertRaisesRegex(kept.Refusal, 'unknown runtime'):
            self.known.package('version', LIVE['version'] | {'runtime': 'x'})

    def test_forms_of_packages(self):
        names = [file.replace('{name}', 'x') for file in d.SETTINGS['functions']['kinds'][NODE]['files']]
        packed = pack_functions.archive({name: name.encode() for name in names})
        good, limit = zipped('bootstrap'), 10
        kept.check_binary(good, 'bootstrap', limit)
        broken = bytearray(good)
        broken[41] ^= 255
        for what, data in {'another name': zipped('x'), 'two files': zipped('bootstrap', 'x'), 'no program': zipped('bootstrap', mode=0o100644), 'link': zipped('bootstrap', mode=0o120755),
                           'behind': good + b'x', 'before': b'x' + good, 'empty': b'', 'damaged': bytes(broken), 'too large': zipped('bootstrap', size=11), 'comment': good[:-2] + b'\x01\0x',
                           'comment that ends like none': good[:-2] + b'\x03\0x\0\0'}.items():
            with self.subTest(what), self.assertRaises(kept.Refusal):
                kept.check_binary(data, 'bootstrap', limit)
        for data, runtime, right in ((packed, NODE, True), (packed + b'x', NODE, False), (good, NODE, False), (packed, 'provided.al2', False)):
            f = function(data, runtime=runtime)
            (self.computer.root / f'packages/{f["package"]}.zip').write_bytes(data)
            with self.subTest(runtime=runtime, right=right):
                if right:
                    self.assertEqual(self.known.package('x', f), data)
                else:
                    with self.assertRaisesRegex(kept.Refusal, 'the package of function x: '):
                        self.known.package('x', f)

    def test_names_of_the_program(self):
        long = 'a' * 64
        for name in (f'{DEPLOY}.{long}.json', f'{long}.pending', f'{long}.zip', f'{DEPLOY}.{long}.json.new', f'{long}.zip.new'):
            self.assertTrue(self.known.has_form(name), name)
        for name in ('notes.txt', f'{DEPLOY}.zip', f'{DEPLOY}.json', f'{long}.json', f'{long}.{DEPLOY}.json', 'x.json', f'{DEPLOY}.{long}.json.old', f'x{DEPLOY}.{long}.json', DEPLOY, ''):
            self.assertFalse(self.known.has_form(name), name)

    def test_the_limits_of_a_function(self):
        limit = {'windowLimit': 60, 'windowSize': 60, 'aggregateBy': ['ip', 'domain']}
        f = LIVE['chat'] | {'routes': ['/api/x'], 'limit': [limit]}
        self.known.check_limits({'chat': f})
        for wrong in ([limit, limit], *([limit | change] for change in ({'windowSize': 181}, {'windowSize': 0}, {'windowLimit': 0}, {'aggregateBy': ['ip', 'ip']}, {'aggregateBy': ['x']}, {'aggregateBy': []}))):
            with self.subTest(wrong=wrong), self.assertRaises(kept.Refusal):
                self.known.check_limits({'chat': f | {'limit': wrong}})
        with self.assertRaisesRegex(kept.Refusal, '3 routes have a limit, and 2 are possible'):
            self.known.check_limits({'chat': f, 'version': f | {'routes': ['/api/y', '/api/z']}})

    def test_a_route_belongs_to_one_function(self):
        f = LIVE['chat'] | {'routes': ['/api/x/index']}
        self.known.check_routes({'/api/x/y.html': '', '/api/x.json': ''}, {'chat': f})
        with self.assertRaisesRegex(kept.Refusal, 'chat and version have the same route /api/x/index'):
            self.known.check_routes({}, {'chat': f, 'version': f})
        for file in ('/api/x/index', '/api/x.html', '/API/x/Index.HTM', '/api/x/index/index.html'):
            with self.subTest(file=file), self.assertRaisesRegex(kept.Refusal, f'hides the file {file}'):
                self.known.check_routes({file: ''}, {'chat': f})

    def test_a_cleaning_keeps_its_schedule(self):
        old = LIVE['chat'] | {'schedule': '@hourly', 'keepUntil': '2999-01-01T00:00:00Z'}
        state = self.known.new('x', '', FILES, {'chat': old})
        self.known.check_guarded([state], {'chat': old | {'keepUntil': '2999-01-01T00:00:01Z'}})
        for functions, reason in (({}, 'may not disappear before 2999'), ({'chat': old | {'schedule': ''}}, 'schedule of function chat may not change'),
                                  ({'chat': old | {'keepUntil': ''}}, 'may not end before'), ({'chat': old | {'keepUntil': '2998-12-31T23:59:59Z'}}, 'may not end before')):
            with self.subTest(reason=reason), self.assertRaisesRegex(kept.Refusal, reason):
                self.known.check_guarded([state], functions)
        over = self.known.new('x', '', FILES, {'chat': old | {'keepUntil': '2020-01-01T00:00:00Z'}})
        self.known.check_guarded([over], {})

    def test_the_answer_about_a_deploy(self):
        info = {'id': DEPLOY, 'site_id': d.SITE, 'state': 'ready', 'created_at': d.SETTINGS['site']['oldestDeploy'], 'functions_region': d.SETTINGS['site']['deployRegion'], 'functions_region_overrides': [], 'function_schedules': [],
                'available_functions': [{'n': name, 'd': f['package'], 'r': f['runtime']} for name, f in LIVE.items()]}
        self.assertEqual(self.known.listed(info, DEPLOY), LIVE)
        cron = {'name': 'x', 'cron': '@hourly'}
        for change, reason in (({'id': NEW}, 'shows another one'), ({'site_id': 'x'}, 'shows another one'), ({'state': 'error'}, 'not ready'), ({'created_at': None}, 'is from before'), ({'created_at': '2026-12-23T21:01:00.123Z'}, 'is from before'), ({'functions_region': 'x'}, 'unsupported settings'),
                               ({'functions_region_overrides': ['x']}, 'unsupported settings'), ({'functions_config': {'x': {}}}, 'unsupported settings'),
                               ({'function_schedules': [cron]}, 'a schedule without a function'), ({'function_schedules': [cron, cron]}, 'two schedules'),
                               ({'available_functions': [*info['available_functions'], info['available_functions'][0]]}, 'unexpected function'),
                               ({'available_functions': [{'d': 'x'}]}, 'unexpected name'), ({'available_functions': [{'n': 1}]}, 'unexpected name'), ({'available_functions': [{'n': '../x'}]}, 'unexpected name'),
                               ({'available_functions': [info['available_functions'][0] | {'rg': ''}]}, 'its own region or memory')):
            with self.subTest(change=change), self.assertRaisesRegex(kept.Refusal, reason):
                self.known.listed(info | change, DEPLOY)

    def test_tidying_up_keeps_what_is_needed(self):
        ids = [f'{number:024x}' for number in range(1, 5)]
        for deploy in ids:
            self.computer.keep(FILES, deploy)
        unfinished = f'{NEW}.{"0" * 64}.json.new'
        for name in ('notes.txt', f'{"0" * 64}.pending', unfinished):
            (self.good / name).write_text('x')
        self.known.save_packages(ZIPS)
        (self.own / f'{"0" * 64}.zip').write_text('x')
        with patch.dict(d.SETTINGS['state'], goodStates=1):
            d.note(self.computer.state, 'publish', 'live', deploy=ids[1], previous=ids[0])
            d.tidy(self.computer.host, ids[1])
            left = sorted(os.listdir(self.good))
            self.assertEqual([name.split('.')[0] for name in left], [ids[0], ids[1], ids[3], 'notes'])
            self.assertEqual(len(os.listdir(self.own)), len(ZIPS))
            (self.good / left[2]).write_text('damaged')
            (self.good / unfinished).write_text('x')
            with patch('sys.stderr', new_callable=io.StringIO) as out:
                d.tidy(self.computer.host, ids[1])
            self.assertIn('Cannot tidy up', out.getvalue())
            self.assertTrue((self.good / unfinished).exists())

    def test_the_same_lines_are_damaged(self):
        """The Go test of the same file is TestSameLines."""
        for one in json.loads((CASES / 'journal-lines.json').read_text())['cases']:
            line = bytes.fromhex(one['hex']) if 'hex' in one else one['line'].encode()
            with self.subTest(one['name']):
                self.assertEqual(d.read_journal(line + b'\n')[2], [] if one['good'] else [1])
        for one in json.loads((CASES / 'journal-lines.json').read_text())['journals']:
            with self.subTest(one['name']):
                self.assertEqual(d.read_journal(one['text'].encode())[2], one['damaged'])
                self.assertEqual(d.behind_damage(one['text'].encode(), one['damaged']), one.get('behind', 0))
                if 'baseline' in one:
                    self.assertEqual(d.baseline(d.read_journal(one['text'].encode())[0]) or '', one['baseline'])

    def test_a_line_never_has_half_a_character(self):
        """A name of the system with wrong bytes gets into the text of an error. The line must stay one that both programs read."""
        d.note(self.computer.state, 'draft', 'started', note='name \udcff')
        self.assertEqual(d.journal(self.computer.state)[-1]['note'], 'name \N{REPLACEMENT CHARACTER}')

    def test_a_run_cuts_no_whole_line_off(self):
        """The last line loses its end while a run goes on: that run has read it already. The Go test is TestLineWithoutItsEnd."""
        d.note(self.computer.state, 'draft', 'started')
        journal = self.computer.state / d.SETTINGS['state']['journal']
        data = journal.read_bytes()
        journal.write_bytes(data[:-1])
        with patch('sys.stderr', new_callable=io.StringIO) as out:
            d.note(self.computer.state, 'draft', 'done')
        self.assertIn('had lost its end', out.getvalue())
        self.assertTrue(journal.read_bytes().startswith(data))
        self.assertEqual([entry['state'] for entry in d.journal(self.computer.state)][-2:], ['started', 'done'])

    def test_the_rules_of_the_configuration(self):
        """The Go test of the same file is TestRulesOfTheConfiguration."""
        kept.check_configuration(d.SETTINGS)
        text = (CASES / 'configuration-cases.json').read_text()
        for number, one in enumerate(json.loads(text)['cases']):
            config = json.loads(json.dumps(d.SETTINGS))
            config['limits'] |= one.get('limits', {})
            config['functions'] |= {'approved': json.loads(text)['approved'], 'removed': {}}
            for place, value in json.loads(text)['cases'][number]['set']:
                at = config['functions']
                for step in place[:-1]:
                    at = at[step]
                at[place[-1]] = value

            def load():
                settings.check(config, d.SCHEMA, 'configuration')
                kept.check_configuration(config)
            with self.subTest(one['name']):
                if one['reason']:
                    with self.assertRaisesRegex((kept.Refusal, settings.ConfigurationError), one['reason']):
                        load()
                else:
                    load()

    def test_no_settings_in_the_code(self):
        known = set(literals.values(d.SETTINGS)) | set(d.SETTINGS['functions']['approved']) | set(d.SETTINGS['functions']['kinds'])
        fields = {'packages', 'good', 'packed', 'version', 'file', 'form', 'files', 'index', 'live', 'html', 'domain', 'ip', 'line', 'closed'}  # also names of fields and of a form
        modes = {0o755: 'mode of a program', 16: 'place of the mode in a zip'}
        code = Path(kept.__file__).read_text()
        self.assertEqual([x for x in literals.findings('kept.py', code, known - fields) if x[1] not in modes], [])
        self.assertTrue(literals.findings('kept.py', code + "\nx = 'provided.al2'", known))


if __name__ == '__main__':
    unittest.main()
