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
from urllib.parse import parse_qs, urlencode, urlsplit
import difflib
import mimetypes
import re

from module_huiji.api_access import AUTH_EXIT, AUTH_MESSAGE, WikiAccessError
from vajra_jobs import DATA, IMAGES, JOBS, PREVIEWS
from vajra_wiki_preview import image_bytes, read_preview, save_preview

SCRIPT = Path(__file__).resolve()
TEMPLATE = SCRIPT.with_name('vajra_panel.html').read_text(encoding='utf-8')
LABELS = {
    'idle': '就绪', 'running': '正在更新', 'dry-run': '试运行通过',
    'done': '任务已结束', 'failed': '执行失败', 'interrupted': '服务重启，任务中断',
    'timeout': '任务超时', 'wiki-access': 'Wiki API 授权或访问失败',
    'published': 'Wiki 已确认发布',
}
LOG = logging.getLogger(__name__)


def stamp():
    return datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')


class Panel:
    def __init__(self, password, directory, dry_run, run, *, demo=False, publish=None):
        minimum = 6 if demo else 12
        if len(password) < minimum or not password.isascii() or ':' in password:
            raise ValueError(f'需要至少 {minimum} 个 ASCII 字符的密码')
        self.directory = directory
        self.demo = demo
        self.publish = None if demo or dry_run else publish
        self.password = password
        self.csrf = secrets.token_urlsafe(32)
        self.path = directory / 'panel-state.json'
        self.dry_run = dry_run or demo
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
                if self.demo and JOBS[task].group == PREVIEWS:
                    save_preview(self.directory, {'task': task, 'entries': [{
                        'id': secrets.token_hex(16) + '-0', 'kind': 'page',
                        'title': '演示：' + JOBS[task].label, 'before': '这里是原始示例。\n',
                        'after': '这里是更新后的示例。\n', 'revision': None,
                    }]})
                self.save('dry-run', task)
                return 'accepted'
            self.save('running', task)
            threading.Thread(target=self.execute, args=(task,), daemon=True).start()
            return 'accepted'

    def execute(self, task):
        try:
            result = self.run(task)
            phase = {0: 'done', AUTH_EXIT: 'wiki-access'}.get(result, 'failed')
        except subprocess.TimeoutExpired:
            phase = 'timeout'
        except Exception:
            LOG.error('Job failed: %s', task)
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

    def entry(self, key):
        if not re.fullmatch(r'[0-9a-f]{32}-[0-9]{1,3}', key):
            return None
        return next((item for item in read_preview(self.directory)['entries']
                     if item['id'] == key), None)

    def confirm(self, key):
        with self.lock:
            if self.state['phase'] == 'running':
                return 'busy'
            entry = self.entry(key)
            if not self.publish or not entry or entry.get('published'):
                return 'blocked'
            self.save('running', 'publish')
            threading.Thread(target=self.send_entry, args=(entry,), daemon=True).start()
            return 'accepted'

    def send_entry(self, entry):
        outcome = 'failed'
        try:
            self.publish(entry)
            preview = read_preview(self.directory)
            for item in preview['entries']:
                if item['id'] == entry['id']:
                    item['published'] = True
            save_preview(self.directory, preview)
            outcome = 'published'
        except WikiAccessError:
            outcome = 'wiki-access'
            LOG.error(AUTH_MESSAGE)
        except Exception:
            LOG.error('Wiki publish failed or was not confirmed')
        finally:
            with self.lock:
                self.save(outcome, 'publish')

    def render(self, raw, *, refresh=False):
        stamp_meta = '<meta http-equiv="refresh" content="5">' if refresh else ''
        return TEMPLATE.replace('__REFRESH__', stamp_meta).replace('__CONTENT__', raw).encode('utf-8')

    def page(self, notice):
        escape = html.escape
        with self.lock:
            state = self.state.copy()
        running = state['phase'] == 'running'
        job = JOBS.get(state['task'])
        detail = job.label if job else ('发布单条已审核的变更' if state['task'] == 'publish' else '尚未启动任务')
        if state['time']:
            detail += ' · ' + state['time'] + '（北京时间）'
        flags = ' disabled' if running else ''
        mode = ('演示模式 · 不联网、不下载、不发布' if self.demo else
                '试运行 · 不执行任务' if self.dry_run else '实际执行 · 下载和预览不会发布到 Wiki')
        sections = [f'<p class="mode">{escape(mode)}</p>']
        for group in (IMAGES, DATA, PREVIEWS):
            buttons = []
            for key, job in JOBS.items():
                if job.group != group:
                    continue
                requires = (['游戏会话'] if job.game else []) + (['服务器配置'] if job.fields else [])
                hint = f'<small>{escape(" / ".join(requires))}</small>' if requires else ''
                buttons.append(f'<button name="task" value="{key}"{flags}>{escape(job.label)}{hint}</button>')
            sections.append(f'<section><h2>{group}</h2><form method="post" action="/jobs">'
                            f'<input type="hidden" name="csrf" value="{escape(self.csrf)}">'
                            + ''.join(buttons) + '</form></section>')
        alerts = {'busy': '已有任务在更新，请等它完成。',
                  'blocked': '没有可发布的预览，或此模式禁止发布。'}
        if state['phase'] == 'failed':
            detail += '。检查该任务需要的配置、游戏会话或服务器日志。'
        elif state['phase'] == 'wiki-access':
            detail += '。' + AUTH_MESSAGE
        body = f'<section><h2>最近一次任务</h2><strong role="status">{LABELS.get(state["phase"], "未知")}</strong>'
        body += f'<p>{escape(detail)}</p><p class="notice">{alerts.get(notice, "")}</p><a class="refresh" href="/">刷新进度</a></section>'
        preview = read_preview(self.directory)
        if preview.get('task'):
            body += '<section><h2>最近一次 Wiki 预览</h2><ul>'
            for entry in preview['entries']:
                body += (f'<li><a href="/review?{urlencode({"id": entry["id"]})}">{escape(entry["title"])}</a>'
                         + (' · 已发布' if entry.get('published') else '') + '</li>')
            body += '</ul>' + ('' if preview['entries'] else '<p>没有需复核的变更。</p>') + '</section>'
        return self.render(body + ''.join(sections), refresh=running)

    def review(self, entry):
        escape = html.escape
        body = '<p><a href="/">返回更新台</a></p><section><h2>' + escape(entry['title']) + '</h2>'
        if entry['kind'] == 'image':
            body += f'<img src="/preview-image?{urlencode({"id": entry["id"]})}" alt="待审核图片">'
            body += f'<p>{entry["size"]:,} 字节</p>'
        else:
            old, new = entry['before'], entry['after']
            if len(old) + len(new) < 128000:
                diff = '\n'.join(difflib.unified_diff(old.splitlines(), new.splitlines(), '线上', '候选', lineterm=''))
                body += '<h3>改动对比</h3><pre>' + escape(diff or '仅空白或换行有变化，请看完整内容。') + '</pre>'
            body += ('<details><summary>完整线上内容</summary><pre>' + escape(old) + '</pre></details>'
                     '<details><summary>完整候选内容</summary><pre>' + escape(new) + '</pre></details>')
        if entry.get('published'):
            body += '<p>已发布。</p>'
        elif self.publish and self.state['phase'] != 'running':
            body += (f'<form method="post" action="/publish"><input type="hidden" name="csrf" value="{escape(self.csrf)}">'
                     f'<button name="id" value="{entry["id"]}">确认发布这 1 项到 Wiki</button></form>')
        else:
            body += '<p>当前不能发布，不会写入 Wiki。</p>'
        return self.render(body + '</section>')



def handler_for(panel):
    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def respond(self, code, body=b'', headers=None, content_type='text/html; charset=utf-8'):
            self.send_response(code)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy',
                             "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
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
            if url.path == '/':
                self.respond(200, panel.page(url.query.removeprefix('notice=')))
                return
            if url.path in ('/review', '/preview-image'):
                key = parse_qs(url.query).get('id', [''])[0]
                entry = panel.entry(key)
                if entry:
                    if url.path == '/review':
                        self.respond(200, panel.review(entry))
                        return
                    if entry['kind'] == 'image':
                        try:
                            data = image_bytes(panel.directory, entry)
                        except (OSError, ValueError):
                            self.respond(409)
                            return
                        self.respond(200, data, content_type=mimetypes.guess_type(entry['title'])[0])
                        return
            self.respond(404)

        def do_POST(self):
            if not self.check_login():
                return
            if self.path not in ('/jobs', '/publish'):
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
            field = 'task' if self.path == '/jobs' else 'id'
            if set(form) != {field, 'csrf'} or any(len(values) != 1 for values in form.values()):
                self.respond(400)
                return
            if not hmac.compare_digest(form['csrf'][0].encode(), panel.csrf.encode()):
                self.respond(403)
                return
            key = form[field][0]
            if field == 'task' and key not in JOBS:
                self.respond(400)
                return
            result = panel.start(key) if field == 'task' else panel.confirm(key)
            if result == 'blocked':
                self.respond(403)
                return
            location = '/?notice=busy' if result == 'busy' else '/'
            self.respond(303, headers={'Location': location})

        def log_message(self, *_args):
            pass

    return Handler


def run_job(task):
    from vajra_jobs import dispatch
    try:
        return dispatch(task)
    except WikiAccessError:
        LOG.error(AUTH_MESSAGE)
        return AUTH_EXIT
    except Exception as exc:
        # Do not echo arbitrary exceptions: upstream clients may contain cookie-bearing URLs.
        LOG.error('Task failed: %s (%s)', task, type(exc).__name__)
        return 1


def main():
    parser = argparse.ArgumentParser(description='VajraGo private update panel')
    parser.add_argument('--run-job', '--run-image', choices=tuple(JOBS), help=argparse.SUPPRESS)
    parser.add_argument('--check-wiki', action='store_true', help='只读检查灰机 Wiki API，不登录、不写入')
    args = parser.parse_args()
    if args.check_wiki:
        if args.run_job or os.environ.get('PANEL_DEMO') == '1':
            parser.error('请单独运行 --check-wiki，演示模式不能访问 Wiki')
        from vajra_wiki_preview import WikiAPI
        with WikiAPI() as wiki:
            try:
                wiki.check_access()
                revision, _, _ = wiki.page('首页')
                if not revision:
                    raise ValueError('Wiki 首页未返回修订号')
            except WikiAccessError:
                print(AUTH_MESSAGE, file=sys.stderr)
                return AUTH_EXIT
            except Exception:
                print('Wiki API 检查失败：未能读取首页修订。', file=sys.stderr)
                return 1
            print(f'Wiki API 只读检查通过（首页修订 {revision}）。')
        return 0
    if args.run_job:
        if os.environ.get('PANEL_DEMO') == '1':
            parser.error('演示实例不运行后台任务')
        return run_job(args.run_job)

    logging.basicConfig(level=logging.INFO)
    directory = Path(os.environ.get('VAJRA_WORKDIR', '.')).resolve()
    demo = os.environ.get('PANEL_DEMO') == '1'
    dry_run = '1' if demo else os.environ.get('PANEL_DRY_RUN', '1')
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
        return subprocess.run([sys.executable, '-u', str(SCRIPT), '--run-job', task],
                              cwd=directory, env=env, stdin=subprocess.DEVNULL, timeout=3600).returncode

    publish = None
    if not demo and dry_run == '0' and os.environ.get('PANEL_ALLOW_WIKI_WRITE') == '1':
        from vajra_wiki_preview import WikiAPI
        wiki_secret = Path(os.environ['PANEL_WIKI_SECRET'])

        def publish(entry):
            credentials = json.loads(wiki_secret.read_text(encoding='utf-8'))
            wiki = WikiAPI()
            try:
                wiki.login(credentials['username'], credentials['password'])
                wiki.publish(entry, directory)
            finally:
                wiki.session.close()

    panel = Panel(password, directory, dry_run == '1', run, demo=demo, publish=publish)
    address = os.environ.get('PANEL_BIND', '127.0.0.1')
    if demo and address != '127.0.0.1':
        parser.error('演示实例只允许绑定本机环回地址')
    port = int(os.environ.get('PANEL_PORT', '8092'))
    with HTTPServer((address, port), handler_for(panel)) as service:
        LOG.info('Update panel listening on %s:%s (dry run: %s)', address, port, panel.dry_run)
        service.serve_forever()


if __name__ == '__main__':
    raise SystemExit(main())
