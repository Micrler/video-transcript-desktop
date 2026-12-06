import unittest

import browser_login


class BrowserLoginTests(unittest.TestCase):
    def test_login_cookie_detection_requires_session_cookie(self):
        self.assertFalse(browser_login.has_login_cookie(
            [dict(name='ttwid', domain='.douyin.com'),
             dict(name='passport_csrf_token', domain='.douyin.com')], 'douyin'))
        self.assertTrue(browser_login.has_login_cookie(
            [dict(name='ttwid', domain='.douyin.com'),
             dict(name='sessionid', domain='.douyin.com')], 'douyin'))

    def test_login_cookie_detection_ignores_other_domains(self):
        self.assertFalse(browser_login.has_login_cookie(
            [dict(name='SID', domain='.google.com')], 'youtube'))
        self.assertTrue(browser_login.has_login_cookie(
            [dict(name='SID', domain='.youtube.com')], 'youtube'))

    def test_cookie_export_filters_domains_and_keeps_httponly_flag(self):
        cookies = [
            dict(name='sessionid', value='fixture', domain='.douyin.com', path='/',
                 expires=123.0, httpOnly=True, secure=True),
            dict(name='other', value='secret', domain='.example.com', path='/',
                 expires=-1, httpOnly=False, secure=False),
        ]
        text = browser_login.cookies_to_netscape(cookies, 'douyin')
        self.assertIn('#HttpOnly_.douyin.com\tTRUE\t/\tTRUE\t123\tsessionid\tfixture', text)
        self.assertNotIn('example.com', text)

    def test_cookie_export_rejects_other_platform_only_input(self):
        with self.assertRaises(browser_login.BrowserLoginError):
            browser_login.cookies_to_netscape(
                [dict(name='SID', value='x', domain='.youtube.com', path='/',
                      expires=1, httpOnly=True, secure=True)], 'douyin')


if __name__ == '__main__':
    unittest.main()
