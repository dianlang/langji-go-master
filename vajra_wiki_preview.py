"""Generate local review records, then publish exactly one reviewed change."""
import hashlib
import json
import mimetypes
import secrets
from pathlib import Path
from unittest.mock import patch

from module_huiji.api_access import (AUTH_MESSAGE, GBF_API, WikiAccessError,
                                     api_headers, api_json, assert_api_access)

API = GBF_API
PREVIEW = 'panel-wiki-preview.json'
MAX_IMAGE = 8 * 1024 * 1024
MAX_TEXT = 2 * 1024 * 1024
MAX_PREVIEW = 16 * 1024 * 1024
IMAGE_TYPES = {'.png', '.jpg', '.jpeg', '.gif', '.webp'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_preview(directory):
    path = directory / PREVIEW
    if not path.is_file():
        return {'entries': []}
    with path.open('rb') as stream:
        data = stream.read(MAX_PREVIEW + 1)
    if len(data) > MAX_PREVIEW:
        raise ValueError('预览过大，无法读取')
    return json.loads(data)


def save_preview(directory, preview):
    data = json.dumps(preview, ensure_ascii=False).encode()
    if len(data) > MAX_PREVIEW:
        raise ValueError('预览过大，请改用单个分类')
    temp = directory / (PREVIEW + '.tmp')
    temp.write_bytes(data)
    temp.replace(directory / PREVIEW)


class WikiAPI:
    def __init__(self, session=None):
        if session is None:
            from requests import Session
            session = Session()
        self.session = session

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.session.close()

    def call(self, method, payload, files=None):
        args = {'params' if method == 'GET' else 'data': {
            'format': 'json', 'formatversion': 2, **payload}}
        if files:
            args['files'] = files
        response = self.session.request(method, API, timeout=20, allow_redirects=False,
                                        headers=api_headers(API), **args)
        assert_api_access(response)
        response.raise_for_status()
        result = api_json(response)
        if result.get('error') or result.get('errors'):
            raise ValueError('Wiki 拒绝请求，请检查权限、版本或网络')
        return result

    def check_access(self):
        result = self.call('GET', {'action': 'query', 'meta': 'siteinfo', 'siprop': 'general'})
        if not result.get('query', {}).get('general'):
            raise WikiAccessError(AUTH_MESSAGE)

    def page(self, title):
        if not title or any(c in title for c in '|\r\n\x00'):
            raise ValueError('无效的 Wiki 标题')
        pages = self.call('GET', {
            'action': 'query', 'prop': 'revisions', 'rvprop': 'ids|timestamp|content',
            'rvslots': 'main', 'titles': title,
        })['query']['pages']
        page, = pages
        if page.get('missing'):
            return None, '', ''
        rev = page['revisions'][0]
        return rev['revid'], rev['timestamp'], rev['slots']['main']['content']

    def login(self, username, password):
        token = self.call('GET', {'action': 'query', 'meta': 'tokens',
                                  'type': 'login'})['query']['tokens']['logintoken']
        status = self.call('POST', {
            'action': 'clientlogin', 'username': username, 'password': password,
            'logintoken': token, 'loginreturnurl': 'https://www.huijiwiki.com/',
        })['clientlogin']['status']
        if status != 'PASS':
            raise ValueError('Wiki 登录未通过')

    def publish(self, entry, directory):
        base = None
        if entry['kind'] == 'page':
            base = self.page(entry['title'])
            if base[0] != entry['revision'] or base[2] != entry['before']:
                raise ValueError('线上页面已变化，请重新生成预览')
        token = self.call('GET', {'action': 'query', 'meta': 'tokens'})['query']['tokens']['csrftoken']
        if token == '+\\':
            raise ValueError('没有可用的 Wiki 编辑令牌')
        if entry['kind'] == 'page':
            guard = {'createonly': 1} if base[0] is None else {
                'nocreate': 1, 'baserevid': base[0], 'basetimestamp': base[1]}
            result = self.call('POST', {
                'action': 'edit', 'title': entry['title'], 'text': entry['after'],
                'token': token, 'summary': 'VajraGo：已审核的变更', 'md5': hashlib.md5(entry['after'].encode()).hexdigest(),
                **guard,
            })['edit']
            if result.get('result') != 'Success':
                raise ValueError('Wiki 未确认编辑成功')
        elif entry['kind'] == 'image':
            title = entry['title']
            pages = self.call('GET', {'action': 'query', 'prop': 'imageinfo',
                                      'titles': f'File:{title}'})['query']['pages']
            if len(pages) != 1 or pages[0].get('invalid') or not pages[0].get('missing'):
                raise ValueError('线上文件已存在或名称无效，不会覆盖')
            payload = image_bytes(directory, entry)
            # Do not suppress upload warnings or overwrite an existing file.
            result = self.call('POST', {
                'action': 'upload', 'filename': entry['title'], 'token': token,
                'comment': 'VajraGo：已审核的图片',
            }, {'file': (entry['title'], payload, mimetypes.guess_type(entry['title'])[0])})['upload']
            if result.get('result') != 'Success' or result.get('warnings'):
                raise ValueError('Wiki 未确认上传；文件可能已存在')
        else:
            raise ValueError('无效的预览类型')


def image_bytes(directory, entry):
    root = directory / 'IMAGE' / 'new'
    name = entry['title']
    path = root / name
    if (Path(name).name != name or any(c in name for c in '\\|\r\n\x00')
            or path.suffix.lower() not in IMAGE_TYPES
            or not path.is_file() or path.is_symlink()
            or root.resolve() != root.absolute()):
        raise ValueError('只允许审核 IMAGE/new 中的普通图片')
    with path.open('rb') as stream:
        payload = stream.read(MAX_IMAGE + 1)
    kind = path.suffix.lower()
    signatures = {'.png': b'\x89PNG\r\n\x1a\n', '.jpg': b'\xff\xd8\xff',
                  '.jpeg': b'\xff\xd8\xff', '.gif': b'GIF8', '.webp': b'RIFF'}
    if (len(payload) > MAX_IMAGE or not payload.startswith(signatures[kind])
            or (kind == '.webp' and payload[8:12] != b'WEBP')
            or ('sha256' in entry and digest(payload) != entry['sha256'])):
        raise ValueError('图片过大或已变化，请重新生成预览')
    return payload


def stage(task, generate=None, *, directory=None, wiki=None):
    directory = (directory or Path.cwd()).resolve()
    batch = secrets.token_hex(16)
    if task == 'upload':
        entries = []
        for path in sorted((directory / 'IMAGE' / 'new').glob('*')):
            if len(entries) >= 100:
                break
            if path.suffix.lower() not in IMAGE_TYPES:
                continue
            entry = {'kind': 'image', 'title': path.name}
            try:
                payload = image_bytes(directory, entry)
            except ValueError:
                continue
            entry.update(sha256=digest(payload), size=len(payload))
            entries.append(entry)
    else:
        from module_huiji.huijiWiki import HuijiWiki, WikiPoster
        if wiki is None:
            wiki = WikiAPI()
            try:
                return stage(task, generate, directory=directory, wiki=wiki)
            finally:
                wiki.session.close()
        wiki.check_access()
        entries_by_title = {}
        blocked = []
        access_failed = []
        capture_bytes = 0
        real_call = WikiPoster._call

        def readonly_call(this, args, *extra, **kwargs):
            action = args.get('params', {}).get('action')
            if isinstance(action, tuple):
                action = action[1]
            if action not in ('query', 'parse', 'expandtemplates'):
                blocked.append(str(action))
                raise ValueError('预览禁止向 Wiki 发出写入请求')
            result = real_call(this, args, *extra, **kwargs)
            if getattr(this, 'api_access_error', False):
                access_failed.append(True)
            return result

        def capture(_this, title, text, *_args, **_kwargs):
            nonlocal capture_bytes
            title, text = str(title), str(text)
            text_size = len(text.encode())
            previous = entries_by_title.get(title)
            capture_bytes += text_size
            if (len(entries_by_title) >= 100 and previous is None
                    or text_size > MAX_TEXT or capture_bytes > MAX_PREVIEW // 2):
                raise ValueError('候选页面过多或过大，请改用单个分类')
            if previous is not None:
                # Never silently discard competing candidates for the same page.
                if previous != text:
                    raise ValueError('有两份不同内容指向同一页面，请分开生成')
                return
            entries_by_title[title] = text

        def forbidden(*_args, **_kwargs):
            blocked.append('unsupported writer')
            raise ValueError('预览不允许这个写入操作')

        with (patch.object(WikiPoster, '_call', readonly_call),
              patch.object(HuijiWiki, 'login', return_value=True),
              patch.object(HuijiWiki, 'get_edit_token', return_value=True),
              patch.object(HuijiWiki, 'edit', capture),
              patch.object(HuijiWiki, 'edit_tonly', forbidden),
              patch.object(HuijiWiki, 'upload_image', forbidden),
              patch.object(HuijiWiki, 'upload_image_by_path', forbidden)):
            generate()
        if access_failed:
            raise WikiAccessError(AUTH_MESSAGE)
        if blocked:
            raise ValueError('预览包含未经支持的写入操作，未生成可发布结果')
        entries = []
        for title, text in entries_by_title.items():
            revision, _, previous = wiki.page(title)
            if len(previous.encode()) > MAX_TEXT:
                raise ValueError('线上页面过大，无法预览')
            if previous != text:
                entries.append({'kind': 'page', 'title': title, 'revision': revision,
                                'before': previous, 'after': text})
    for number, entry in enumerate(entries):
        entry['id'] = f'{batch}-{number}'
    save_preview(directory, {'task': task, 'entries': entries})
