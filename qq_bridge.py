"""Internal NapCat HTTP event adapter. Never expose this port to the internet."""

import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.request import Request, urlopen

LOG = logging.getLogger(__name__)
SCRIPT = Path(__file__).resolve().with_name('vajra_go.py')
JOBS = {
    '更新状态图标': ('image', 'status'),
    '更新技能图标': ('image', 'skill'),
}
COMMANDS = frozenset(JOBS) | {'更新进度', '更新帮助'}


def match_command(event, bot, groups, users, now):
    if not isinstance(event, dict) or event.get('post_type') != 'message':
        return None
    if event.get('message_type') != 'group' or event.get('anonymous'):
        return None
    if str(event.get('self_id')) != bot or str(event.get('user_id')) == bot:
        return None
    group, user = str(event.get('group_id')), str(event.get('user_id'))
    when, message_id = event.get('time'), event.get('message_id')
    if (group not in groups or user not in users or type(when) is not int
            or type(message_id) is not int or abs(now - when) > 120):
        return None
    segments = event.get('message')
    if not isinstance(segments, list):
        return None
    parts, mentioned = [], False
    for segment in segments:
        if not isinstance(segment, dict) or not isinstance(segment.get('data'), dict):
            return None
        kind, data = segment.get('type'), segment['data']
        if kind == 'at' and str(data.get('qq')) == bot and not mentioned:
            mentioned = True
        elif kind == 'text' and isinstance(data.get('text'), str):
            parts.append(data['text'])
        else:
            return None
    command = ''.join(parts).strip()
    if not mentioned or command not in COMMANDS:
        return None
    return group, message_id, command


def signature_ok(body, supplied, secret):
    digest = hmac.new(secret.encode(), body, hashlib.sha1).hexdigest()
    return hmac.compare_digest(supplied.encode('utf-8'), ('sha1=' + digest).encode())


class Bridge:
    def __init__(self, bot, groups, users, reply, run, dry_run=True):
        self.bot, self.groups, self.users = bot, groups, users
        self.reply, self.run, self.dry_run = reply, run, dry_run
        self.lock = threading.Lock()
        self.seen = {}
        self.running = None
        self.latest = {}

    def accept(self, event):
        now = int(time.time())
        matched = match_command(event, self.bot, self.groups, self.users, now)
        if matched is None:
            return
        group, message_id, command = matched
        with self.lock:
            self.seen = {k: end for k, end in self.seen.items() if end > now}
            key = group, message_id
            if key in self.seen or len(self.seen) >= 4096:
                return
            self.seen[key] = now + 240
            if command == '更新帮助':
                message = '可用指令：更新状态图标、更新技能图标、更新进度。'
            elif command == '更新进度':
                if self.running and self.running[0] == group:
                    message = self.running[1] + '正在运行。'
                else:
                    message = self.latest.get(group, '本群暂无更新记录。')
            elif self.dry_run:
                message = f'试运行：已识别「{command}」，没有执行下载。'
            elif self.running:
                message = '已有更新任务正在运行，请稍后再试。'
            else:
                self.running = group, command
                threading.Thread(target=self.execute, args=(group, command), daemon=True).start()
                return
        self.reply(group, message)

    def execute(self, group, command):
        try:
            self.reply(group, f'开始{command}。')
            code = self.run(JOBS[command])
            if code == 0:
                message = f'{command}运行结束，具体下载结果请看服务器日志。'
            else:
                message = f'{command}未正常完成，请查看服务器日志。'
        except subprocess.TimeoutExpired:
            message = f'{command}超时停止，请查看服务器日志。'
        except Exception:
            LOG.exception('Update failed')
            message = f'{command}执行失败，请查看服务器日志。'
        with self.lock:
            self.latest[group] = message
            self.running = None
        self.reply(group, message)


def handler_for(bridge, secret):
    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def do_POST(self):
            if self.path != '/onebot/event':
                self.respond(404)
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                length = 0
            if not 0 < length <= 65536:
                self.respond(400)
                return
            try:
                body = self.rfile.read(length)
            except TimeoutError:
                self.respond(408)
                return
            if not signature_ok(body, self.headers.get('X-Signature', ''), secret):
                self.respond(403)
                return
            try:
                event = json.loads(body)
            except (ValueError, RecursionError):
                self.respond(400)
                return
            self.respond(204)
            bridge.accept(event)

        def respond(self, code):
            self.send_response(code)
            self.end_headers()

        def log_message(self, *_args):
            pass

    return Handler


def main():
    logging.basicConfig(level=logging.INFO)
    bot = os.environ['QQ_BOT_ID']
    groups = set(os.environ['QQ_GROUPS'].split(','))
    users = set(os.environ['QQ_OPERATORS'].split(','))
    secret = os.environ['QQ_REPORT_TOKEN']
    api_token = os.environ['QQ_API_TOKEN']
    api_url = os.environ['QQ_API_URL'].rstrip('/')
    dry_run = os.getenv('QQ_DRY_RUN', '1')
    workdir = Path(os.getenv('VAJRA_WORKDIR', '.')).resolve()
    if (not all(s.isascii() and s.isdecimal() for s in {bot} | groups | users)
            or min(len(secret), len(api_token)) < 24 or secret == api_token
            or not api_url.startswith('http://') or dry_run not in ('0', '1')):
        raise SystemExit('请检查 QQ 白名单、内网地址和两个不同的长 Token')
    if dry_run == '0' and not (workdir / 'config.ini').is_file():
        raise SystemExit('正式运行需要工作目录下的 config.ini')

    def reply(group, message):
        data = json.dumps({'group_id': int(group), 'message': message}).encode()
        request = Request(api_url + '/send_group_msg', data=data,
                          headers={'Content-Type': 'application/json',
                                   'Authorization': 'Bearer ' + api_token})
        try:
            with urlopen(request, timeout=5) as response:
                result = json.load(response)
            if not isinstance(result, dict) or result.get('retcode') != 0:
                LOG.warning('NapCat did not accept the reply')
        except (OSError, ValueError):
            LOG.warning('Failed to send a reply to NapCat')

    def run(args):
        env = {key: value for key, value in os.environ.items() if not key.startswith('QQ_')}
        return subprocess.run([sys.executable, '-u', str(SCRIPT), *args], cwd=workdir,
                              stdin=subprocess.DEVNULL, env=env, timeout=3600).returncode

    bridge = Bridge(bot, groups, users, reply, run, dry_run == '1')
    address = os.getenv('QQ_LISTEN', '127.0.0.1')
    with HTTPServer((address, 8091), handler_for(bridge, secret)) as server:
        LOG.info('Listening for NapCat events (dry run: %s)', bridge.dry_run)
        server.serve_forever()


if __name__ == '__main__':
    main()
