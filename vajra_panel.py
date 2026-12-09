"""Small private web control panel for local VajraGo image jobs."""

import argparse
import base64
import binascii
import hmac
import html
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

SCRIPT = Path(__file__).resolve()
TEMPLATE = SCRIPT.with_name('vajra_panel.html').read_text(encoding='utf-8')
JOBS = {'status': '状态 / Buff 图标', 'skill': '技能图标'}
LABELS = {
    'idle': '就绪', 'running': '正在更新', 'dry-run': '试运行通过',
    'done': '任务已结束', 'failed': '执行失败', 'interrupted': '服务重启，任务中断',
    'timeout': '任务超时',
}
LOG = logging.getLogger(__name__)


def stamp():
    return datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')


class Panel:
    def __init__(self, password, directory, dry_run, run):
        if len(password) < 32 or not password.isascii() or ':' in password:
            raise ValueError('需要至少 32 个 ASCII 字符的随机密码')
        self.password = password
        self.csrf = secrets.token_urlsafe(32)
        self.path = directory / 'panel-state.json'
        self.dry_run = dry_run
        self.run = run
        self.lock = threading.Lock()
        self.state = {'phase': 'idle', 'task': '', 'time': ''}
        if self.path.exists():
            self.state = json.loads(self.path.read_text(encoding='utf-8'))
            if self.state['phase'] == 'running':
                self.save('interrupted', self.state['task'])

    def save(self, phase, task):
        state = {'phase': phase, 'task': task, 'time': stamp()}
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
        temporary.replace(self.path)
        self.state = state

    def start(self, task):
        with self.lock:
            if self.state['phase'] == 'running':
                return 'busy'
            if self.dry_run:
                self.save('dry-run', task)
                return 'accepted'
            self.save('running', task)
            threading.Thread(target=self.execute, args=(task,), daemon=True).start()
            return 'accepted'

    def execute(self, task):
        try:
            phase = 'done' if self.run(task) == 0 else 'failed'
        except subprocess.TimeoutExpired:
            phase = 'timeout'
        except Exception:
            LOG.exception('Image task failed')
            phase = 'failed'
        with self.lock:
            self.save(phase, task)

    def authenticated(self, header):
        if not header.startswith('Basic ') or len(header) > 1024:
            return False
        try:
            sent = base64.b64decode(header[6:], validate=True)
        except (ValueError, binascii.Error):
            return False
        return hmac.compare_digest(sent, ('operator:' + self.password).encode())

    def page(self, notice):
        with self.lock:
            state = self.state.copy()
        running = state['phase'] == 'running'
        detail = JOBS.get(state['task'], '尚未启动任务')
        if state['time']:
            detail += ' · ' + state['time'] + '（上海时间）'
        if state['phase'] == 'done':
            detail += '。退出码为 0，下载细节以服务器日志为准。'
        values = {
            '__REFRESH__': '<meta http-equiv="refresh" content="5">' if running else '',
            '__MODE__': '试运行' if self.dry_run else '实际下载',
            '__DESCRIPTION__': '点击只验证流程，不下载图标。' if self.dry_run else '下载到服务器，不会发布到 Wiki。',
            '__PHASE__': LABELS.get(state['phase'], '未知'),
            '__DETAIL__': detail,
            '__NOTICE__': '已有任务在更新，请等它完成。' if notice == 'busy' else '',
            '__CSRF__': self.csrf,
            '__DISABLED__': 'disabled' if running else '',
        }
        document = TEMPLATE
        for key, value in values.items():
            document = document.replace(key, value if key == '__REFRESH__' else html.escape(value))
        return document.encode('utf-8')


def handler_for(panel):
    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def respond(self, code, body=b'', headers=None):
            self.send_response(code)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy',
                             "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def check_login(self):
            if panel.authenticated(self.headers.get('Authorization', '')):
                return True
            self.respond(401, '请用操作员账号登录。'.encode(),
                         {'WWW-Authenticate': 'Basic realm="VajraGo"'})
            return False

        def do_GET(self):
            if not self.check_login():
                return
            url = urlsplit(self.path)
            if url.path != '/':
                self.respond(404)
                return
            notice = 'busy' if url.query == 'notice=busy' else ''
            self.respond(200, panel.page(notice))

        def do_POST(self):
            if not self.check_login():
                return
            if self.path != '/jobs':
                self.respond(404)
                return
            try:
                size = int(self.headers.get('Content-Length', 0))
            except ValueError:
                size = 0
            if not 0 < size <= 1024 or self.headers.get_content_type() != 'application/x-www-form-urlencoded':
                self.respond(400)
                return
            try:
                form = parse_qs(self.rfile.read(size).decode(), max_num_fields=2, strict_parsing=True)
            except (ValueError, TimeoutError):
                self.respond(400)
                return
            if set(form) != {'task', 'csrf'} or any(len(values) != 1 for values in form.values()):
                self.respond(400)
                return
            if not hmac.compare_digest(form['csrf'][0].encode(), panel.csrf.encode()):
                self.respond(403)
                return
            task = form['task'][0]
            if task not in JOBS:
                self.respond(400)
                return
            result = panel.start(task)
            location = '/?notice=busy' if result == 'busy' else '/'
            self.respond(303, headers={'Location': location})

        def log_message(self, *_args):
            pass

    return Handler


def run_image(task):
    from config import GBF_CDN_URL
    from module_gbf.image.skill import skill
    from module_gbf.image.status import status
    from module_huiji.config_loader import config_loader

    cfg = config_loader('config.ini')
    if cfg is None:
        return 1
    cfg['base_url'] = f'{GBF_CDN_URL}/assets/img/sp/'
    return 0 if {'skill': skill, 'status': status}[task](cfg) is not False else 1


def main():
    parser = argparse.ArgumentParser(description='VajraGo private update panel')
    parser.add_argument('--run-image', choices=tuple(JOBS), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.run_image:
        return run_image(args.run_image)

    logging.basicConfig(level=logging.INFO)
    directory = Path(os.environ.get('VAJRA_WORKDIR', '.')).resolve()
    dry_run = os.environ.get('PANEL_DRY_RUN', '1')
    if dry_run not in ('0', '1'):
        parser.error('PANEL_DRY_RUN 必须为 0 或 1')
    if dry_run == '0' and not (directory / 'config.ini').is_file():
        parser.error('正式运行需要工作目录下的 config.ini')
    password_file = os.environ.get('PANEL_PASSWORD_FILE', '')
    if not password_file:
        parser.error('需要设置 PANEL_PASSWORD_FILE')
    password = Path(password_file).read_text(encoding='ascii').strip()

    def run(task):
        env = {key: value for key, value in os.environ.items() if not key.startswith('PANEL_')}
        return subprocess.run([sys.executable, '-u', str(SCRIPT), '--run-image', task],
                              cwd=directory, env=env, stdin=subprocess.DEVNULL, timeout=3600).returncode

    panel = Panel(password, directory, dry_run == '1', run)
    address = os.environ.get('PANEL_BIND', '127.0.0.1')
    port = int(os.environ.get('PANEL_PORT', '8092'))
    with HTTPServer((address, port), handler_for(panel)) as service:
        LOG.info('Update panel listening on %s:%s (dry run: %s)', address, port, panel.dry_run)
        service.serve_forever()


if __name__ == '__main__':
    raise SystemExit(main())
