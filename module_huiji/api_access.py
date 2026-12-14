"""Load the DragonPit API key only for the GBF Wiki action API."""
import os
from pathlib import Path

GBF_API = 'https://gbf.huijiwiki.com/api.php'
AUTH_HEADER = 'X-Authkey'
AUTH_EXIT = 3
AUTH_MESSAGE = '灰机 Wiki API 未授权或被拦截，请检查服务端 API 授权 Key 和访问权限。'


class WikiAccessError(ValueError):
    """An access error with a deliberately fixed, secret-free message."""


def api_headers(url, original=None):
    headers = dict(original or {})
    if url != GBF_API:
        return headers
    key_file = os.environ.get('HUIJI_AUTH_KEY_FILE')
    try:
        if key_file:
            with Path(key_file).open(encoding='ascii') as stream:
                value = stream.read(1026)
            if len(value) >= 1026:
                raise WikiAccessError(AUTH_MESSAGE)
            key = value.rstrip('\r\n')
        else:
            key = os.environ.get('HUIJI_AUTH_KEY', '')
    except (OSError, UnicodeError):
        raise WikiAccessError(AUTH_MESSAGE) from None
    if not key:
        if key_file:
            raise WikiAccessError(AUTH_MESSAGE)
        return headers
    if len(key) > 1024 or any(not 33 <= ord(c) <= 126 for c in key):
        raise WikiAccessError(AUTH_MESSAGE)
    headers[AUTH_HEADER] = key
    return headers


def assert_api_access(response):
    # requests.raise_for_status() does not report a 3xx as an error.
    if response.status_code in (401, 403) or 300 <= response.status_code < 400:
        raise WikiAccessError(AUTH_MESSAGE)


def api_json(response):
    assert_api_access(response)
    try:
        result = response.json()
    except (ValueError, UnicodeError):
        raise WikiAccessError(AUTH_MESSAGE) from None
    if not isinstance(result, dict):
        raise WikiAccessError(AUTH_MESSAGE)
    return result
