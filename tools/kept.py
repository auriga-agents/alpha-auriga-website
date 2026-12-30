"""The last good states on this computer, the packages, and the rules for the functions, for tools/deploy.py.

cmd/sitepub does the same in kept.go, rules.go and functions.go; the numbers of the rules are those of the design. Both
programs read what the other one has written. So a state and every digest have one form, the JSON of Go (encoded), and a
state in any other form is refused.
"""

import datetime
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
import zipfile

from tools import pack_functions, settings

FORMAT = 1  # changes when an older program could misread a state
FIELDS = ('format', 'deploy', 'previous', 'time', 'tool', 'commit', 'files', 'functions')
DEPLOY, FINGERPRINT, FILE = re.compile('[0-9a-f]{24}'), re.compile('[0-9a-f]{64}'), re.compile('[0-9a-f]{40}')
IN_DOUBT = {'started', 'created', 'unclear'}  # an entry of the journal without a good result


class Refusal(Exception):
    pass


class OtherFunction(Refusal):
    """A function of a deploy is not an approved one, or not with these settings."""

    def __init__(self, name, reason):
        super().__init__(reason)
        self.name = name


class TooOld(Refusal):
    """The deploy is from before site.oldestDeploy."""


def require(condition, reason):
    if not condition:
        raise Refusal(reason)


def step(_name):
    """Called before every change on the disk. Only the tests replace it, to end the program there."""


# The common form

def go_json(value):
    """The bytes that Go writes for this value: no spaces, letters as they are, and escapes for what HTML or JavaScript could misread."""
    text = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    for sign in '<>&\u2028\u2029':
        text = text.replace(sign, f'\\u{ord(sign):04x}')
    return text.encode()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    return sha256(go_json(ordered(value, None)))


def ordered(value, schema):
    """The same value with the keys of each object in the order of the schema, or sorted where the schema names none."""
    if isinstance(value, dict):
        known = schema and schema['properties']
        return {key: ordered(value[key], known[key] if known else schema and schema['additionalProperties']) for key in known or sorted(value)}
    if isinstance(value, list):
        return [ordered(item, schema and schema['items']) for item in value]
    return value


def manifest(state):
    """The digest of all files and packages, as every line of the journal has it."""
    return digest([state['files'], {name: f['package'] for name, f in state['functions'].items()}])


def settings_digest(functions):
    return digest({name: shown(f) for name, f in functions.items()})


# The functions

def build_data(f):
    return {'bootstrapVersion': f['bootstrapVersion'], 'runtimeAPIVersion': f['apiVersion']} if f['bootstrapVersion'] else None


def traffic_rules(f):
    for limit in f['limit']:
        return {'action': {'type': 'rate_limit', 'config': {
            'rate_limit_config': {'algorithm': 'sliding_window', 'window_size': limit['windowSize'], 'window_limit': limit['windowLimit']},
            'aggregate': {'keys': [{'type': kind} for kind in limit['aggregateBy']]}}}}
    return None


def sent(f):
    """The settings of a function for functions_config of a new deploy. An empty value is not sent."""
    routes = [{'pattern': route, 'literal': route, 'prefer_static': False} for route in f['routes']]
    everything = {'build_data': build_data(f), 'traffic_rules': traffic_rules(f), 'routes': routes, 'priority': f['priority']}
    return {key: value for key, value in everything.items() if value}


def shown(f):
    """What a finished deploy lists for this function, by the names of Netlify, and its schedule. None: missing or null there."""
    routes = [{'p': route, 'l': route, 'ps': False, 'e': None, 'm': None} for route in f['routes']]
    return {'d': f['package'], 'r': f['runtime'], 'im': f['invocationMode'] or None, 'p': f['priority'] or None, 'bd': build_data(f), 'ro': routes or None,
            'tr': traffic_rules(f), 'dn': None, 'g': None, 'schedule': f['schedule'] or None}


def same(one, other):
    """The same package with the same settings. keepUntil and probe are none: Netlify does not get them."""
    return shown(one) == shown(other)


def matching(name, entries, listed):
    """The entry that a listed function has, with the package and every setting."""
    reason = 'its package is not approved'
    for f in entries:
        differ = sorted(key for key, want in shown(f).items() if digest(listed.get(key)) != digest(want))
        if not differ:
            return f
        if 'd' not in differ:
            reason = 'its settings are not the approved ones: ' + ', '.join(differ)
    raise OtherFunction(name, f'function {name}: {reason}; review required')


def moment(text):
    """A time of the journal or of the configuration, or None."""
    return datetime.datetime.fromisoformat(text) if text else None


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def check_age(site, info):
    """A deploy from before site.oldestDeploy can have the answers of single people. No option lifts this."""
    created = info.get('created_at')
    if not created or moment(created) < moment(site['oldestDeploy']):
        raise TooOld(f'deploy {info["id"]} is from before {site["oldestDeploy"]} and can have the answers of single people; put another deploy live')


def coming(f):
    """Whether keepUntil of a function is still to come."""
    return bool(f and f['keepUntil'] and moment(f['keepUntil']) > now())


# Files of the program

def sync(handle):
    fcntl.fcntl(handle, fcntl.F_FULLFSYNC) if hasattr(fcntl, 'F_FULLFSYNC') else os.fsync(handle)


def owned(mode):
    return lambda info: stat.S_IMODE(info.st_mode) == mode and info.st_uid == os.geteuid()


def state_directory(path):
    """The state directory, open: no link, and only its owner can use it."""
    reason = 'the state directory must be a directory that only its owner can use'
    try:
        handle = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise
    except OSError:
        raise Refusal(reason) from None
    look(handle, stat.S_ISDIR, owned(stat.S_IRWXU), reason)
    return handle


def open_own(place, name, flags):
    """Open a file of the program: no link, only of the owner, and readable for nobody else. A pipe must not block."""
    reason = f'{name} must be a regular file that only its owner can use'
    try:
        handle = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, stat.S_IRUSR | stat.S_IWUSR, dir_fd=place)
    except FileNotFoundError:
        raise
    except OSError:
        raise Refusal(reason) from None
    look(handle, stat.S_ISREG, owned(stat.S_IRUSR | stat.S_IWUSR), reason)
    look(handle, stat.S_ISREG, lambda info: info.st_nlink <= 1,  # a change would also be one under the other name
         f'{name} has more than one name; make a copy under a temporary name and rename it')
    return handle


def limited(file, name, limit):
    """The whole file, but not more than the limit for one file."""
    data = file.read(limit + 1)
    require(len(data) <= limit, f'{name} is too large')
    return data


def fill(handle, data):
    """Write everything: the system may take less at once than it gets."""
    rest = memoryview(data)
    while rest:
        rest = rest[os.write(handle, rest):]
    sync(handle)


def put(place, name, unfinished, data):
    """Put a file into its place as a whole: a temporary name, the disk, the right name, and the disk again."""
    step('write ' + unfinished)
    try:
        os.unlink(unfinished, dir_fd=place)
    except FileNotFoundError:
        pass
    handle = os.open(unfinished, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, stat.S_IRUSR | stat.S_IWUSR, dir_fd=place)
    try:
        step('fill ' + unfinished)
        fill(handle, data)
    except OSError:
        os.unlink(unfinished, dir_fd=place)
        raise
    finally:
        os.close(handle)
    step('rename ' + unfinished)
    os.rename(unfinished, name, src_dir_fd=place, dst_dir_fd=place)
    step('sync ' + name)
    sync(place)


def look(handle, kind, allowed, reason):
    """Looks at what is open and not at a name, so nobody can exchange the file between the look and the reading."""
    info = os.fstat(handle)
    if not kind(info.st_mode) or not allowed(info):
        os.close(handle)
        raise Refusal(reason)


PERCENT = 100
# It stands for a name that has not the form of one: the text of an old state could make two lines out of a warning. The same text as in cmd/sitepub.
UNFIT_NAME = 'a function whose name is not shown, because it has not the form of one,'


def check_configuration(config):
    """The rules for the approved and removed functions that need only the configuration, as checkFunctions in cmd/sitepub."""
    sizes = config['limits']
    require(sizes['journal'] > sizes['file'] and sizes['journalShare'] < PERCENT,
            f'limits.journal must be larger than limits.file, and limits.journalShare less than {PERCENT}')
    functions, limits = config['functions'], Known(config, None, None, [], [], None, ())
    closed = functions['closed']
    for name, entries in functions['approved'].items():
        for i, f in enumerate(entries):
            require(f['runtime'] in functions['kinds'], f'function {name} has an unknown runtime')
            require(not any(same(f, other) for other in entries[:i]), f'function {name} has the same entry twice')
            try:
                moment(f['keepUntil'])
            except ValueError as error:
                raise Refusal(f'keepUntil of function {name}: {f["keepUntil"]}: {error}') from None
            if f['schedule']:  # rule 6
                require(not f['routes'] and not f['limit'], f'function {name} has a schedule together with a route or a limit')
                address = closed['address'].replace('{name}', name)
                require([(probe['address'], probe['status']) for probe in f['probe']] == [(address, closed['status'])],
                        f'function {name} has a schedule and needs exactly one probe: {closed["status"]} at {address}')
            else:
                require(not f['limit'] or f['routes'], f'function {name} has a limit without a route')
            limits.check_limit(name, f)
    known, packages = {}, {}
    for name in sorted({*functions['approved'], *functions['removed']}):  # rule 9
        require(re.fullmatch(functions['names'], name), f'unexpected name of a function: {name}')
        plain = name.replace('_', '')
        require(plain not in known, f'functions {known.get(plain)} and {name} have almost the same name')
        known[plain] = name
        for f in functions['approved'].get(name) or ():
            owner = packages.get(f['package'])
            require(owner in (None, name), f'functions {owner} and {name} have the same package')
            packages[f['package']] = name
            require(not limits.is_removed(name, f), f'a package of function {name} is approved and removed')


def difference_of(planned, served):
    """What a served deploy has other than planned, in words. Without a plan nobody knows it any more."""
    if not planned:
        return 'other files or functions than the journal says'
    parts = []
    for kind, equal in (('files', str.__eq__), ('functions', same)):
        old, new = planned[kind], served[kind]
        for what, names in (('other', [name for name in new if name in old and not equal(old[name], new[name])]),
                            ('missing', old.keys() - new.keys()), ('additional', new.keys() - old.keys())):
            if names:
                parts.append(f'{len(names)} {what} {kind}, for example {min(names)}')
    return '; '.join(parts)


def say(times, unread):
    """The words of look_at. They come before the change."""
    for words in times:
        print(f'In it, {words}', file=sys.stderr)
    if unread:
        print('It cannot be read, so nobody knows its times', file=sys.stderr)
    sys.stderr.flush()


class Known:
    """What this computer knows about the site: the kept states, the packages, and the journal that names them.

    entries are the lines of the journal, changes the releases and rollbacks in the state that counts now,
    baseline the deploy that was live at the last decision.
    """

    def __init__(self, config, schema, host, entries, changes, baseline, despite):
        self.config, self.names, self.functions, self.host = config, config['state'], config['functions'], host
        self.entry = schema and schema['properties']['functions']['properties']['approved']['additionalProperties']['items']
        self.entries, self.changes, self.despite = entries, changes, tuple(despite)  # the functions of --back-despite
        self.baseline = baseline
        self.unplanned = None  # a deploy that a person takes as it is served
        self.clock_is_right = False  # a person has said so, and Netlify too
        self.written = None  # when the journal was written last, if a line of it cannot be read any more
        self.lines, self.kept, self.pending, self.wrong = {}, {}, {}, []
        self.earlier, self.guards = {}, []  # other states of a deploy than its last one, and those with a time to come
        for entry in entries:
            if entry.get('good') and (entry['action'] == 'publish' and entry['state'] == 'live' or entry['state'] == 'accepted'):
                self.lines.pop(entry['deploy'], None)
                self.lines[entry['deploy']] = entry
                self.earlier[entry['deploy'], entry['good']] = entry
        for deploy, entry in self.lines.items():
            del self.earlier[deploy, entry['good']]
            try:
                self.kept[deploy] = self.state(entry)
            except FileNotFoundError:
                pass  # an old one. The live deploy and a way back need theirs, and they say so
            except Refusal as error:
                self.wrong.append(('', self.good_file(entry), error))
        for entry in self.earlier.values():
            try:
                state = self.state(entry)
                if any(map(coming, state['functions'].values())):
                    self.guards.append((entry, state))
            except FileNotFoundError:
                pass
            except Refusal as error:
                self.wrong.append(('', self.good_file(entry), error))
        for entry in self.unfinished():
            try:
                self.pending[entry.get('fingerprint')] = self.state(entry)
            except (FileNotFoundError, Refusal) as error:
                self.wrong.append((entry['tool'], self.pending_file(entry.get('fingerprint') or ''), error))

    def unfinished(self):
        return [entry for entry in self.changes if entry['action'] == 'publish' and entry['state'] in IN_DOUBT and entry.get('good')]

    def good_states(self):
        """The last state of each deploy, and the earlier ones that have a time to come."""
        return [*self.kept.values(), *(state for _entry, state in self.guards)]

    def states(self):
        return [*self.good_states(), *self.pending.values()]

    # Reading and writing

    def directory(self, name):
        """Open a directory of the program in the state directory. No link is followed."""
        top = state_directory(self.host['state'])
        try:
            handle = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=top)
        except FileNotFoundError:
            raise
        except OSError:
            raise Refusal(f'{name} in the state directory cannot be opened as a directory') from None
        finally:
            os.close(top)
        look(handle, stat.S_ISDIR, owned(stat.S_IRWXU), f'{name} in the state directory must be a directory that only its owner can use')
        return handle

    def read(self, directory, name, *limits):
        """The bytes of a file that a program has written: no link, only of the owner, and readable for nobody else.

        limits: another limit than the one for a file.
        """
        place = self.directory(directory)
        try:
            handle = open_own(place, name, os.O_RDONLY)
        finally:
            os.close(place)
        with os.fdopen(handle, 'rb') as file:
            return limited(file, name, *limits or (self.config['limits']['file'],))

    def write(self, directory, name, data):
        """Put a file into its place in a directory of the program."""
        (Path(self.host['state']) / directory).mkdir(mode=stat.S_IRWXU, exist_ok=True)
        place = self.directory(directory)
        try:
            put(place, name, self.names['temporary'].replace('{name}', name), data)
        finally:
            os.close(place)

    def set_aside(self, name):
        """Move a file that cannot be trusted out of the way, so that a person can still look at it. Returns its new place."""
        good, aside = self.names['good'], self.names['wrongStates']
        place = self.free_name(name)
        (Path(self.host['state']) / aside).mkdir(mode=stat.S_IRWXU, exist_ok=True)
        try:
            source = self.directory(good)
        except FileNotFoundError:
            return None
        try:
            target = self.directory(aside)
            try:
                if name not in os.listdir(source):
                    return None
                step('move ' + name)
                os.rename(name, place, src_dir_fd=source, dst_dir_fd=target)
                step('moved ' + name)
                sync(target)
                sync(source)
            finally:
                os.close(target)
        finally:
            os.close(source)
        return f'{aside}/{place}'

    def free_name(self, name):
        """The first name in the directory for wrong states that no file has: an older file stays."""
        there, number = self.listed_files(self.names['wrongStates']), 1
        while (place := self.aside_name(name, number)) in there:
            number += 1
        return place

    def aside_name(self, name, number):
        return self.names['wrongStateFile'].replace('{name}', name).replace('{number}', str(number))

    def earlier_copy(self, old):
        """The number of the copy of this same journal that an earlier run has put aside before it ended, or 0."""
        number, names = 1, self.listed_files(self.names['wrongStates'])
        while (name := self.aside_name(self.names['journal'], number)) in names:
            try:
                if self.read(self.names['wrongStates'], name, len(old)) == old:
                    return number
            except Refusal:
                pass
            number += 1
        return 0

    def plan_aside(self, old, damaged):
        """What goes to the directory for what cannot be trusted before a new journal takes its place. Nothing is changed here.

        Returns the name for a copy of the old journal, or None if an earlier run has made it; its place; the states that no
        line names any more after a damage; and those that were moved earlier, by whomever, with times still to come: until
        these are over, each damage of the journal says them again. One that is back in its place protects its times itself.
        """
        aside, good, number = self.names['wrongStates'], self.names['good'], self.earlier_copy(old)
        name = self.aside_name(self.names['journal'], number) if number else self.free_name(self.names['journal'])
        leaving, there = self.unnamed() if damaged else [], self.listed_files(good)
        states = [(state, *self.look_at(good, state)) for state in leaving]
        moved = [(f'{aside}/{file}', *self.look_at(aside, file)) for file in (self.listed_files(aside) if damaged else [])
                 if self.former_name(file) and (self.former_name(file) not in there or self.former_name(file) in leaving)]
        return None if number else name, f'{aside}/{name}', states, [one for one in moved if one[1] or one[2]]

    def former_name(self, name):
        """The name that a file in the directory for wrong states had, if it was one of a state."""
        parts = name.split('.')
        for i, part in enumerate(parts):
            former = '.'.join(parts[:i])
            if part.isdecimal() and self.has_form(former) and name == self.aside_name(former, int(part)):
                return former
        return None

    def look_at(self, directory, name):
        """What a person has to know about a state before it is moved: its times that are still to come, and whether it cannot be read."""
        try:
            functions = self.decoded(self.read(directory, name))['functions']
        except FileNotFoundError:
            return [], False
        except Refusal:
            return [], True
        return [f'{self.shown(function)} had to stay until {f["keepUntil"]}' for function, f in sorted(functions.items()) if coming(f)], False

    def shown(self, name):
        """A function of an old state in a warning. A name that has not the form of one could make two lines out of it."""
        return f'function {name}' if re.fullmatch(self.functions['names'], name) else UNFIT_NAME

    def move_former(self, name, times, unread):
        """Move a state that no line names any more, after its words: after the change, the times in it protect nothing."""
        print(f'No line of the journal names {name} any more; it goes to {self.names["wrongStates"]}', file=sys.stderr)
        say(times, unread)
        print(f'{name} is now {self.set_aside(name)}', file=sys.stderr)

    def listed_files(self, directory):
        try:
            place = self.directory(directory)
        except FileNotFoundError:
            return []
        try:
            return sorted(os.listdir(place))
        finally:
            os.close(place)

    def unnamed(self):
        """The states that no line of the journal names. One that is not finished is none.

        The same fingerprint alone names no pending state: a draft has it, too, and an earlier attempt of the same release had a
        state of its own. So the line of a release that is settled counts only for the state with its digest.
        """
        named = {*map(self.good_file, (*self.lines.values(), *self.earlier.values())), *(self.pending_file(entry.get('fingerprint') or '') for entry in self.unfinished())}
        settled = {(self.pending_file(entry.get('fingerprint') or ''), entry['good']) for entry in self.entries
                   if entry['action'] == 'publish' and entry['state'] in IN_DOUBT and entry.get('good')}
        return [name for name in self.listed_files(self.names['good'])
                if name not in named and self.has_form(name) and not name.endswith(self.names['temporary'].replace('{name}', '')) and not self.has_digest(name, settled)]

    def has_digest(self, name, settled):
        """Whether a file is one of these pending states: names with their digests."""
        try:
            return (name, sha256(self.read(self.names['good'], name))) in settled
        except (FileNotFoundError, Refusal):
            return False

    def good_file(self, entry):
        """The name of a state. It has the digest of the content, so no state ever takes the place of another one."""
        return self.names['goodFile'].replace('{deploy}', entry['deploy']).replace('{digest}', entry['good'])

    def pending_file(self, fingerprint):
        return self.names['pendingFile'].replace('{fingerprint}', fingerprint)

    def package_file(self, package):
        return self.functions['package'].replace('{package}', package)

    def has_form(self, name):
        """Whether a program gives such a name to a file, also to one that is not finished."""
        name = name.removesuffix(self.names['temporary'].replace('{name}', ''))
        parts = name.split('.')
        return any(DEPLOY.fullmatch(part) and name in [self.good_file({'deploy': part, 'good': digest}) for digest in parts[i:] if FINGERPRINT.fullmatch(digest)] or
                   FINGERPRINT.fullmatch(part) and name in (self.pending_file(part), self.package_file(part)) for i, part in enumerate(parts))

    def encoded(self, state):
        functions = {name: ordered(state['functions'][name], self.entry) for name in sorted(state['functions'])}
        return go_json({**{field: state[field] for field in FIELDS}, 'files': ordered(state['files'], None), 'functions': functions})

    def decoded(self, data):
        """A state from its bytes. Both programs know every field of it: one more, one less or another form is refused."""
        try:
            state = json.loads(data, object_pairs_hook=settings.unique)
            require(isinstance(state, dict) and tuple(state) == FIELDS and type(state['format']) is int and state['format'] == FORMAT, 'unknown form of a state')
            require(all(isinstance(state[field], str) for field in ('deploy', 'previous', 'time', 'tool', 'commit')), 'unexpected value')
            require(isinstance(state['files'], dict) and all(isinstance(value, str) and FILE.fullmatch(value) for value in state['files'].values()), 'unexpected file')
            require(isinstance(state['functions'], dict), 'unexpected functions')
            for name, f in state['functions'].items():
                settings.check(f, self.entry, name)
                moment(f['keepUntil'])
            moment(state['time'])
            require(self.encoded(state) == data, 'another form')
        except ValueError as error:  # also of settings and of a time
            raise Refusal(f'unreadable: {error}') from None
        return state

    def state(self, entry):
        """The state that a line of the journal names: the pending one as long as there is no result.

        It must have the digest of this line, and its content must be what the line says. FileNotFoundError: it is not there.
        """
        doubt = entry['state'] in IN_DOUBT
        what = f'the pending state of the release {entry.get("deploy") or "without an ID"}' if doubt else f'the kept state of deploy {entry["deploy"]}'
        if not entry.get('good'):
            raise FileNotFoundError(what)
        file = self.pending_file(entry.get('fingerprint') or '') if doubt else self.good_file(entry)
        require(self.has_form(file), f'{what} has an unexpected name')
        try:
            data = self.read(self.names['good'], file)
        except FileNotFoundError:
            raise FileNotFoundError(f'{what} is missing') from None
        except Refusal as error:
            raise Refusal(f'{what}: {error}') from None
        require(sha256(data) == entry['good'], f'{what} is damaged')
        try:
            state = self.decoded(data)
        except Refusal:
            raise Refusal(f'{what} is damaged') from None
        require(state['deploy'] == ('' if doubt else entry['deploy']) and manifest(state) == entry.get('manifest') and
                settings_digest(state['functions']) == entry.get('settings'), f'{what} is not the one that the journal describes')
        return state

    def good_digest(self, state):
        """The digest of the state that save_good would write."""
        return sha256(self.encoded(state))

    def save_good(self, state):
        """Write the state of a good release and return its digest for the journal."""
        data = self.encoded(state)
        entry = {'deploy': state['deploy'], 'good': sha256(data)}
        try:
            if self.read(self.names['good'], self.good_file(entry)) == data:
                return entry['good']
        except (FileNotFoundError, Refusal):
            pass
        self.write(self.names['good'], self.good_file(entry), data)
        return entry['good']

    def save(self, file, state):
        """Write a state and return its digest for the journal."""
        data = self.encoded(state)
        self.write(self.names['good'], file, data)
        return sha256(data)

    # Packages

    def approved_package(self, package):
        """A package from the directory of a person. Nobody else can change this directory, and no link counts."""
        file, reason = self.package_file(package), 'its directory must be one that only its owner can change'
        try:
            place = os.open(self.host['packages'], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except FileNotFoundError:
            raise
        except OSError:
            raise Refusal(reason) from None
        look(place, stat.S_ISDIR, lambda info: not info.st_mode & (stat.S_IWGRP | stat.S_IWOTH), reason)
        try:
            handle = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=place)
        except FileNotFoundError:
            raise
        except OSError:
            raise Refusal('it is no regular file') from None
        finally:
            os.close(place)
        look(handle, stat.S_ISREG, lambda _info: True, 'it is no regular file')
        with os.fdopen(handle, 'rb') as opened:
            data = limited(opened, file, self.config['limits']['file'])
        require(sha256(data) == package, 'it is not the published one')
        return data

    def package(self, name, f):
        """The bytes of a package: from the approved directory, and what is not there any more or broken from the one of the program."""
        try:
            data = self.approved_package(f['package'])
        except (FileNotFoundError, Refusal) as error:
            broken = '' if isinstance(error, FileNotFoundError) else f': {error}'
            try:
                data = self.read(self.names['packages'], self.package_file(f['package']))
                require(sha256(data) == f['package'], 'damaged')
            except (FileNotFoundError, Refusal):
                raise Refusal(f'no approved package for function {name}{broken}') from None
            if broken:
                print(f'The approved package of function {name} cannot be used{broken}. The copy of this program counts', file=sys.stderr)
        kind = self.functions['kinds'].get(f['runtime'])
        require(kind, f'function {name} has an unknown runtime')
        try:
            if kind['form'] == 'packed':
                pack_functions.strict(data, [file.replace('{name}', name) for file in kind['files']])
            else:
                check_binary(data, *kind['files'], self.config['limits']['file'])
        except (pack_functions.Refusal, Refusal) as error:
            raise Refusal(f'the package of function {name}: {error}') from None
        return data

    def packages(self, functions):
        return {name: self.package(name, functions[name]) for name in sorted(functions)}

    def save_packages(self, packages):
        """Keep each package once."""
        for name in sorted(packages):
            file = self.package_file(sha256(packages[name]))
            try:
                if self.read(self.names['packages'], file) == packages[name]:
                    continue
            except (FileNotFoundError, Refusal):
                pass
            self.write(self.names['packages'], file, packages[name])

    # The rules

    def is_removed(self, name, f):
        return f['package'] in (self.functions['removed'].get(name) or ())

    def guarded(self, name):
        """Whether keepUntil of a function is still to come in any kept state."""
        return any(coming(state['functions'].get(name)) for state in self.states())

    def allows(self, name, f):
        """Rules 1 and 2: approved with its settings, or in `removed` with its time over."""
        return any(same(f, approved) for approved in self.functions['approved'].get(name) or ()) or self.is_removed(name, f) and not self.guarded(name)

    def unguarded(self, states, functions):
        """Each function for which rule 4 does not hold, with the reason."""
        for state in states:
            for name in sorted(state['functions']):
                old, f = state['functions'][name], functions.get(name)
                if not coming(old):
                    continue
                if not f:
                    yield name, f'function {name} may not disappear before {old["keepUntil"]}'
                elif f['schedule'] != old['schedule']:
                    yield name, f'the schedule of function {name} may not change before {old["keepUntil"]}'
                elif not f['keepUntil'] or moment(f['keepUntil']) < moment(old['keepUntil']):
                    yield name, f'keepUntil of function {name} may not end before {old["keepUntil"]}'

    def check_guarded(self, states, functions):
        """Rule 4: until keepUntil of any of these states, the function stays, with its schedule and at least this time."""
        for _name, reason in self.unguarded(states, functions):
            raise Refusal(reason)

    def latest(self):
        """The time that the clock may not be before, in whole seconds: the two programs write their times differently.

        If a person has confirmed the clock, only that line and those after it count.
        """
        times = [self.written] if self.written else []
        for entry in reversed(self.entries):
            if entry.get('time'):
                times.append(moment(entry['time']))
            if entry.get('clockIsRight'):
                break
        return (max(times) if times else now()).replace(microsecond=0)

    def check_clock(self):
        """With a clock that went back, a time that is over would be still to come, or the reverse.

        And nobody would know whether a request can still have an effect.
        """
        last = self.latest()
        require(self.clock_is_right or now() >= last, f'the clock is before the last line of the journal, {last.astimezone(datetime.timezone.utc):%Y-%m-%dT%H:%M:%SZ}; '
                'correct the clock. If it is right now, look at the site, then use resolve --live DEPLOY --clock-is-right')

    def check_limits(self, functions):
        """Rule 7. Netlify drops a limit beyond these values without an error."""
        possible = self.functions['limits']['rules']
        for name in sorted(functions):
            self.check_limit(name, functions[name])
        routes = sum(len(f['routes']) for f in functions.values() if f['limit'])
        require(routes <= possible, f'{routes} routes have a limit, and {possible} are possible')

    def check_limit(self, name, f):
        possible = self.functions['limits']
        require(len(f['limit']) <= 1, f'function {name} has more than one limit')
        for limit in f['limit']:
            keys = set(limit['aggregateBy'])
            require(1 <= limit['windowSize'] <= possible['window'] and limit['windowLimit'] >= 1 and keys and len(keys) == len(limit['aggregateBy']) and
                    keys <= set(possible['aggregateBy']), f'function {name} has a limit that would be dropped')

    def check_routes(self, files, functions):
        """Rule 5: a route belongs to one function and hides no file. Netlify does not care about capitals there."""
        lower, owners, hiding = {file.lower(): file for file in files}, {}, self.functions['hiding']
        for name in sorted(functions):
            for route in functions[name]['routes']:
                require(route not in owners, f'functions {owners.get(route)} and {name} have the same route {route}')
                owners[route] = name
                for address in (route, route.removesuffix(hiding['directory'])):
                    for ending in hiding['endings']:
                        file = lower.get(address + ending)
                        require(not file, f'the route {route} of function {name} hides the file {file}')

    def check_functions(self, functions, running):
        """Rules 1, 2, 4 and 7 for functions that are sent again or come back. Returns whether --back-despite was needed.

        running has the functions that are live before a way back; it is None for a release.
        """
        self.check_limits(functions)
        self.check_guarded(self.states(), functions)
        needed = False
        for name in sorted(functions):
            removed = self.is_removed(name, functions[name])
            if not self.allows(name, functions[name]) or removed and running is not None and name not in running:
                require(name in self.despite, f'function {name} stands in removed and does not run now; --back-despite {name} brings it back' if removed else
                        f'function {name} is not approved any more')
                needed = True
        return needed

    def breaks(self, functions):
        """The functions of a live deploy that a person has to excuse: not approved any more, or not as a kept state wants them until a time."""
        early = {name for name, _reason in self.unguarded(self.good_states(), functions)}
        return [name for name in self.despite if name in early or name in functions and not self.allows(name, functions[name])]

    def changes_back(self, live, back):
        """In words: what the site gets when a kept deploy takes the place of the live one. None: nobody knows what is live."""
        if live is None:
            return [f'Nobody knows what the live deploy has. Afterwards these functions run: {", ".join(sorted(back["functions"]))}']
        old, new = live['files'], back['files']
        lines = [f'This rollback changes: {sum(old[file] != new[file] for file in old.keys() & new.keys())} other files, '
                 f'{len(new.keys() - old.keys())} come back, {len(old.keys() - new.keys())} go']
        old, new = live['functions'], back['functions']
        for name in sorted(old.keys() | new.keys()):
            if name not in new:
                lines.append(f'Function {name} goes')
                continue
            f, before = new[name], old.get(name)
            if before and same(before, f):
                continue
            what = 'comes back with package ' + f['package'] if not before else 'gets other settings' if before['package'] == f['package'] else 'gets package ' + f['package']
            at = next((i for i, approved in enumerate(self.functions['approved'].get(name) or ()) if same(f, approved)), None)
            if at is None:
                what += ', which stands in removed' if self.is_removed(name, f) else ', which is not approved any more'
            lines.append(f'Function {name} {what}' + (', an older entry' if at else ''))
        return lines if len(lines) > 1 else [*lines, 'No function changes']

    def listed(self, info, deploy):
        """The functions of a finished deploy, as approved entries. Rule 8: the live ones are exactly what was sent last."""
        site, last, found = self.config['site'], None if deploy == self.unplanned else self.kept.get(deploy), {}
        require(info['id'] == deploy and info['site_id'] == site['id'], f'The answer to deploy {deploy} shows another one')
        require(info['state'] == 'ready', f'Deploy {deploy} is not ready: state {info["state"]}')
        check_age(site, info)
        require(info['functions_region'] == site['deployRegion'] and not info['functions_region_overrides'] and not info.get('edge_functions_present') and
                not info.get('functions_config'), f'unsupported settings in deploy {deploy}; review required')
        crons = {cron['name']: cron['cron'] for cron in info['function_schedules'] or ()}
        require(len(crons) == len(info['function_schedules'] or ()), f'a function of deploy {deploy} has two schedules')
        for listed in info['available_functions']:
            name = listed.get('n')
            require(isinstance(name, str) and re.fullmatch(self.functions['names'], name), f'a function of deploy {deploy} has an unexpected name')
            # Both are effective values. Netlify refuses an explicit region on this plan, so nobody sends them.
            require(listed.get('rg') in (None, site['region']) and listed.get('m') in (None, self.functions['memory']),
                    f'function {name} has its own region or memory; review required')
            old = last and last['functions'].get(name)
            leaving = [f for state in self.states() if (f := state['functions'].get(name)) and (name in self.despite or self.is_removed(name, f) and not self.guarded(name))]
            entries = [*(self.functions['approved'].get(name) or ()), *leaving]
            if old and not entries and self.is_removed(name, old):
                raise OtherFunction(name, f'function {name} stands in removed, but its keepUntil is not over')
            if not entries or name in found:
                raise OtherFunction(name, f'unexpected function {name}')
            f = matching(name, entries, {**listed, 'schedule': crons.get(name)})
            if last:  # the state also knows keepUntil and probe
                require(old and same(old, f), f'function {name} is not the one that was sent last; review required')
                f = old
            crons.pop(name, None)
            found[name] = f
        require(not last or len(found) == len(last['functions']), f'a function is missing in deploy {deploy}')
        require(not crons, f'deploy {deploy} has a schedule without a function')
        return found

    def check_files(self, files, deploy):
        require(deploy == self.unplanned or deploy not in self.kept or files == self.kept[deploy]['files'], f'deploy {deploy} has other files than its kept state')

    def sound(self, live):
        """A state that cannot be trusted could hide a time that rule 4 needs. live is the deploy that is live now."""
        reason = self.wrong and self.wrong[0][-1]
        require(not self.wrong or live in self.kept or self.described(live), f'{reason}; {self.blind(live, "")}')
        require(not self.wrong, f'{reason}; look at the site, then use {self.command("resolve", live)}')

    def last_operation(self, deploy):
        """The operation that says what a deploy should serve now, or an empty one: the last one that is no rollback.

        If it says less than an earlier one, nobody falls back to the earlier one, because the lost result can have been another one than the plan.
        """
        return next((entry for entry in reversed(self.changes) if entry.get('deploy') == deploy and entry['action'] != 'rollback'), {})

    def described(self, deploy):
        """Whether the last operation of a deploy has both digests of what it should serve. Without them, and without a kept state, nobody can compare it."""
        entry = self.last_operation(deploy)
        return bool(entry.get('manifest') and entry.get('settings'))

    def command(self, way, live):
        """The way out that a refusal names, with its program. cmd/sitepub decides it in the same way.

        It leads out, or it says what is other, or that nobody can compare the deploy; it accepts nothing in silence. Only the program
        that made an operation without a result can settle it, as long as the live deploy has no kept state.
        """
        own = way == 'resolve' and live not in self.kept and any(entry['tool'] == self.names['overlayTool'] and entry['state'] in IN_DOUBT for entry in self.changes)
        return f'{self.names["overlayTool" if own else "pageTool"]} {way} --live {live}'

    def blind(self, live, given):
        """Words for a live deploy that nothing describes. The command in them accepts it as it is, and only here nobody can say more."""
        return (f'there is no reliable record of what deploy {live} should serve: no line of the journal describes it in full, or its result is missing. So nobody can compare it. Find out who made it, and look at its files and functions. '
                f'If the site is good as it is: {self.command("resolve", live)}{given} --as-served')

    def check_live(self, deploy):
        """Without the state of the live deploy nobody knows whether a function is missing."""
        self.sound(deploy)
        way = 'resolve' if deploy in self.lines else 'adopt'
        require(deploy in self.kept, f'no kept state of deploy {deploy}; look at the site, then use {self.command(way, deploy)}')

    def check_release(self, files, functions):
        """The rules for a release, which sends the live functions again. The live deploy has the same ones, so it is a way back."""
        self.check_clock()
        self.check_routes(files, functions)
        self.check_functions(functions, None)

    def check_way_back(self, deploy, running, live):
        """The rules for a deploy that comes back, on its kept state. Rule 8 is a part of reading it. running has the functions of live."""
        self.sound(live)
        self.check_clock()
        require(deploy in self.kept, f'no kept state of deploy {deploy}, so there is no way back to it')
        functions = self.kept[deploy]['functions']
        try:
            needed = self.check_functions(functions, running)
        except Refusal as error:
            raise Refusal(f'no way back to {deploy}: {error}') from None
        require(needed or not self.despite, f'--back-despite {",".join(self.despite)} lifts nothing')
        self.packages(functions)

    # The life of a state

    def new(self, tool, previous, files, functions):
        """commit stays empty: an overlay has none, and nothing reads it."""
        return {'format': FORMAT, 'deploy': '', 'previous': previous, 'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'tool': tool, 'commit': '',
                'files': files, 'functions': functions}

    def prepare(self, state, packages, fingerprint):
        """Write everything that a later run needs, before the first request. Returns the fields for the journal."""
        self.save_packages(packages)
        return {'manifest': manifest(state), 'settings': settings_digest(state['functions']), 'good': self.save(self.pending_file(fingerprint), state)}

    def keep(self, state, deploy):
        """The state of a release that is live and good, before the journal says so."""
        return self.save_good({**state, 'deploy': deploy})

    def accept(self, tool, deploy, files, functions, last, as_served, given):
        """The state of the live deploy with the word of a person, and in words what is other than planned.

        What is served must be what its kept state (last) or the last operation of the journal says about this deploy; as_served lifts this. given has the
        other options of this command, so that the next one that it names is complete. keepUntil and probe come from the state of the release or, for a function that it does not have
        like this, from the configuration. Rule 4 holds, but not for releases that never got a result.
        """
        self.check_clock()
        require(as_served or last or self.described(deploy), self.blind(deploy, given))
        state = {**self.new(tool, '', files, functions), 'deploy': deploy}
        planned, differs = last, False
        if last:
            state |= {'previous': last['previous'], 'commit': last['commit']}
            differs = (manifest(last), settings_digest(last['functions'])) != (manifest(state), settings_digest(functions))
        entry = self.last_operation(deploy)
        if entry and not last:
            differs = entry.get('manifest') not in (None, '', manifest(state)) or entry.get('settings') not in (None, '', settings_digest(functions))
            state['previous'] = entry.get('previous') or ''
            if entry['state'] in IN_DOUBT:
                planned = self.pending.get(entry.get('fingerprint'))
        difference = difference_of(planned, state) if differs else ''
        require(as_served or not differs, f'{deploy} is not the one that was released: {difference}; use rollback, or resolve --live {deploy}{given} --as-served if the site is good as it is')
        old = planned['functions'] if planned else {}
        state['functions'] = {name: old[name] if name in old and same(old[name], f) else f for name, f in functions.items()}
        for name, reason in self.unguarded(self.good_states(), state['functions']):
            require(name in self.despite, f'{reason}; if the site is good all the same: resolve --live {deploy} --back-despite {name}')
        return (last if last and not differs else state), difference

    def save_live_packages(self, functions):
        """The deploy is live, with or without the package. But the next release needs it."""
        for name in sorted(functions):
            try:
                self.save_packages({name: self.package(name, functions[name])})
            except Refusal as error:
                print(f'Before the next release: {error}', file=sys.stderr)

    def tidy(self, current):
        """Take away what nobody needs any more, after a result, with a fresh view of the journal.

        These stay: the newest states of releases that nobody took back, those of the live deploy and of the one before, the
        one of the deploy that was live at the last decision, the pending ones of releases without a result, all with a keepUntil that is still to come, and every package that one of
        them or the configuration names. If a state cannot be read, everything stays.
        """
        self.sound(current)
        before = [entry.get('previous') for entry in self.changes if entry.get('deploy') == current and entry['action'] != 'rollback' and entry.get('previous')]
        # A release that was taken back does not count: otherwise some of them would push the way back of the live one out.
        gone, newest, counted = {entry['deploy'] for entry in self.changes if entry['action'] == 'publish' and entry['state'] == 'rolled-back'}, set(), 0
        for deploy in reversed(self.lines):
            if counted < self.names['goodStates']:
                newest.add(deploy)
            counted += deploy not in gone
        protecting = {deploy for deploy, state in self.kept.items() if any(map(coming, state['functions'].values()))}
        deploys = [deploy for deploy in self.lines if deploy in newest or deploy in (current, self.baseline, *before[-1:]) or deploy in protecting]
        states = [*(self.kept[deploy] for deploy in deploys if deploy in self.kept), *(state for _entry, state in self.guards), *self.pending.values()]
        lines = [*(self.lines[deploy] for deploy in deploys), *(entry for entry, _state in self.guards)]
        functions = [*(f for entries in self.functions['approved'].values() for f in entries), *(f for state in states for f in state['functions'].values())]
        # A state that no line names had a line that is missing as a whole, or a run ended before it wrote one. If a time in it
        # is still to come, it never goes in silence.
        for name in self.unnamed():
            times, unread = self.look_at(self.names['good'], name)
            if times or unread:
                self.move_former(name, times, unread)
        self.remove_others(self.names['good'], {*map(self.good_file, lines), *map(self.pending_file, self.pending)})
        self.remove_others(self.names['packages'], {self.package_file(f['package']) for f in functions})

    def remove_others(self, directory, needed):
        try:
            place = self.directory(directory)
        except FileNotFoundError:
            return
        try:
            others = sorted(name for name in os.listdir(place) if name not in needed and self.has_form(name))
            for name in others:
                step('remove ' + name)
                os.unlink(name, dir_fd=place)
            if others:
                sync(place)
        finally:
            os.close(place)


def check_binary(data, name, limit):
    """A zip with one program, no other entry, and nothing before or behind it. It goes with the last function in Go."""
    end = len(data) - zipfile.sizeEndCentDir
    require(end > 0 and data.startswith(zipfile.stringFileHeader) and data.startswith(zipfile.stringEndArchive, end), 'something before or behind the zip')
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            entries = bundle.infolist()
            require([entry.filename for entry in entries] == [name], 'other files than expected')
            mode = entries[0].external_attr >> 16
            require(stat.S_IFMT(mode) in (0, stat.S_IFREG) and stat.S_IMODE(mode) == 0o755, 'the program is no executable file')
            with bundle.open(entries[0]) as program:
                require(len(program.read(limit + 1)) <= limit, 'a damaged or too large program')
    except (zipfile.BadZipFile, zipfile.zlib.error, RuntimeError, EOFError, ValueError):
        raise Refusal('a damaged zip') from None
