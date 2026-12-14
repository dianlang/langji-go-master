import logging
import os
import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from module_huiji.api_access import (
    AUTH_EXIT, AUTH_HEADER, GBF_API, WikiAccessError, api_headers,
)
from module_huiji.huijiWiki import HuijiWiki, WikiPoster
from vajra_panel import Panel, main, run_job
from vajra_wiki_preview import WikiAPI, read_preview, stage


def response(status=200, body=None):
    value = Mock(status_code=status, cookies={})
    value.json.return_value = {} if body is None else body
    return value


class AccessTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {'HUIJI_AUTH_KEY': 'test-fixture-only'}, clear=True).start()
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)

    def test_reads_file_in_preference_to_env_and_never_keys_other_urls(self):
        f = self.root / 'key'
        f.write_bytes(b'only-local-key\r\n')
        with patch.dict(os.environ, {'HUIJI_AUTH_KEY_FILE': str(f)}):
            self.assertEqual(api_headers(GBF_API), {AUTH_HEADER: 'only-local-key'})
            for url in (GBF_API.replace('https:', 'http:'), GBF_API.replace('api.php', 'index.php'),
                        'https://gbf.wiki/api.php', 'https://gbf.huijiwiki.com.example.org/api.php'):
                self.assertEqual(api_headers(url), {})
        with patch.dict(os.environ, {'HUIJI_AUTH_KEY': 'foo\r\nX-Forged: yes'}):
            with self.assertRaisesRegex(WikiAccessError, 'API 未授权') as err:
                api_headers(GBF_API)
            self.assertNotIn('Forged', str(err.exception))

    def test_missing_configured_key_file_stops_before_network(self):
        api = WikiAPI(Mock())
        with patch.dict(os.environ, {'HUIJI_AUTH_KEY_FILE': str(self.root / 'absent')}):
            with self.assertRaises(WikiAccessError):
                api.check_access()
        api.session.request.assert_not_called()

    def test_real_text_preview_reads_before_and_does_not_publish(self):
        session = Mock()
        session.request.side_effect = [
            response(body={'query': {'general': {'sitename': 'test'}}}),
            response(body={'query': {'pages': [{'revisions': [{
                'revid': 42, 'timestamp': 'now', 'slots': {'main': {'content': 'before'}},
            }]}]}}),
        ]
        api = WikiAPI(session)
        stage('wiki-item', lambda: HuijiWiki('gbf').edit('Test', 'after'),
              directory=self.root, wiki=api)
        [item] = read_preview(self.root)['entries']
        self.assertEqual((item['revision'], item['before'], item['after']), (42, 'before', 'after'))
        self.assertEqual([c.args[0] for c in session.request.call_args_list], ['GET', 'GET'])
        for c in session.request.call_args_list:
            self.assertEqual(c.args[1], GBF_API)
            self.assertFalse(c.kwargs['allow_redirects'])
            self.assertEqual(c.kwargs['headers'], {AUTH_HEADER: 'test-fixture-only'})
            self.assertNotIn(AUTH_HEADER, c.kwargs['params'])
        self.assertNotIn('test-fixture-only', (self.root / 'panel-wiki-preview.json').read_text())

    def test_denied_preview_does_not_run_generator_or_record_no_changes(self):
        for code in (302, 401, 403):
            with self.subTest(code=code):
                generator = Mock()
                session = Mock()
                session.request.return_value = response(code)
                with self.assertRaises(WikiAccessError):
                    stage('wiki-item', generator, directory=self.root, wiki=WikiAPI(session))
                generator.assert_not_called()
                self.assertFalse((self.root / 'panel-wiki-preview.json').exists())
                session.request.assert_called_once()

    def test_challenge_html_is_not_treated_as_empty_json(self):
        api = WikiAPI(Mock())
        api.session.request.return_value = response()
        api.session.request.return_value.json.side_effect = ValueError('sensitive HTML')
        with self.assertRaises(WikiAccessError) as err:
            api.check_access()
        self.assertNotIn('sensitive HTML', str(err.exception))

    def test_wiki_poster_auth_for_read_post_and_upload_but_not_public_raw(self):
        poster = WikiPoster(queue.Queue(), queue.Queue(), GBF_API, None, {'user-agent': 'test'})
        clients = 'module_huiji.huijiWiki.requests.'
        with patch(clients + 'get', return_value=response()) as get, \
             patch(clients + 'post', return_value=response()) as post:
            self.assertTrue(poster._call({'type': 'get', 'params': {'action': 'query'}}))
            self.assertEqual(get.call_args.kwargs['headers'][AUTH_HEADER], 'test-fixture-only')
            self.assertFalse(get.call_args.kwargs['allow_redirects'])
            self.assertTrue(poster._call({'type': 'params', 'params': {'action': 'query'}}))
            self.assertIn('data', post.call_args.kwargs)
            self.assertFalse(post.call_args.kwargs['allow_redirects'])
            self.assertTrue(poster._call({'type': 'files', 'params': {'action': (None, 'upload')}}))
            self.assertIn('files', post.call_args.kwargs)
            self.assertEqual(post.call_args.kwargs['headers'][AUTH_HEADER], 'test-fixture-only')
            poster._purely_get(GBF_API.replace('api.php', 'index.php'))
            self.assertNotIn(AUTH_HEADER, get.call_args.kwargs['headers'])

    def test_legacy_denial_aborts_preview_even_if_generator_ignores_it(self):
        poster = WikiPoster(queue.Queue(), queue.Queue(), GBF_API, None, {})
        poster.result = {'previous': 'stale result'}
        with patch('module_huiji.huijiWiki.requests.get', return_value=response(403)):
            with self.assertRaises(WikiAccessError):
                stage('wiki-item',
                      lambda: poster._call({'type': 'get', 'params': {'action': 'query'}}),
                      directory=self.root, wiki=Mock())
        self.assertIsNone(poster.result)
        self.assertFalse((self.root / 'panel-wiki-preview.json').exists())

    def test_check_wiki_is_read_only_and_prints_no_page_source(self):
        with patch('sys.argv', ['vajra_panel.py', '--check-wiki']), \
             patch('vajra_wiki_preview.WikiAPI') as fake, patch('builtins.print') as out:
            wiki = fake.return_value.__enter__.return_value
            wiki.page.return_value = (45, 'now', 'private source')
            self.assertEqual(main(), 0)
        wiki.check_access.assert_called_once()
        wiki.page.assert_called_once_with('首页')
        wiki.login.assert_not_called()
        wiki.publish.assert_not_called()
        self.assertNotIn('private source', str(out.call_args))

    def test_panel_has_an_explicit_secret_free_auth_failure_state(self):
        panel = Panel('0123456789xx', self.root, False, Mock(return_value=AUTH_EXIT))
        panel.execute('wiki-item')
        self.assertEqual(panel.state['phase'], 'wiki-access')
        self.assertIn('Wiki API 授权或访问失败', panel.page('').decode())
        with patch('vajra_jobs.dispatch', side_effect=WikiAccessError('secret payload')), \
             self.assertLogs('vajra_panel', logging.ERROR) as log:
            self.assertEqual(run_job('wiki-item'), AUTH_EXIT)
        self.assertNotIn('secret payload', ''.join(log.output))

    def test_publish_api_uses_same_header_for_query_and_post(self):
        session = Mock()
        api = WikiAPI(session)
        session.request.side_effect = [
            response(body={'query': {'tokens': {'logintoken': 'login-token'}}}),
            response(body={'clientlogin': {'status': 'PASS'}}),
        ]
        api.login('example', 'example-password')
        calls = session.request.call_args_list
        self.assertEqual([c.args[0] for c in calls], ['GET', 'POST'])
        for c in calls:
            self.assertEqual(c.kwargs['headers'][AUTH_HEADER], 'test-fixture-only')
            self.assertFalse(c.kwargs['allow_redirects'])
        self.assertNotIn('params', calls[1].kwargs)


if __name__ == '__main__':
    unittest.main()
