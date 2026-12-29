"""tools/publisher_job.py with a stand-in for the publisher and one for the program that sends messages. Nothing leaves the computer."""

import copy
import json
import os
from pathlib import Path
import plistlib
import stat
import subprocess
import sys
import tempfile
import time
import unittest

from tests import test_literals as literals
from tools import publisher_job as job

settings = job.settings  # the instance whose errors the program raises

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'configuration/publisher-job.example.json'
SCHEMA = ROOT / 'configuration/publisher-job.schema.json'

# Both do what the file "orders" beside them says: exit code, output, text for the stop file, seconds to wait.
PUBLISHER = '''#!/bin/sh
here=$(dirname "$0")/..
printf '%s\\n' "$*" >> "$here/started"
. "$here/orders"
[ -n "$STOPTEXT" ] && printf '%s\\n' "$STOPTEXT" > "$here/publisher/STOP"
[ -n "$WAIT" ] && exec sleep "$WAIT"
printf '%s\\n' "$OUTPUT"
exit "$CODE"
'''
SENDER = '''#!/bin/sh
here=$(dirname "$0")
printf '%s\\0' "$2" >> "$here/sent"
[ -e "$here/mute" ] && exit 1
exit 0
'''


class JobTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        for name in ('copy/configuration', 'copy/tools', 'publisher'):
            (self.dir / name).mkdir(parents=True)
        self.program('copy/sitepub', PUBLISHER)
        self.program('send', SENDER)
        (self.dir / 'copy/configuration/publisher.json').write_text('{"state": {"stop": "STOP"}}')
        (self.dir / 'host.json').write_text(json.dumps({'state': str(self.dir / 'publisher')}))
        for name in ('publisher_job.py', 'settings.py'):
            (self.dir / 'copy/tools' / name).write_bytes((ROOT / 'tools' / name).read_bytes())
        self.stop = self.dir / 'publisher/STOP'
        data = settings.read(EXAMPLE)
        data['$schema'] = str(SCHEMA)
        data['copy']['directory'] = str(self.dir / 'copy')
        data['copy']['digest'] = job.digest(data['copy'])
        data['host'] = str(self.dir / 'host.json')
        data['environment'] = {'PATH': '/usr/bin:/bin'}
        data['alarm'] |= {'command': [str(self.dir / 'send'), '--message', '{text}'], 'environment': {'PATH': '/usr/bin:/bin'}}
        data['state']['directory'] = str(self.dir / 'job')
        self.data = data
        self.now = 1_800_000_000
        self.orders()

    def program(self, name, text):
        file = self.dir / name
        file.write_text(text)
        file.chmod(stat.S_IRWXU)

    def orders(self, code=0, output='Nothing new.', stop='', wait=''):
        (self.dir / 'orders').write_text(f"CODE={code}\nOUTPUT='{output}'\nSTOPTEXT='{stop}'\nWAIT={wait}\n")

    def config(self, data=None):
        file = self.dir / 'job.json'
        file.write_text(json.dumps(data or self.data))
        return job.load(file)

    def run_pass(self, minutes=1, data=None):
        """One pass, this long after the last one. The texts that were sent in it."""
        self.now += round(minutes * 60)
        before = len(self.sent())
        c = self.config(data)
        self.code = job.one_pass(c, lambda: self.now)
        self.state = json.loads((self.dir / 'job/status.json').read_text())
        return self.sent()[before:]

    def sent(self):
        file = self.dir / 'sent'
        return file.read_text().split('\0')[:-1] if file.exists() else []

    def started(self):
        file = self.dir / 'started'
        return file.read_text().splitlines() if file.exists() else []

    def text(self, kind, reason=''):
        return self.data['texts'][kind].replace('{reason}', reason)

    def test_a_good_pass_is_silent(self):
        self.assertEqual(self.run_pass(), [])
        self.assertEqual(self.run_pass(), [])
        self.assertEqual(self.code, 0)
        self.assertEqual(self.started(), [f'watch --scope mip --publish --config {self.dir}/copy/configuration/publisher.json --host {self.dir}/host.json'] * 2)
        lines = (self.dir / 'job/passes.jsonl').read_text().splitlines()
        self.assertEqual([json.loads(line)['text'] for line in lines], ['Nothing new.'])  # the second one says nothing else
        self.assertEqual(stat.S_IMODE((self.dir / 'job').stat().st_mode), stat.S_IRWXU)

    def test_an_alarm_is_told_once_although_every_later_pass_ends_well(self):
        self.orders(3, 'ALARM: other bytes', '2026-12-29T13:00:00Z other bytes')
        self.assertEqual(self.run_pass(), [self.text('stopped', '2026-12-29T13:00:00Z other bytes\nExit code 3. ALARM: other bytes')])
        self.orders(0, 'Stopped: other bytes')
        for _ in range(3):
            self.assertEqual(self.run_pass(), [])
            self.assertEqual((self.code, self.state['kind']), (1, 'stopped'))

    def test_a_stop_file_is_told_even_if_nobody_saw_the_alarm(self):
        self.stop.write_text('by hand')
        self.assertEqual(self.run_pass(), [self.text('stopped', 'by hand')])

    def test_a_stop_file_that_cannot_be_read_or_leads_nowhere_counts(self):
        self.stop.symlink_to(self.dir / 'nowhere')
        self.assertEqual(len(self.run_pass()), 1)
        self.assertEqual(self.state['kind'], 'broken')

    def test_an_alarm_without_a_stop_file_is_told(self):
        self.orders(3, 'ALARM: disk full')
        self.assertEqual(self.run_pass(), [self.text('stopped', 'ALARM: disk full')])

    def test_the_next_stop_file_is_told_before_the_all_clear(self):
        self.stop.write_text('first')
        self.assertEqual(len(self.run_pass()), 1)
        self.stop.unlink()
        self.assertEqual(self.run_pass(), [])
        self.stop.write_text('second')
        self.assertEqual(self.run_pass(), [self.text('stopped', 'second')])

    def test_a_refusal_is_told_only_if_it_stays(self):
        self.orders(1, 'Refused: no network')
        for _ in range(10):
            self.assertEqual(self.run_pass(), [])
        self.assertEqual(self.run_pass(), [self.text('refused', 'Refused: no network')])
        self.assertEqual(self.run_pass(60), [])

    def test_a_good_pass_begins_the_patience_again(self):
        for _ in range(4):
            self.orders(1, 'Refused: no network')
            for _ in range(8):
                self.assertEqual(self.run_pass(), [])
            self.orders()
            self.assertEqual(self.run_pass(), [])

    def test_changing_kinds_of_failure_are_one_trouble(self):
        told = []
        for i in range(20):
            self.orders(75 if i % 2 else 1, 'x')
            told += self.run_pass()
        self.assertEqual(told, [self.text('refused', 'x')])

    def test_another_release_is_told_only_if_it_stays(self):
        self.orders(75, 'Busy')
        self.assertEqual([self.run_pass(10) for _ in range(4)], [[], [], [], [self.text('busy', 'Busy')]])

    def test_the_all_clear_comes_once_and_not_too_early(self):
        self.stop.write_text('x')
        self.run_pass()
        self.stop.unlink()
        for _ in range(10):
            self.assertEqual(self.run_pass(), [])
            self.assertEqual(len(self.state['told']), 1)
        self.assertEqual(self.run_pass(), [self.text('fine')])
        self.assertEqual(self.run_pass(30), [])
        self.assertEqual(self.state['told'], [])

    def test_no_all_clear_for_a_trouble_that_nobody_was_told_of(self):
        self.orders(1, 'x')
        self.run_pass()
        self.orders()
        self.assertEqual([self.run_pass(20), self.run_pass(20)], [[], []])

    def test_good_and_broken_passes_in_turn_do_not_send_each_time(self):
        told = []
        for i in range(30):
            self.orders(0 if i % 2 else 9)
            told += self.run_pass()
        self.assertEqual(len(told), 1)

    def test_an_unknown_end_is_told_at_once(self):
        self.orders(9, 'panic')
        self.assertEqual(self.run_pass(), [self.text('broken', 'Exit code 9. panic')])

    def test_a_signal_is_told_at_once(self):
        self.program('copy/sitepub', '#!/bin/sh\nkill -9 $$\n')
        self.data['copy']['digest'] = job.digest(self.data['copy'])
        self.assertEqual(len(self.run_pass()), 1)
        self.assertEqual(self.state['kind'], 'broken')

    def test_the_limit_ends_a_pass(self):
        self.orders(wait=60)
        self.data |= {'limitSeconds': 1, 'endSeconds': 1}
        begin = time.monotonic()
        self.assertEqual(len(self.run_pass()), 1)
        self.assertLess(time.monotonic() - begin, 20)
        self.assertRegex(self.state['reason'], '^No end after 1 seconds')

    def test_a_process_that_ignores_the_end_is_killed(self):
        self.program('copy/sitepub', "#!/bin/sh\ntrap '' TERM\necho $$ > \"$(dirname \"$0\")/../process\"\nwhile :; do sleep 1; done\n")
        self.data['copy']['digest'] = job.digest(self.data['copy'])
        self.data |= {'limitSeconds': 1, 'endSeconds': 1}
        begin = time.monotonic()
        self.assertEqual(len(self.run_pass()), 1)
        self.assertLess(time.monotonic() - begin, 20)
        with self.assertRaises(ProcessLookupError):
            os.kill(int((self.dir / 'process').read_text()), 0)

    def test_the_publisher_gets_only_the_named_variables(self):
        self.program('copy/sitepub', '#!/bin/sh\nenv\n')
        self.data['copy']['digest'] = job.digest(self.data['copy'])
        self.data['environment'] = {'PATH': '/usr/bin:/bin', 'NAMED': 'yes'}
        os.environ['AA_FOREIGN'] = 'x'
        self.addCleanup(os.environ.pop, 'AA_FOREIGN')
        self.run_pass()
        self.assertIn('NAMED=yes', self.state['reason'])
        self.assertNotIn('AA_FOREIGN', self.state['reason'])

    def test_the_state_directory_is_private_with_any_umask(self):
        self.addCleanup(os.umask, os.umask(stat.S_IWGRP | stat.S_IWOTH))
        self.run_pass()
        self.assertEqual(stat.S_IMODE((self.dir / 'job').stat().st_mode), stat.S_IRWXU)

    def test_a_changed_copy_never_starts(self):
        def changed(name, change):
            with self.subTest(name=name):
                file = self.dir / 'copy' / name
                old = file.read_bytes() if file.exists() else None
                change(file)
                self.run_pass()
                self.assertEqual(self.state['kind'], 'broken')
                self.assertEqual(self.started(), [])
                file.unlink()
                if old is not None:
                    file.write_bytes(old)
                    file.chmod(stat.S_IRWXU)
        changed('sitepub', lambda f: f.write_text(PUBLISHER + '\n'))
        changed('configuration/publisher.json', lambda f: f.write_text('{"state": {"stop": "OTHER"}}'))
        changed('configuration/more.json', lambda f: f.write_text('{}'))
        changed('configuration/link.json', lambda f: f.symlink_to(self.dir / 'host.json'))
        changed('tools/settings.py', lambda f: f.unlink() or f.symlink_to(ROOT / 'tools/settings.py'))
        same = self.dir / 'same.json'  # a link is refused even if it leads to the same content
        same.write_bytes((self.dir / 'copy/configuration/publisher.json').read_bytes())
        changed('configuration/publisher.json', lambda f: f.unlink() or f.symlink_to(same))
        self.run_pass()
        self.assertEqual((self.state['kind'], len(self.started())), ('fine', 1))

    def test_a_name_belongs_to_the_digest(self):
        (self.dir / 'copy/configuration/publisher.json').rename(self.dir / 'copy/configuration/other.json')
        self.assertNotEqual(job.digest(self.data['copy']), self.data['copy']['digest'])

    def test_what_is_missing_is_told(self):
        for name in ('host.json', 'publisher', 'copy'):
            with self.subTest(name=name):
                (self.dir / name).rename(self.dir / 'away')
                self.run_pass()
                self.assertEqual((self.state['kind'], self.started()), ('broken', []))
                (self.dir / 'away').rename(self.dir / name)
        self.assertEqual(len(self.sent()), 1)

    def test_a_message_that_was_not_sent_comes_again_after_a_pause(self):
        (self.dir / 'mute').touch()
        self.stop.write_text('x')
        self.assertEqual(len(self.run_pass()), 1)
        self.assertEqual(self.state['told'], [])
        self.assertEqual(self.run_pass(9), [])
        (self.dir / 'mute').unlink()
        self.assertEqual(self.run_pass(), [self.text('stopped', 'x')])
        self.assertEqual(self.run_pass(20), [])

    def test_a_message_that_was_not_sent_is_owed_although_all_is_well_again(self):
        (self.dir / 'mute').touch()
        self.orders(3, 'ALARM: disk full')
        self.run_pass()
        self.orders()
        self.run_pass()
        self.assertEqual(self.show(1), 1)
        (self.dir / 'mute').unlink()
        self.assertEqual(self.run_pass(20), [self.text('stopped', 'ALARM: disk full')])
        self.assertEqual([self.run_pass(20), self.run_pass(20)], [[self.text('fine')], []])
        self.assertEqual(self.show(1), 0)

    def test_an_all_clear_that_was_not_sent_never_comes_during_the_next_trouble(self):
        self.orders(9, 'x')
        self.run_pass()
        self.orders()
        self.run_pass()
        (self.dir / 'mute').touch()
        self.assertEqual(self.run_pass(20), [self.text('fine')])
        (self.dir / 'mute').unlink()
        self.orders(1, 'y')
        self.assertEqual(self.run_pass(20), [])  # it fails again, and not yet long enough for a message
        self.stop.write_text('new')
        self.assertEqual([self.run_pass(20), self.run_pass(20)], [[self.text('stopped', 'new\nExit code 1. y')], []])

    def test_no_owed_message_is_lost_to_another_one(self):
        (self.dir / 'mute').touch()
        self.orders(3, 'ALARM: something was sent')
        self.run_pass()
        self.orders(1, 'Refused: x')
        self.run_pass(20)
        self.orders(9, 'y')
        self.run_pass()
        self.orders()
        (self.dir / 'mute').unlink()
        told = [self.run_pass(20) for _ in range(5)]
        self.assertEqual([len(sent) for sent in told], [1, 1, 1, 1, 0])
        self.assertEqual(sorted(sum(told[:3], [])), sorted([self.text('stopped', 'ALARM: something was sent'), self.text('refused', 'Refused: x'), self.text('broken', 'Exit code 9. y')]))
        self.assertEqual(told[3], [self.text('fine')])

    def test_a_text_that_is_never_accepted_holds_no_other_back(self):
        self.program('send', '#!/bin/sh\ncase "$2" in *bad*) exit 1;; esac\nprintf \'%s\\0\' "$2" >> "$(dirname "$0")/sent"\n')
        self.orders(9, 'bad')
        self.run_pass()
        self.orders()
        self.stop.write_text('good')
        self.assertEqual([self.run_pass(20), self.run_pass(20), self.run_pass(20)], [[], [self.text('stopped', 'good')], []])
        self.assertEqual(len(self.state['owed']), 1)
        self.assertEqual(self.show(1), 1)

    def test_an_end_without_a_text_beside_a_stop_file_is_visible(self):
        self.program('copy/sitepub', '#!/bin/sh\nkill -9 $$\n')
        self.data['copy']['digest'] = job.digest(self.data['copy'])
        self.stop.write_text('pause')
        self.assertEqual(self.run_pass(), [self.text('stopped', 'pause\nExit code -9.')])

    def test_a_long_text_does_not_cut_off_the_stop_file_or_the_exit_code(self):
        long = 'ü' * self.data['reasonLength']
        self.orders(3, long)
        self.stop.write_text('pause')
        self.assertEqual(self.run_pass(), [self.text('stopped', f'pause\nExit code 3. {long}')])

    def test_an_all_clear_without_an_answer_makes_no_later_trouble_silent(self):
        self.orders(1, 'x')
        self.assertEqual([len(self.run_pass()), len(self.run_pass(20))], [0, 1])
        self.orders()
        self.run_pass()
        (self.dir / 'mute').touch()  # it is sent, and the answer says no
        self.assertEqual(self.run_pass(20), [self.text('fine')])
        (self.dir / 'mute').unlink()
        self.assertEqual(self.show(1), 1)
        self.orders(1, 'x')
        self.assertEqual([self.run_pass(), self.run_pass(20)], [[], [self.text('refused', 'x')]])
        self.assertEqual(self.state['clear'], False)

    def test_a_short_trouble_does_not_cancel_the_all_clear(self):
        self.orders(9)
        self.run_pass()
        self.orders()
        self.run_pass()
        (self.dir / 'mute').touch()
        self.run_pass(20)
        (self.dir / 'mute').unlink()
        self.orders(1)
        self.assertEqual(self.run_pass(20), [])
        self.orders()
        self.assertEqual([self.run_pass(), self.run_pass(20), self.run_pass(20)], [[], [self.text('fine')], []])

    def test_an_owed_message_comes_before_the_all_clear(self):
        self.orders(9, 'x')
        self.run_pass()
        self.orders()
        (self.dir / 'mute').touch()
        self.stop.write_text('y')
        self.run_pass()
        self.stop.unlink()
        (self.dir / 'mute').unlink()
        self.run_pass()
        self.assertEqual([self.run_pass(20), self.run_pass(20), self.run_pass(20)], [[self.text('stopped', 'y')], [self.text('fine')], []])

    def test_a_sender_that_is_missing_or_hangs_does_not_end_the_pass(self):
        self.stop.write_text('x')
        self.data['alarm']['command'][0] = str(self.dir / 'nothing')
        self.run_pass()
        self.assertEqual((self.state['told'], self.state['tried']), ([], self.now))
        self.program('slow', '#!/bin/sh\nexec sleep 60\n')
        self.data['alarm'] |= {'command': [str(self.dir / 'slow'), '{text}'], 'limitSeconds': 1}
        begin = time.monotonic()
        self.run_pass(20)
        self.assertLess(time.monotonic() - begin, 20)
        self.assertEqual(self.state['told'], [])

    def damage(self, **changes):
        """A state that is whole for the program, with other values."""
        data = {k: v for k, v in self.state.items() if k != 'check'} | changes
        (self.dir / 'job/status.json').write_text(json.dumps(data | {'check': job.seal(data)}))

    def test_a_damaged_state_never_makes_it_silent(self):
        self.stop.write_text('x')
        self.run_pass()
        file = self.dir / 'job/status.json'
        good = json.loads(file.read_text())
        told = json.dumps(good)
        for damage in ('', '{', '[]', 'null', '[' * 10 ** 5, '\ud800', told.replace('"told"', '"tald"'), told.replace('"tried": 0', '"tried": 1'),
                       told.replace('"failing": 1', '"failing": 2'), json.dumps(good | {'more': 1}), json.dumps(good | {'told': None})):
            with self.subTest(damage=damage[:80]):
                file.write_text(damage, errors='surrogatepass')
                self.assertEqual(len(self.run_pass()), 1)

    def test_a_clock_that_was_wrong_does_not_make_it_silent(self):
        future = self.now + 10 ** 9
        self.stop.write_text('x')
        self.run_pass()
        self.damage(told=[], failing=future)
        self.assertEqual(len(self.run_pass()), 1)
        self.damage(told=[], tried=future)
        self.assertEqual([len(self.run_pass()), len(self.run_pass(10))], [0, 1])

    def ended(self, minutes):
        """A pass that ends directly after its message."""
        send, job.send = job.send, lambda c, text: send(c, text) and self.fail('ended here')
        try:
            with self.assertRaisesRegex(AssertionError, 'ended here'):
                self.run_pass(minutes)
        finally:
            job.send = send

    def test_an_end_after_the_all_clear_forgets_what_was_told(self):
        self.orders(9)
        self.run_pass()
        self.orders()
        self.run_pass()
        self.ended(20)
        self.assertEqual(self.sent()[-1], self.text('fine'))
        self.orders(9)
        self.assertEqual([len(self.run_pass()), len(self.run_pass(10))], [0, 1])

    def test_an_end_after_a_message_does_not_send_it_each_minute(self):
        self.stop.write_text('x')
        self.ended(1)
        self.assertEqual([len(self.run_pass()) for _ in range(9)], [0] * 9)
        self.assertEqual([len(self.run_pass()), len(self.run_pass(20))], [1, 0])

    def test_the_stop_file_is_a_name(self):
        for name in ('/tmp/STOP', '../STOP', 'a/STOP', '', '.', 'a' * 400, 'a\0b'):
            with self.subTest(name=name):
                (self.dir / 'copy/configuration/publisher.json').write_text(json.dumps({'state': {'stop': name}}))
                self.data['copy']['digest'] = job.digest(self.data['copy'])
                self.run_pass()
                self.assertEqual((self.state['kind'], self.started()), ('broken', []))

    def test_an_all_clear_that_was_not_sent_comes_again(self):
        self.stop.write_text('x')
        self.run_pass()
        self.stop.unlink()
        self.run_pass()
        (self.dir / 'mute').touch()
        self.run_pass(20)
        (self.dir / 'mute').unlink()
        self.assertEqual([self.run_pass(20), self.run_pass(20)], [[self.text('fine')], []])

    def test_a_reason_with_a_zero_byte_is_told(self):
        self.stop.write_bytes(b'a\0b\x1b[31m \xff')
        self.assertEqual(self.run_pass(), [self.text('stopped', 'a\ufffdb\ufffd[31m \ufffd')])

    def test_a_log_that_cannot_be_written_holds_no_message_back(self):
        (self.dir / 'job/passes.jsonl').mkdir(parents=True)
        self.stop.write_text('x')
        with self.assertRaisesRegex(settings.ConfigurationError, 'Not a plain file'):
            self.run_pass()
        self.assertEqual(len(self.sent()), 1)
        (self.dir / 'job/passes.jsonl').rmdir()
        os.mkfifo(self.dir / 'job/passes.jsonl')
        self.stop.unlink()
        with self.assertRaisesRegex(settings.ConfigurationError, 'Not a plain file'):
            self.run_pass()

    def test_alarms_without_a_stop_file_are_one_matter(self):
        told = []
        for i in range(5):
            self.orders(3, f'ALARM: {i}')
            told += self.run_pass()
        self.assertEqual(told, [self.text('stopped', 'ALARM: 0')])

    def test_a_new_stop_file_with_the_same_text_is_told(self):
        for _ in range(2):
            self.stop.write_text('work')
            self.assertEqual(self.run_pass(), [self.text('stopped', 'work')])
            self.stop.unlink()
            self.assertEqual(self.run_pass(), [])
            self.program('other', '')  # so that the next stop file does not get the same number by chance

    def test_a_pipe_does_not_block_the_pass(self):
        os.mkfifo(self.stop)
        self.assertEqual(len(self.run_pass()), 1)
        (self.dir / 'host.json').unlink()
        os.mkfifo(self.dir / 'host.json')
        self.run_pass()
        self.assertEqual(self.state['kind'], 'broken')

    def test_host_files_of_a_wrong_form_are_told(self):
        for text in ('', '{', '[]', 'null', '{"state": 1}', '{"state": "\\u0000"}', '[' * 10 ** 5):
            with self.subTest(text=text[:20]):
                (self.dir / 'host.json').write_text(text)
                self.run_pass()
                self.assertEqual((self.state['kind'], self.started()), ('broken', []))
        self.assertEqual(len(self.sent()), 1)

    def test_a_reason_is_text_and_has_an_end(self):
        self.orders(9, '{reason} {text} %s' + 'ü' * 3000)
        sent, = self.run_pass()
        self.assertEqual(sent, self.text('broken', 'Exit code 9. ' + 'ü' * self.data['reasonLength']))
        self.orders(75, 'x {text} {reason}')
        self.assertEqual(self.run_pass(30), [self.text('busy', 'x {text} {reason}')])

    def test_the_log_has_an_end(self):
        self.data['state']['logBytes'] = 200
        for i in range(12):
            self.orders(output=f'Live: {i}')
            self.run_pass()
        self.assertEqual(sorted(p.name for p in (self.dir / 'job').iterdir()), ['job.lock', 'passes.jsonl', 'passes.older.jsonl', 'status.json'])
        self.assertLess((self.dir / 'job/passes.jsonl').stat().st_size, 400)

    def test_two_passes_never_run_together(self):
        self.orders(wait=3)
        self.config()
        command = [sys.executable, '-I', str(self.dir / 'copy/tools/publisher_job.py'), 'pass', '--config', str(self.dir / 'job.json')]
        with subprocess.Popen(command) as first:
            while not self.started():
                time.sleep(.05)
            second = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual((second.returncode, second.stderr), (1, 'Another pass is running\n'))
            first.wait()
        self.assertEqual(len(self.started()), 1)
        self.assertFalse((self.dir / 'copy/tools/__pycache__').exists())

    def show(self, minutes):
        c = self.config()
        with open(os.devnull, 'w') as out:
            old, sys.stdout = sys.stdout, out
            try:
                return job.show(c, self.now + minutes * 60)
            finally:
                sys.stdout = old

    def test_the_daily_report_sees_trouble_and_silence(self):
        self.assertEqual(self.show(0), 1)  # it never ran
        self.run_pass()
        self.assertEqual([self.show(1), self.show(74), self.show(76), self.show(-76)], [0, 0, 1, 1])
        self.stop.write_text('x')
        self.run_pass()
        self.assertEqual(self.show(1), 1)
        self.stop.unlink()
        self.run_pass()
        self.assertEqual(self.show(1), 1)  # until the all-clear

    def test_the_agent_starts_this_configuration(self):
        file = self.dir / 'job.json'
        made = plistlib.loads(job.agent(self.config(), file))
        a = self.data['agent']
        self.assertEqual(made, {'Label': a['label'], 'StartInterval': a['intervalSeconds'], 'RunAtLoad': True, 'ProcessType': a['processType'],
                                'ProgramArguments': [*a['interpreter'], f'{self.dir}/copy/tools/publisher_job.py', 'pass', '--config', str(file)],
                                'StandardOutPath': a['output'], 'StandardErrorPath': a['output']})
        done = subprocess.run([*made['ProgramArguments']], capture_output=True, text=True, cwd='/', env={})
        self.assertEqual((done.returncode, done.stdout, done.stderr, len(self.started())), (0, '', '', 1))

    def test_a_configuration_that_contradicts_itself_is_refused(self):
        def wrong(reason, change):
            data = copy.deepcopy(self.data)
            change(data)
            with self.subTest(reason=reason), self.assertRaisesRegex(settings.ConfigurationError, reason):
                self.config(data)
        self.config()
        wrong('needs {text}', lambda d: d['alarm'].update(command=['send']))
        wrong('needs {text}', lambda d: d['alarm'].update(command=['send', '{text}', '{text}']))
        longest = self.data['limitSeconds'] + self.data['alarm']['limitSeconds'] + 2 * self.data['endSeconds'] + self.data['agent']['intervalSeconds']
        wrong('lateSeconds', lambda d: d.update(lateSeconds=longest))
        self.config(self.data | {'lateSeconds': longest + 1})
        wrong('twice', lambda d: d['codes'].update(refused=[1, 3]))
        wrong('does not cover sitepub', lambda d: d['copy'].update(parts=['configuration', 'tools']))
        wrong('does not cover configuration', lambda d: d['copy'].update(parts=['sitepub', 'tools']))
        wrong('does not cover configuration', lambda d: d['copy'].update(parts=['sitepub', 'configuration/publisher.json', 'tools']))
        wrong('does not cover tools/publisher_job', lambda d: d['copy'].update(parts=['sitepub', 'configuration']))
        wrong('does not cover tools/settings', lambda d: d['copy'].update(parts=['sitepub', 'configuration', 'tools/publisher_job.py']))
        wrong('one name to two files', lambda d: d['state'].update(log='status.json'))
        wrong('one name to two files', lambda d: d['state'].update(log='STATUS.json'))
        wrong('Unexpected value: configuration.state.log', lambda d: d['state'].update(log='pässe.jsonl'))
        wrong('Unexpected value: configuration.agent.processType', lambda d: d['agent'].update(processType='Background'))
        wrong('Unexpected value: configuration.texts.stopped', lambda d: d['texts'].update(stopped='x'))

    def test_the_exit_codes_are_those_of_the_publisher(self):
        source = (ROOT / 'cmd/sitepub/main.go').read_text()
        codes = settings.read(EXAMPLE)['codes']
        for name, kind in (('exitRefused', 'refused'), ('exitAlarm', 'stopped'), ('exitBusy', 'busy')):
            self.assertRegex(source, rf'\b{name} += {codes[kind][0]}\b')

    def test_no_settings_in_the_code(self):
        # These are also names of keys, or words of a command line: the example contains them by chance.
        known = set(literals.values(settings.read(EXAMPLE))) - {'{text}', 'message', 'configuration'}
        code = (ROOT / 'tools/publisher_job.py').read_text()
        self.assertEqual(literals.findings('publisher_job.py', code, known), [])
        self.assertTrue(literals.findings('publisher_job.py', code + "\nx = 'status.json'", known))


if __name__ == '__main__':
    unittest.main()
