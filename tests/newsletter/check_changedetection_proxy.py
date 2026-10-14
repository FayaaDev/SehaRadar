"""Read-only HTTPS checks; optionally verify native login with a private password file."""
import argparse
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode, urljoin, urlparse
from urllib.request import HTTPCookieProcessor, Request, build_opener


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.assets = []
        self.inputs = {}
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'input' and attrs.get('name'):
            self.inputs[attrs['name']] = attrs.get('value', '')
        if tag == 'script' and attrs.get('src'):
            self.assets.append(attrs['src'])
        if tag == 'link' and attrs.get('rel') == 'stylesheet':
            self.assets.append(attrs['href'])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--url', default='https://epinews.fayaa92.sa')
    parser.add_argument('--password-file')
    args = parser.parse_args()
    base = args.url.rstrip('/')
    client = build_opener(HTTPCookieProcessor(CookieJar()))
    with client.open(base + '/changedetection', timeout=30) as response:
        assert urlparse(response.url).path == '/changedetection/login', response.url
        assert response.headers.get('Cache-Control') == 'private, no-store'
        page = Page(response.read().decode())
    assert 'password' in page.inputs
    assert page.assets, 'No dashboard assets found'
    for asset in page.assets:
        target = urljoin(base + '/changedetection/login', asset)
        if urlparse(target).netloc != urlparse(base).netloc:
            continue
        assert urlparse(target).path.startswith('/changedetection/'), target
        with client.open(target, timeout=30) as response:
            assert response.status == 200, target
    for path in ['/changedetection/settings', '/changedetection/backups']:
        with client.open(base + path, timeout=30) as response:
            assert urlparse(response.url).path == '/changedetection/login', path
    try:
        client.open(base + '/changedetection/api/v1/watch', timeout=30)
    except HTTPError as error:
        assert error.code in (401, 403), error.code
    else:
        raise AssertionError('API allowed anonymous access')
    if args.password_file:
        with client.open(base + '/changedetection/login', timeout=30) as response:
            page = Page(response.read().decode())
        data = {**page.inputs, 'password': Path(args.password_file).read_text().strip()}
        try:
            response = client.open(Request(base + '/changedetection/login', urlencode(data).encode(),
                                          headers={'Referer': base + '/changedetection/login'}), timeout=30)
        except HTTPError as error:
            raise AssertionError(error.read().decode()) from None
        with response:
            assert urlparse(response.url).path == '/changedetection/', response.url
            text = response.read().decode()
            assert 'UN News' in text, 'Preserved watches missing after login'
        print('PASS: native password login and preserved watch list')
    with client.open(base + '/health', timeout=30) as response:
        assert response.status == 200
    print('PASS: HTTPS subpath, login protection, assets, API authentication, EpiNews health')


if __name__ == '__main__':
    main()
