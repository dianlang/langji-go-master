import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import vajra_go
from module_huiji.config_loader import config_loader


ROOT = Path(__file__).resolve().parents[1]


class CLITest(unittest.TestCase):
    def run_cli(self, *args, ini=None):
        with tempfile.TemporaryDirectory() as directory:
            workdir = Path(directory)
            if ini is not None:
                (workdir / 'config.ini').write_text(ini, encoding='utf-8')
            result = subprocess.run(
                [sys.executable, '-S', str(ROOT / 'vajra_go.py'), *args],
                cwd=workdir, capture_output=True, encoding='utf-8', timeout=10,
                env={**os.environ, 'PYTHONIOENCODING': 'utf-8', 'PYTHONPATH': ''},
            )
            self.assertFalse((workdir / 'wikitext').exists())
            self.assertFalse((workdir / 'wikitext_sync').exists())
            return result

    def test_help_requires_no_config_or_installed_packages(self):
        for args, expected in [
            (('--help',), 'GBF Wiki Bot'),
            (('image', '--help'), 'weapon_skill'),
            (('wiki', '--help'), 'autodb'),
        ]:
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(expected, result.stdout)

    def test_invalid_arguments_are_rejected_before_reading_config(self):
        for args in [(), ('image', 'unknown'), ('wiki',), ('wiki', 'all'),
                     ('tabx', 'typo'), ('upload',)]:
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertNotIn('config.ini', result.stderr)

    def test_missing_config(self):
        result = self.run_cli('data')
        self.assertEqual(result.returncode, 2)
        self.assertIn('config.ini.example', result.stderr)

    def test_malformed_config_does_not_print_its_contents(self):
        result = self.run_cli('data', ini='secret-marker-without-a-section')
        self.assertEqual(result.returncode, 2)
        self.assertIn('无法读取 config.ini', result.stderr)
        self.assertNotIn('secret-marker', result.stdout + result.stderr)

    def test_empty_config(self):
        result = self.run_cli('data', ini='; comment only\n')
        self.assertEqual(result.returncode, 2)
        self.assertIn('没有可用的配置', result.stderr)

    def test_supported_commands_still_dispatch_to_existing_handlers(self):
        cases = [
            (['image', 'skill'], 'download_data_image', ('img_type', 'skill')),
            (['data'], 'download_game_data', None),
            (['reload'], 'reload_all_data', None),
            (['news'], 'download_all_news', None),
            (['find'], 'find_new_game_data', ('find_order', 'new')),
            (['find', 'old'], 'find_new_game_data', ('find_order', 'old')),
            (['tabx', 'download'], 'gbf_wiki_tabx_updater', ('command', 'download')),
            (['tabx', 'upload'], 'gbf_wiki_tabx_updater', ('command', 'upload')),
            (['wiki', 'item'], 'gbf_wiki_page_updater', ('command', 'item')),
            (['gacha'], 'update_shabi', None),
            (['uplist'], 'update_gachauplist', None),
            (['upload', 'images'], 'upload_image', ('path', 'images')),
        ]
        for argv, handler, expected in cases:
            with self.subTest(argv=argv):
                cfg = {'WIKI': {'username': 'dummy'}}
                callback = Mock()
                gbf = Mock(**{handler: callback})
                with patch('os.path.isfile', return_value=True), \
                     patch('module_huiji.config_loader.config_loader', return_value=cfg), \
                     patch.dict(sys.modules, {'module_gbf': gbf}), \
                     patch.object(vajra_go, 'init') as init:
                    vajra_go.main(argv)
                init.assert_called_once_with()
                callback.assert_called_once()
                passed_cfg, args = callback.call_args.args
                self.assertIs(passed_cfg, cfg)
                if expected:
                    self.assertEqual(getattr(args, expected[0]), expected[1])


class ConfigTest(unittest.TestCase):
    def test_accepts_utf8_bom_and_gbk_with_literal_percent(self):
        for encoding in ('utf-8', 'utf-8-sig', 'gbk'):
            with self.subTest(encoding=encoding), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'config.ini'
                path.write_text('[WIKI]\nusername = 狼姬\npassword = a%b\n', encoding=encoding)
                self.assertEqual(config_loader(path)['WIKI'],
                                 {'username': '狼姬', 'password': 'a%b'})

    def test_example_can_be_parsed(self):
        example = config_loader(ROOT / 'config.ini.example')
        self.assertEqual(set(example), {'SIM', 'WIKI', 'TABX', 'IMAGE'})
        self.assertEqual(example['WIKI']['password'], '')


if __name__ == '__main__':
    unittest.main()
