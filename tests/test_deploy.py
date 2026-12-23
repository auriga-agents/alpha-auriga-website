"""Offline controls: no credentials, deployment or function invocations."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import deploy as d


DEPLOY = 'a' * 24
NEW = 'b' * 24
LEGACY = ['/index.html', '/de/index.html', '/results.html', '/de/results.html',
          '/results_fixed.html', '/timeline.html', '/styles.css']
MIP = {d.PREFIX + 'index.html': b'landing', d.PREFIX + 'reports/day/index.html': b'report'}
ZIPS = {name: b'zip ' + name.encode() for name in d.FUNCTIONS}


class ReadOnlyAPI:
    def __init__(self):
        self.paths = LEGACY.copy()
        self.info = dict(id=DEPLOY, site_id=d.SITE, state='ready', functions_region='cmh',
                         functions_region_overrides=[], function_schedules=[],
                         available_functions=[dict(n=n, r=d.RUNTIME, d='1' * 64, m=1024, rg='us-east-2')
                                              for n in sorted(d.FUNCTIONS)])

    def request(self, path):  # intentionally no method or request body
        if path == '/sites/' + d.SITE:
            return dict(id=d.SITE, name='alpha-auriga', custom_domain='alpha-auriga.com',
                        functions_region='us-east-2', use_functions=True,
                        processing_settings={'html': {'pretty_urls': False}},
                        published_deploy={'id': DEPLOY})
        if path == '/deploys/' + DEPLOY:
            return self.info
        if path.startswith('/deploys/' + DEPLOY + '/files?page='):
            page = int(path.split('page=')[1].split('&')[0])
            return [dict(id=p, path=p, site_id=d.SITE, deploy_id=DEPLOY, sha='f' * 40)
                    for p in self.paths[(page-1)*d.PAGE_SIZE:page*d.PAGE_SIZE]]
        raise AssertionError(path)


class Server(ReadOnlyAPI):
    """A site that finishes a deploy after the uploads and then publishes a production deploy."""

    def __init__(self, review, **changes):
        super().__init__()
        self.manifest, self.live, self.writes, self.lost = review['manifest'], DEPLOY, [], None
        self.reply = {'id': NEW, 'site_id': d.SITE, 'context': None,
                      'required': [d.file_digest(b) for b in MIP.values()],
                      'required_functions': [d.sha256(b) for b in ZIPS.values()], **changes}

    def request(self, path, method='GET', body=None):
        if method != 'GET':
            self.writes.append((method, path))
            if path.endswith('/restore'):
                self.live = path.split('/')[-2]
            elif method == 'PUT' and self.reply['context'] == 'production':
                self.live = NEW
            return self.reply if method == 'POST' else None
        if path == '/sites/' + d.SITE:
            return dict(super().request(path), published_deploy={'id': self.live})
        if path == '/deploys/' + NEW:
            return dict(self.info, available_functions=[
                dict(n=n, r=d.RUNTIME, d=v) for n, v in self.manifest['functions'].items()])
        if path == '/deploys/' + DEPLOY:
            return dict(self.info, context='production')
        if path.startswith(f'/deploys/{NEW}/files?page='):
            return [] if not path.split('page=')[1].startswith('1&') else [
                dict(id=p, path=p, site_id=d.SITE, deploy_id=NEW, sha=v)
                for p, v in self.manifest['files'].items() if p != self.lost]
        return super().request(path)


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.api = ReadOnlyAPI()
        mock = patch.object(d, 'pages', return_value=(d.BASE, MIP.copy()))
        mock.start()
        self.addCleanup(mock.stop)
        build = patch.object(d, 'build_functions', return_value=('c' * 40, ZIPS.copy()))
        build.start()
        self.addCleanup(build.stop)

    @patch.object(d, 'PAGE_SIZE', 2)
    def test_complete_plan_and_deterministic_approval(self):
        report, assets, zips = d.plan(self.api, 'live')
        manifest = report['manifest']
        self.assertIs(manifest['draft'], True)
        self.assertEqual(set(manifest['files']), set(LEGACY) | set(MIP))
        self.assertEqual(set(manifest['functions']), d.FUNCTIONS)
        self.assertEqual(manifest['functions_config']['chat'], {})
        self.assertEqual(assets, MIP)
        self.assertEqual(zips, ZIPS)
        self.assertEqual(manifest['functions'], {n: d.sha256(b) for n, b in ZIPS.items()})
        self.assertEqual(report['publishedFunctions'], {n: '1' * 64 for n in d.FUNCTIONS})
        self.assertEqual(d.plan(self.api, 'live')[0]['planSha256'], report['planSha256'])

    def test_missing_current_or_future_function(self):
        self.api.info['available_functions'].pop()
        with self.assertRaises(d.Refusal):
            d.plan(self.api, 'live')
        with self.assertRaises(d.Refusal):
            d.preserve({}, {}, {'chat': 'a'})

    def test_no_lost_archive_report(self):
        self.api.paths.append(d.PREFIX + 'reports/old/index.html')
        with self.assertRaisesRegex(d.Refusal, 'reports/old'):
            d.plan(self.api, 'live')

    @patch.object(d, 'rendered', return_value={'/index.html': b'en'})
    def test_incomplete_render(self, *_):
        with self.assertRaisesRegex(d.Refusal, '/results_fixed.html'):
            d.plan(self.api, 'build')

    def test_no_unreviewed_settings(self):
        self.api.info['function_schedules'] = [{'name': 'chat'}]
        with self.assertRaises(d.Refusal):
            d.plan(self.api, 'live')
        self.api.info['function_schedules'] = []
        for key, value in [('rg', 'eu-central-1'), ('m', 2048), ('vcpu', 1)]:
            with self.subTest(key=key), patch.dict(self.api.info['available_functions'][0], {key: value}):
                with self.assertRaises(d.Refusal):
                    d.plan(self.api, 'live')

    @patch.object(d, 'PAGE_SIZE', 100)
    def test_short_page_does_not_end_the_inventory(self):
        pages = {1: LEGACY[:5], 2: LEGACY[5:]}

        class Short(ReadOnlyAPI):
            def request(self, path):
                if '/files?page=' not in path:
                    return super().request(path)
                page = int(path.split('page=')[1].split('&')[0])
                return [dict(id=p, path=p, site_id=d.SITE, deploy_id=DEPLOY, sha='f' * 40)
                        for p in pages.get(page, [])]

        self.assertEqual(set(d.inventory(Short(), DEPLOY)), set(LEGACY))

    def plan(self, **kwargs):
        return d.plan(self.api, 'live', **kwargs)

    def test_draft_and_publish_are_confirmed_by_their_context(self):
        for publish in (False, True):
            review, assets, zips = self.plan(publish=publish)
            context = 'production' if publish else 'deploy-preview'
            server = Server(review, context=context)
            result = d.send(server, review, assets, zips, review['planSha256'])
            self.assertEqual((result['deploy'], result['published']), (NEW, publish))
            self.assertEqual(server.live, NEW if publish else DEPLOY)
            self.assertEqual([m for m, _ in server.writes], ['POST'] + ['PUT'] * 6)
            other = 'deploy-preview' if publish else 'production'
            for changes in ({'context': other}, {'published_at': 'now'}, {'draft': publish}, {'id': DEPLOY}):
                server = Server(review, **{'context': context, **changes})
                with self.subTest(publish=publish, changes=changes), self.assertRaises(d.Refusal):
                    d.send(server, review, assets, zips, review['planSha256'])
                self.assertEqual([m for m, _ in server.writes], ['POST'])

    def test_a_draft_approval_never_publishes(self):
        draft, assets, zips = self.plan()
        release = self.plan(publish=True)[0]
        self.assertNotEqual(draft['planSha256'], release['planSha256'])
        server = Server(release, context='production')
        with self.assertRaises(d.Refusal):
            d.send(server, release, assets, zips, draft['planSha256'])
        self.assertEqual(server.writes, [])

    def test_wrong_inventory_is_reported_after_the_upload(self):
        review, assets, zips = self.plan()
        server = Server(review, context='deploy-preview')
        server.lost = '/timeline.html'
        with self.assertRaisesRegex(d.Refusal, 'File digests differ'):
            d.send(server, review, assets, zips, review['planSha256'])

    def test_overlay_changes_only_existing_live_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'timeline.html').write_bytes(b'new')
            review, assets, _ = self.plan(patch=tmp, mip=False)
            files = review['manifest']['files']
            self.assertEqual(set(files), set(LEGACY))
            self.assertEqual([p for p in LEGACY if files[p] != 'f' * 40], ['/timeline.html'])
            self.assertEqual(assets, {'/timeline.html': b'new'})
            (Path(tmp) / 'unknown.html').write_bytes(b'x')
            with self.assertRaisesRegex(d.Refusal, 'existing live file'):
                self.plan(patch=tmp, mip=False)
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(d.Refusal, 'Empty'):
            self.plan(patch=tmp, mip=False)

    def test_published_mip_pages_cannot_be_left_out(self):
        self.api.paths.append(d.PREFIX + 'index.html')
        with self.assertRaisesRegex(d.Refusal, 'Missing live paths'):
            self.plan(mip=False)

    def test_rollback_only_from_the_expected_deploy(self):
        server = Server(self.plan()[0], context='production')
        server.live = NEW
        with self.assertRaisesRegex(d.Refusal, 'Another deploy'):
            d.rollback(server, DEPLOY, 'c' * 24)
        self.assertEqual(server.writes, [])
        self.assertEqual(d.rollback(server, DEPLOY, NEW)['status'], 'rolled back')
        self.assertEqual(server.live, DEPLOY)

    def test_each_mode_sends_only_its_own_request(self):
        api = object.__new__(d.Netlify)
        api.draft = None
        create, restore = f'/sites/{d.SITE}/deploys', f'/sites/{d.SITE}/deploys/{DEPLOY}/restore'
        for mode, path, body in (('draft', create, {'draft': False}), ('draft', restore, None),
                                 ('publish', create, {'draft': True}), ('publish', restore, None),
                                 ('rollback', create, {'draft': False}), ('rollback', restore, {}),
                                 ('plan', restore, None)):
            api.mode = mode
            with self.subTest(mode=mode, path=path), self.assertRaises((d.Refusal, AttributeError)):
                api.request(path, 'POST', body)

    def test_uploads_only_to_the_new_draft(self):
        api = object.__new__(d.Netlify)
        api.mode, api.draft = 'draft', None
        with self.assertRaisesRegex(d.Refusal, 'Invalid upload'):
            api.request(f'/deploys/{DEPLOY}/files/index.html', 'PUT', b'x')
        api.draft = 'b' * 24
        with self.assertRaisesRegex(d.Refusal, 'Invalid upload'):
            api.request(f'/deploys/{DEPLOY}/files/index.html', 'PUT', b'x')

    def test_no_unavailable_bytes_or_duplicate_upload(self):
        self.assertEqual(len(d.uploads(['x', 'x'], {'a': 'x', 'b': 'x'}, ['a', 'b'])), 1)
        with self.assertRaises(d.Refusal):
            d.uploads(['missing'], {}, [])

    def test_no_special_files(self):
        for path in ['../x', 'a//b', '.forgejo/x', 'a/_redirects', 'a/.git/x', 'results.qmd']:
            with self.subTest(path=path), self.assertRaises(d.Refusal):
                d.check_path(path)

    def test_read_only_transport(self):
        api = object.__new__(d.Netlify)  # deliberately no token
        api.mode = 'plan'
        for method in ['POST', 'PUT', 'DELETE']:
            with self.assertRaisesRegex(d.Refusal, 'Read-only'):
                api.request('/', method)
