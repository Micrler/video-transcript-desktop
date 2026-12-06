"""Guided platform login through a dedicated Edge profile."""
import time
from pathlib import Path

LOGIN_TIMEOUT = 300
POLL_SECONDS = 1.2
PLATFORMS = {
    'douyin': dict(
        name='抖音',
        url='https://www.douyin.com/user/self',
        login_cookies=('sessionid', 'sessionid_ss', 'sid_tt'),
        allowed_domains=('douyin.com',),
    ),
    'youtube': dict(
        name='YouTube',
        url=('https://accounts.google.com/ServiceLogin?service=youtube'
             '&continue=https%3A%2F%2Fwww.youtube.com%2F'),
        login_cookies=('SID', '__Secure-1PSID', '__Secure-3PSID'),
        allowed_domains=('youtube.com',),
    ),
}


class BrowserLoginError(RuntimeError):
    pass


class BrowserLoginCancelled(BrowserLoginError):
    pass


def has_login_cookie(cookies, platform):
    config = PLATFORMS[platform]
    return any(cookie.get('name') in config['login_cookies']
               and _domain_allowed(cookie.get('domain'), config['allowed_domains'])
               for cookie in cookies)


def _domain_allowed(domain, allowed):
    domain = (domain or '').lstrip('.').lower()
    return any(domain == root or domain.endswith('.' + root) for root in allowed)


def cookies_to_netscape(cookies, platform):
    allowed = PLATFORMS[platform]['allowed_domains']
    rows = []
    for cookie in cookies:
        name = cookie.get('name') or ''
        domain = cookie.get('domain') or ''
        if not name or not _domain_allowed(domain, allowed):
            continue
        value = str(cookie.get('value') or '')
        if any(char in value for char in '\t\r\n'):
            continue
        expires = cookie.get('expires')
        if not isinstance(expires, (int, float)) or expires < 0:
            expires = 0
        cookie_domain = ('#HttpOnly_' if cookie.get('httpOnly') else '') + domain
        rows.append('\t'.join([
            cookie_domain,
            'TRUE' if domain.startswith('.') else 'FALSE',
            cookie.get('path') or '/',
            'TRUE' if cookie.get('secure') else 'FALSE',
            str(int(expires)),
            name,
            value,
        ]))
    if not rows:
        raise BrowserLoginError('登录成功，但没有取到对应平台的 Cookie，请重试。')
    return '\n'.join(['# Netscape HTTP Cookie File', *rows, ''])


def capture_browser_login(platform, data_dir, cancel=None, timeout=LOGIN_TIMEOUT):
    """Open a visible dedicated Edge window and return Netscape cookies after login."""
    if platform not in PLATFORMS:
        raise BrowserLoginError('不支持的登录平台。')
    if cancel is not None and cancel.is_set():
        raise BrowserLoginCancelled('已取消登录。')
    config = PLATFORMS[platform]
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise BrowserLoginError('当前环境缺少 Edge 登录组件，请改用高级导入方式。') from exc

    profile = Path(data_dir) / 'browser_profiles' / platform
    profile.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        try:
            context = playwright.chromium.launch_persistent_context(
                str(profile), channel='msedge', headless=False, no_viewport=True,
                ignore_default_args=['--enable-automation'], timeout=60_000,
                args=['--disable-blink-features=AutomationControlled', '--no-first-run',
                      '--no-default-browser-check', '--start-maximized'],
            )
        except PlaywrightError as exc:
            raise BrowserLoginError('无法打开 Edge 登录窗口，请确认 Microsoft Edge 可用后重试。') from exc
        try:
            page = context.pages[0] if context.pages else context.new_page()
            try:
                page.goto(config['url'], wait_until='domcontentloaded', timeout=45_000)
            except PlaywrightError as exc:
                raise BrowserLoginError(
                    f'无法打开{config["name"]}登录页，请检查网络或代理后重试。') from exc
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if cancel is not None and cancel.is_set():
                    raise BrowserLoginCancelled('已取消登录。')
                try:
                    cookies = context.cookies()
                except PlaywrightError as exc:
                    raise BrowserLoginError('登录窗口已关闭，尚未检测到登录。') from exc
                if has_login_cookie(cookies, platform):
                    time.sleep(0.8)
                    return cookies_to_netscape(context.cookies(), platform)
                if not context.pages or all(item.is_closed() for item in context.pages):
                    raise BrowserLoginError('登录窗口已关闭，尚未检测到登录。')
                time.sleep(POLL_SECONDS)
            raise BrowserLoginError(f'等待{config["name"]}登录超时，请重试。')
        finally:
            try:
                context.close()
            except PlaywrightError:
                pass
