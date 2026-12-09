import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

from vajra_jobs import JOBS, check_cfg
from vajra_panel import Panel
from vajra_wiki_preview import WikiAPI, image_bytes, read_preview, stage


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_demo_lists_every_task_and_generates_escaped_review_without_runner(self):
        run = Mock()
        publish = Mock()
        view = Panel('sample', self.root, False, run, demo=True, publish=publish)
        page = view.page('').decode()
        for key in JOBS:
            self.assertIn(f'value="{key}"', page)
        self.assertEqual(len(JOBS), 28)
        self.assertEqual(view.start('wiki-summon'), 'accepted')
        entry, = read_preview(self.root)['entries']
        self.assertIn('演示', view.review(entry).decode())
        self.assertNotIn('确认发布这 1 项', view.review(entry).decode())
        self.assertEqual(view.confirm(entry['id']), 'blocked')
        run.assert_not_called()
        publish.assert_not_called()

    def test_strong_password_and_configuration_limits(self):
        with self.assertRaises(ValueError):
            Panel('short!', self.root, True, Mock())
        Panel('x' * 12, self.root, True, Mock())
        with self.assertRaisesRegex(ValueError, 'cookies.json'):
            check_cfg({'SIM': {'user_agent': 'sample'}}, JOBS['data'])
        with self.assertRaisesRegex(ValueError, '最多'):
            check_cfg({'IMAGE': {'sk_start': '1', 'sk_end': '9999999'}}, JOBS['skill'])
        with self.assertRaisesRegex(ValueError, '表格名称'):
            check_cfg({'TABX': {'list': '../escape'}}, JOBS['tabx-download'])

    def test_image_manifest_detects_modification_and_ignores_symlinks(self):
        folder = self.root / 'IMAGE' / 'new'
        folder.mkdir(parents=True)
        image = folder / 'preview.png'
        image.write_bytes(b'\x89PNG\r\n\x1a\nfixture')
        (folder / 'secret.png').symlink_to(image)
        (folder / 'bad.png').write_bytes(b'<script>bad</script>')
        stage('upload', directory=self.root)
        item, = read_preview(self.root)['entries']
        self.assertEqual(item['title'], 'preview.png')
        self.assertEqual(image_bytes(self.root, item), image.read_bytes())
        image.write_bytes(image.read_bytes() + b'modified')
        with self.assertRaisesRegex(ValueError, '已变化'):
            image_bytes(self.root, item)

    def test_reviewed_page_only_and_stale_revision_blocked_before_edit(self):
        wiki = WikiAPI(Mock())
        entry = {'kind': 'page', 'title': 'Test', 'before': 'old', 'after': 'new', 'revision': 10}
        wiki.page = Mock(return_value=(11, 'timestamp', 'old'))
        wiki.call = Mock(side_effect=[{'query': {'tokens': {'csrftoken': 'test'}}},
                                      {'edit': {'result': 'Success'}}])
        with self.assertRaisesRegex(ValueError, '已变化'):
            wiki.publish(entry, self.root)
        wiki.call.assert_not_called()
        wiki.page.return_value = (10, 'timestamp', 'old')
        wiki.publish(entry, self.root)
        method, data = wiki.call.call_args.args
        self.assertEqual(method, 'POST')
        self.assertEqual(data['baserevid'], 10)
        self.assertEqual(data['text'], 'new')
        self.assertNotIn('ignorewarnings', data)

    def test_image_upload_never_replaces_existing_title(self):
        wiki = WikiAPI(Mock())
        wiki.call = Mock(side_effect=[{'query': {'tokens': {'csrftoken': 'test'}}},
                                      {'query': {'pages': [{'imageinfo': [{}]}]}}])
        with self.assertRaisesRegex(ValueError, '不会覆盖'):
            wiki.publish({'kind': 'image', 'title': 'Existing.png'}, self.root)
        self.assertTrue(all(call.args[0] == 'GET' for call in wiki.call.call_args_list))

    def test_legacy_generation_captures_writes_without_contacting_remote(self):
        from module_huiji.huijiWiki import HuijiWiki, WikiPoster
        wiki = Mock()
        wiki.page.return_value = (41, 'timestamp', '<old>')
        def generator():
            client = HuijiWiki('gbf')
            self.assertTrue(client.login('', ''))
            self.assertTrue(client.get_edit_token())
            client.edit('Test', '<script>new</script>')
        stage('wiki-item', generator, directory=self.root, wiki=wiki)
        record, = read_preview(self.root)['entries']
        self.assertEqual(record['after'], '<script>new</script>')
        panel = Panel('x' * 12, self.root, True, Mock())
        rendered = panel.review(record).decode()
        self.assertIn('&lt;script&gt;', rendered)
        self.assertNotIn('<script>', rendered)

        def rejected():
            attacker = object.__new__(WikiPoster)
            try:
                attacker._call({'params': {'action': 'delete'}})
            except ValueError:
                pass
        with self.assertRaisesRegex(ValueError, '未经支持'):
            stage('wiki-item', rejected, directory=self.root, wiki=wiki)

    def test_confirm_requires_latest_exact_preview_and_consumes_on_success(self):
        from vajra_wiki_preview import save_preview
        key = 'b' * 32 + '-0'
        entry = {'id': key, 'kind': 'page', 'title': 'Test',
                 'before': 'old', 'after': 'new', 'revision': 7}
        save_preview(self.root, {'task': 'wiki-item', 'entries': [entry]})
        mock = Mock()
        done = threading.Event()
        panel = Panel('x' * 12, self.root, False, Mock(), publish=mock)
        save = panel.save
        def monitored(phase, task):
            save(phase, task)
            if phase == 'published':
                done.set()
        panel.save = monitored
        self.assertEqual(panel.confirm('a' * 32 + '-0'), 'blocked')
        self.assertEqual(panel.confirm(key), 'accepted')
        self.assertTrue(done.wait(2))
        mock.assert_called_once_with(entry)
        self.assertEqual(panel.confirm(key), 'blocked')
