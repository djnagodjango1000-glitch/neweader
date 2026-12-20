"""Fetch public feeds with bounded reads and parse only the fields we display."""
import email.utils
import http.client
import ipaddress
import os
import re
import socket
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, getproxies
from urllib.error import HTTPError

from defusedxml import ElementTree

MAX_BODY = 4 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_response(response):
    status = response.status
    location = response.headers.get('Location')
    details = (response.headers.get('ETag', ''), response.headers.get('Last-Modified', ''))
    if status == 304 or (status in (301, 302, 303, 307, 308) and location):
        return None, location if status != 304 else None, *details
    if status != 200:
        raise ValueError(f'配信元が HTTP {status} を返しました。')
    body = response.read(MAX_BODY + 1)
    if len(body) > MAX_BODY:
        raise ValueError('フィードが 4 MB を超えています。')
    return body, None, *details


def via_trusted_proxy(url, headers):
    try:
        response = build_opener(NoRedirect()).open(Request(url, headers=headers), timeout=10)
    except HTTPError as error:
        response = error
    with response:
        return read_response(response)


def safe_url(value):
    try:
        if not value or len(value) > 2048 or re.search(r'[\x00-\x20\x7f\\]', value):
            return ''
        parsed = urlsplit(value)
        if (parsed.scheme not in ('https', 'http') or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.port not in (None, 443 if parsed.scheme == 'https' else 80)):
            return ''
        return urlunsplit(parsed._replace(fragment=''))
    except ValueError:
        return ''


def public_address(host, port):
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not addresses or any(
        not ipaddress.ip_address(entry[4][0]).is_global
        or ipaddress.ip_address(entry[4][0]).is_multicast
        for entry in addresses
    ):
        raise ValueError('公開インターネット上のフィードを指定してください。')
    return addresses[0][4][0]


def fetch(url, etag='', modified=''):
    proxy_hosts = {
        host.strip().lower() for host in os.environ.get('NEWEADER_PROXY_FEED_HOSTS', '').split(',')
        if host.strip()
    }
    for _ in range(5):
        if not safe_url(url):
            raise ValueError('HTTP または HTTPS のフィード URL を指定してください。')
        parsed = urlsplit(url)
        secure = parsed.scheme == 'https'
        port = 443 if secure else 80
        address = public_address(parsed.hostname, port)
        headers = {
            'User-Agent': 'neweader/0.1 (+RSS reader)',
            'Accept': 'application/rss+xml, application/atom+xml, application/xml, text/xml, */*',
        }
        if etag:
            headers['If-None-Match'] = etag
        if modified:
            headers['If-Modified-Since'] = modified
        if secure and parsed.hostname in proxy_hosts and getproxies().get('https'):
            # The operator explicitly delegates connection policy for these exact hosts.
            result = via_trusted_proxy(url, headers)
        else:
            target = urlunsplit(('', '', parsed.path or '/', parsed.query, ''))
            result = via_pinned_address(parsed.hostname, address, port, secure, target, headers)
        body, redirect, *details = result
        if redirect:
            url = urljoin(url, redirect)
            etag, modified = '', ''
            continue
        return body, url, *details
    raise ValueError('フィードのリダイレクトが多すぎます。')


def via_pinned_address(host, address, port, secure, target, headers):
    connection_type = http.client.HTTPSConnection if secure else http.client.HTTPConnection
    connection = connection_type(host, port, timeout=10)

    # Preserve the original hostname for HTTP Host, SNI, and certificate validation.
    def connect_to_address(_endpoint, timeout, source_address=None):
        return socket.create_connection((address, port), timeout, source_address)

    connection._create_connection = connect_to_address
    try:
        connection.request('GET', target, headers=headers)
        with connection.getresponse() as response:
            return read_response(response)
    finally:
        connection.close()


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.hidden += 1
        elif tag in ('br', 'li') and not self.hidden:
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.hidden = max(0, self.hidden - 1)
        elif tag in ('p', 'div', 'blockquote', 'h1', 'h2', 'h3') and not self.hidden:
            self.parts.append('\n\n')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain(value):
    parser = PlainText()
    parser.feed(value)
    parser.close()
    return '\n\n'.join(
        part for line in ''.join(parser.parts).splitlines()
        if (part := ' '.join(line.split()))
    )


def name(element):
    return element.tag.rsplit('}', 1)[-1]


def children(parent, field):
    return (node for node in parent if name(node) == field)


def content(parent, *fields):
    for field in fields:
        for node in children(parent, field):
            if len(node):
                value = (node.text or '') + ''.join(
                    ElementTree.tostring(child, encoding='unicode') for child in node
                )
            else:
                value = node.text or ''
            if value.strip():
                return value.strip()
    return ''


def date(value):
    if value:
        try:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            try:
                parsed = email.utils.parsedate_to_datetime(value)
            except (ValueError, TypeError, OverflowError):
                return ''
        if parsed:
            return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc).astimezone(timezone.utc).isoformat()
    return ''


def parse(body, base):
    root = ElementTree.fromstring(body, forbid_dtd=True)
    if name(root) == 'feed':
        channel, entries = root, children(root, 'entry')
    elif name(root) in ('rss', 'RDF'):
        channel = next(children(root, 'channel'), None)
        if channel is None:
            raise ValueError('フィードに channel がありません。')
        entries = children(channel if name(root) == 'rss' else root, 'item')
    else:
        raise ValueError('RSS または Atom の XML を指定してください。')
    articles = []
    xml_base = '{http://www.w3.org/XML/1998/namespace}base'
    channel_base = urljoin(base, channel.get(xml_base, ''))
    for entry in entries:
        entry_base = urljoin(channel_base, entry.get(xml_base, ''))
        original = ''
        for link in children(entry, 'link'):
            if link.get('rel', 'alternate') == 'alternate':
                candidate = link.get('href') or link.text
                if candidate:
                    original = safe_url(urljoin(urljoin(entry_base, link.get(xml_base, '')), candidate.strip()))
                    if original:
                        break
        title = plain(content(entry, 'title'))[:500] or '無題の記事'
        summary = plain(content(entry, 'encoded', 'content', 'description', 'summary'))[:16000]
        published = date(content(entry, 'published', 'pubDate', 'date', 'updated'))
        identity = content(entry, 'guid', 'id') or original or f'{title}\n{published}\n{summary[:300]}'
        articles.append((identity, title, original, summary, published))
        if len(articles) == 500:
            break
    return plain(content(channel, 'title'))[:180], articles


def opml_rows(text):
    root = ElementTree.fromstring(text, forbid_dtd=True)
    body = next(children(root, 'body'), None)
    if name(root) != 'opml' or body is None:
        raise ValueError('OPML ファイルを選んでください。')
    rows, skipped = [], 0
    pending = [(body, ())]
    while pending:
        parent, path = pending.pop()
        descendants = []
        for child in children(parent, 'outline'):
            title = (child.get('title') or child.get('text') or '').strip()[:180]
            if 'xmlUrl' in child.attrib:
                url = safe_url(child.get('xmlUrl', '').strip())
                if url:
                    rows.append({'url': url, 'title': title, 'folder': ' / '.join(path)[:240]})
                else:
                    skipped += 1
                if len(rows) > 1000:
                    raise ValueError('一度に読み込める購読先は 1,000 件までです。')
            else:
                descendants.append((child, (*path, title) if title else path))
        pending.extend(reversed(descendants))
    return rows, skipped
