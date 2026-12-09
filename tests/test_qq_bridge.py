import hashlib
import hmac
import http.client
import json
import subprocess
import threading
import time
import unittest
from http.server import HTTPServer
from unittest.mock import Mock

from qq_bridge import Bridge, handler_for, match_command, signature_ok


def event(command='更新状态图标', message_id=1, **overrides):
    return {
        'post_type': 'message', 'message_type': 'group', 'self_id': 100,
        'group_id': 200, 'user_id': 300, 'time': int(time.time()),
        'message_id': message_id,
        'message': [{'type': 'at', 'data': {'qq': '100'}},
                    {'type': 'text', 'data': {'text': ' ' + command}}],
        **overrides,
    }


def matched(item):
    return match_command(item, '100', {'200'}, {'300'}, int(time.time()))


class BridgeTest(unittest.TestCase):
    def bridge(self, run=None, dry_run=True):
        return Bridge('100', {'200'}, {'300'}, Mock(), run or Mock(return_value=0), dry_run)

    def test_only_exact_commands_from_authorized_group_and_user(self):
        self.assertEqual(matched(event()), ('200', 1, '更新状态图标'))
        for item in (event('更新状态图标; echo bad'), event('上传图片'), event(group_id=201),
                     event(user_id=301), event(self_id=101), event(user_id=100),
                     event(time=int(time.time()) - 180), event(anonymous={'id': 1}),
                     event(message='[CQ:at,qq=100] 更新状态图标'),
                     event(message=[{'type': 'text', 'data': {'text': '更新状态图标'}}]),
                     event(message=[{'type': 'at', 'data': {'qq': 'all'}}])):
            with self.subTest(item=item):
                self.assertIsNone(matched(item))

    def test_dry_run_acknowledges_once_and_never_executes(self):
        bridge = self.bridge()
        bridge.accept(event())
        bridge.accept(event())
        bridge.run.assert_not_called()
        bridge.reply.assert_called_once_with('200', '试运行：已识别「更新状态图标」，没有执行下载。')

    def test_serializes_jobs_and_reports_progress(self):
        entered, release, finished = (threading.Event() for _ in range(3))

        def run(args):
            self.assertEqual(args, ('image', 'status'))
            entered.set()
            release.wait(timeout=2)
            return 0

        bridge = self.bridge(Mock(side_effect=run), dry_run=False)
        bridge.reply.side_effect = lambda _, msg: finished.set() if '运行结束' in msg else None
        try:
            bridge.accept(event())
            self.assertTrue(entered.wait(2))
            bridge.accept(event('更新技能图标', message_id=2))
            bridge.accept(event('更新进度', message_id=3))
            bridge.reply.assert_any_call('200', '已有更新任务正在运行，请稍后再试。')
            bridge.reply.assert_any_call('200', '更新状态图标正在运行。')
        finally:
            release.set()
        self.assertTrue(finished.wait(2))
        bridge.run.assert_called_once_with(('image', 'status'))
        self.assertIsNone(bridge.running)

    def test_timeout_and_nonzero_exit_release_lock_without_raw_logs(self):
        for run, expected in [
            (Mock(side_effect=subprocess.TimeoutExpired('fake', 1)), '超时停止'),
            (Mock(return_value=1), '未正常完成'),
        ]:
            with self.subTest(expected=expected):
                bridge = self.bridge(run, dry_run=False)
                bridge.execute('200', '更新技能图标')
                self.assertIn(expected, bridge.latest['200'])
                self.assertIsNone(bridge.running)
                run.assert_called_once_with(('image', 'skill'))

    def test_signature_handles_invalid_signatures_and_exact_body(self):
        body = b'{}'
        secret = 'example'
        signature = 'sha1=' + hmac.new(secret.encode(), body, hashlib.sha1).hexdigest()
        self.assertTrue(signature_ok(body, signature, secret))
        self.assertFalse(signature_ok(body + b' ', signature, secret))
        self.assertFalse(signature_ok(body, '坏签名', secret))

    def test_http_rejects_missing_signature_then_accepts_signed_event(self):
        bridge = self.bridge()
        secret = 'example'
        server = HTTPServer(('127.0.0.1', 0), handler_for(bridge, secret))
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        body = json.dumps(event()).encode()
        digest = hmac.new(secret.encode(), body, hashlib.sha1).hexdigest()

        def send(headers):
            conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
            try:
                conn.request('POST', '/onebot/event', body=body, headers=headers)
                response = conn.getresponse()
                response.read()
                return response.status
            finally:
                conn.close()

        self.assertEqual(send({}), 403)
        bridge.reply.assert_not_called()
        self.assertEqual(send({'X-Signature': 'sha1=' + digest}), 204)
        self.assertEqual(send({'X-Signature': 'sha1=' + digest}), 204)
        bridge.reply.assert_called_once()
        bridge.run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
