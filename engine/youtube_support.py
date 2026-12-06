from io import StringIO
from pathlib import Path
from urllib.parse import urlsplit

COOKIE_LIMIT = 2 * 1024 * 1024
COOKIE_DOMAINS = {'youtube': ('youtube.com',), 'douyin': ('douyin.com',)}
COOKIE_NAMES = {'youtube': 'YouTube', 'douyin': '抖音'}


def _hostname(url):
    try:
        return (urlsplit(url).hostname or '').lower()
    except ValueError:
        return ''


def is_youtube(url):
    host = _hostname(url)
    return host == 'youtu.be' or host == 'youtube.com' or host.endswith('.youtube.com')


def is_douyin(url):
    host = _hostname(url)
    return host == 'douyin.com' or host.endswith('.douyin.com')


def needs_youtube_login(url, message):
    message = message.lower()
    return is_youtube(url) and any(marker in message for marker in (
        'sign in to confirm', 'not a bot', 'requires authentication', 'private video', 'login required',
    ))


def needs_douyin_login(url, message):
    return is_douyin(url) and 'fresh cookies' in message.lower()


def _cookie_lines_from_text(text):
    lines = text.lstrip('\ufeff').replace('\r\n', '\n').replace('\r', '\n').splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines or lines[0].strip() not in ('# Netscape HTTP Cookie File', '# HTTP Cookie File'):
        raise ValueError('请使用 Netscape 格式的 cookies.txt。')
    return lines


def _cookie_lines(path):
    with Path(path).open('rb') as stream:
        data = stream.read(COOKIE_LIMIT + 1)
    if len(data) > COOKIE_LIMIT:
        raise ValueError('请使用小于 2 MB 的 cookies.txt 文件。')
    return _cookie_lines_from_text(data.decode('utf-8-sig'))


def _cookie_domain(line):
    fields = line.split('\t')
    if len(fields) != 7:
        return ''
    return fields[0].removeprefix('#HttpOnly_').lstrip('.').lower()


def _domain_matches(domain, allowed):
    return any(domain == root or domain.endswith('.' + root) for root in allowed)


def _selected_cookies(lines, platform, allowed):
    selected = [line for line in lines[1:] if _domain_matches(_cookie_domain(line), allowed)]
    if not selected:
        raise ValueError(f'文件里没有 {platform} 登录凭据，请重新导出。')
    return StringIO('\n'.join([lines[0], *selected, '']))


def cookie_platforms_text(text):
    """Report supported platforms in pasted Netscape cookie text."""
    lines = _cookie_lines_from_text(text)
    found = [name for name, allowed in COOKIE_DOMAINS.items()
             if any(_domain_matches(_cookie_domain(line), allowed) for line in lines[1:])]
    if not found:
        raise ValueError('内容里没有 YouTube 或抖音（douyin.com）的登录凭据，请重新导出。')
    return found


def cookie_text_for_platform(text, platform):
    """Return only that platform's cookies, never other sites found in the export."""
    if platform not in COOKIE_DOMAINS:
        raise ValueError(f'不支持的凭据平台: {platform}')
    lines = _cookie_lines_from_text(text)
    selected = [line for line in lines[1:]
                if _domain_matches(_cookie_domain(line), COOKIE_DOMAINS[platform])]
    if not selected:
        raise ValueError(f'文件里没有 {COOKIE_NAMES[platform]} 登录凭据，请重新导出。')
    return '\n'.join([lines[0], *selected, ''])


def youtube_cookies(path):
    """Read the selected file, keeping only YouTube cookies in memory."""
    return _selected_cookies(_cookie_lines(path), 'YouTube', ('youtube.com',))


def douyin_cookies(path):
    """Read the selected file, keeping only Douyin cookies in memory."""
    return _selected_cookies(_cookie_lines(path), '抖音', ('douyin.com',))


def cookie_platforms(path):
    """Report which supported platforms a Netscape cookie file covers."""
    lines = _cookie_lines(path)
    found = [name for name, allowed in COOKIE_DOMAINS.items()
             if any(_domain_matches(_cookie_domain(line), allowed) for line in lines[1:])]
    if not found:
        raise ValueError('文件里没有 YouTube 或抖音（douyin.com）的登录凭据，请重新导出。')
    return found
