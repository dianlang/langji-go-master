import base64
from http.server import HTTPServer
import http.client
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock
from urllib.parse import urlencode

from vajra_panel import Panel, handler_for


class PanelTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.work = Path(self.directory.name)
        self.secret = 'f' * 64
        self.run_job = Mock(return_value=0)
        self.panel = Panel(self.secret, self.work, True, self.run_job)
        self.server = HTTPServer(('127.0.0.1', 0), handler_for(self.panel))
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.addCleanup(self.thread.join, 2)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, url='/', *, password=None, form=None):
        headers = {}
        if password is not None:
            headers['Authorization'] = 'Basic ' + base64.b64encode(
                ('operator:' + password).encode()).decode()
        if form is not None:
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
        try:
            conn.request('GET' if form is None else 'POST', url,
                         body=None if form is None else urlencode(form), headers=headers)
            response = conn.getresponse()
            return response.status, response.getheader('Location'), response.read().decode()
        finally:
            conn.close()

    def test_requires_login_for_page_and_tasks(self):
        self.assertEqual(self.call()[0], 401)
        self.assertEqual(self.call(password='wrong')[0], 401)
        self.assertEqual(self.call('/jobs', form={'task': 'status', 'csrf': self.panel.csrf})[0], 401)
        self.assertIn('更新状态 / Buff 图标', self.call(password=self.secret)[2])

    def test_blocks_invalid_csrf_and_non_allowed_task(self):
        self.assertEqual(self.call('/jobs', password=self.secret, form={
            'task': 'status', 'csrf': 'bad'})[0], 403)
        for task in ('wiki', 'skill && echo bad'):
            self.assertEqual(self.call('/jobs', password=self.secret, form={
                'task': task, 'csrf': self.panel.csrf})[0], 400)
        self.run_job.assert_not_called()
        self.assertFalse(self.panel.path.exists())

    def test_dry_run_persists_result_without_dispatch(self):
        self.assertEqual(self.call('/jobs', password=self.secret, form={
            'task': 'status', 'csrf': self.panel.csrf})[:2], (303, '/'))
        self.assertIn('试运行通过', self.call(password=self.secret)[2])
        fresh = Panel(self.secret, self.work, True, self.run_job)
        self.assertEqual(fresh.state['phase'], 'dry-run')
        self.assertEqual(fresh.state['task'], 'status')
        self.run_job.assert_not_called()

    def test_running_disables_second_task_and_displays_progress(self):
        self.panel.dry_run = False
        entered, release, finished = [threading.Event() for _ in range(3)]

        def run(task):
            entered.set()
            release.wait(3)
            return 0

        self.run_job.side_effect = run
        original = self.panel.save

        def save(phase, task):
            original(phase, task)
            if phase == 'done':
                finished.set()

        self.panel.save = save
        try:
            self.assertEqual(self.panel.start('status'), 'accepted')
            self.assertTrue(entered.wait(2))
            result = self.call('/jobs', password=self.secret, form={
                'task': 'skill', 'csrf': self.panel.csrf})
            self.assertEqual(result[:2], (303, '/?notice=busy'))
            self.assertIn('正在更新', self.call(password=self.secret)[2])
        finally:
            release.set()
        self.assertTrue(finished.wait(2))
        self.run_job.assert_called_once_with('status')
        self.assertIn('任务已结束', self.call(password=self.secret)[2])

    def test_failure_timeout_and_restarted_running_job(self):
        self.run_job.return_value = 1
        self.panel.execute('skill')
        self.assertEqual(self.panel.state['phase'], 'failed')
        self.run_job.side_effect = subprocess.TimeoutExpired('stub', 1)
        self.panel.execute('skill')
        self.assertEqual(self.panel.state['phase'], 'timeout')
        self.panel.save('running', 'skill')
        fresh = Panel(self.secret, self.work, True, self.run_job)
        self.assertEqual(fresh.state['phase'], 'interrupted')


if __name__ == '__main__':
    unittest.main()
