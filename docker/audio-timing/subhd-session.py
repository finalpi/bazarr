"""Manage a SubHD download session using the site's manual WeChat flow (Linux)."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


BASE = 'https://subhd.me'
NOTICE_COOLDOWN_SECONDS = 300
_WEBHOOK_PATH_RE = re.compile(r'^/api/webhooks/[A-Za-z0-9_-]{1,64}$')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def notify(code):
    if not re.fullmatch(r'[0-9]{6}', code):
        raise ValueError('Expected six digits')
    url = os.environ['SUBHD_NOTICE_URL']
    endpoint = urlsplit(url)
    is_webhook = bool(_WEBHOOK_PATH_RE.fullmatch(endpoint.path))
    is_legacy_official = endpoint.path == '/api/open/official/send'
    if (endpoint.scheme not in ('http', 'https') or not endpoint.hostname or endpoint.username is not None
            or endpoint.query or endpoint.fragment or not (is_webhook or is_legacy_official)):
        raise ValueError('Invalid SubHD notification endpoint')
    key = Path(os.environ['SUBHD_NOTICE_KEY_FILE']).read_text().strip()
    if not key:
        raise ValueError('Empty notification key')
    if is_webhook:
        token = key[7:].strip() if key.lower().startswith('bearer ') else key
        if not token:
            raise ValueError('Empty notification key')
        body = json.dumps({'code': code}).encode()
        headers = {
            'Authorization': 'Bearer ' + token,
            'Content-Type': 'application/json',
        }
    else:
        body = json.dumps({'name': '火星研究社', 'message': code, 'waitReplyMs': 8000}).encode()
        headers = {'Content-Type': 'application/json', 'X-API-Key': key}
    req = Request(url, data=body, headers=headers, method='POST')
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=15) as response:
        # HTTP acceptance is reported separately from delivery to the user's device.
        payload = response.read(65536)
        if payload:
            try:
                result = json.loads(payload)
            except json.JSONDecodeError:
                result = None
            if isinstance(result, dict) and (result.get('success') is False or result.get('ok') is False):
                raise ValueError('Notification API rejected the request')


def request(path, jar, referer, body=None):
    args = ['curl', '--silent', '--show-error', '--fail', '--max-time', '20',
            '--cookie', str(jar), '--cookie-jar', str(jar), '--referer', BASE + referer]
    if body is not None:
        args.extend(['--header', 'Origin: ' + BASE, '--header', 'Content-Type: application/json',
                     '--data', json.dumps(body)])
    return subprocess.run(args + [BASE + path], check=True, capture_output=True).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('code', 'status', 'notify', 'test'))
    parser.add_argument('sid', help='Alphanumeric SubHD subtitle ID')
    args = parser.parse_args()
    if args.action == 'test':
        notify(args.sid)
        print('Notification API accepted the test')
        return
    if not re.fullmatch(r'[A-Za-z0-9]{1,40}', args.sid):
        parser.error('Invalid SubHD subtitle ID')
    os.umask(0o077)
    directory = Path(os.environ.get('SUBHD_COOKIE_DIR') or '/config/subhd-session')
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    saved = directory / 'subhd.me.cookies.txt'
    detail, page = '/a/' + args.sid, '/down/' + args.sid
    with (directory / '.session.lock').open('a') as lock, tempfile.TemporaryDirectory(dir=directory) as tmp:
        fcntl.flock(lock, fcntl.LOCK_EX)
        jar = Path(tmp) / 'working.cookies'
        last_notice = directory / '.last-notice'
        if saved.is_file():
            shutil.copyfile(saved, jar)
        elif args.action == 'status':
            raise SystemExit('No saved session. Request a code first.')
        recent_notice = (args.action == 'notify' and last_notice.exists()
                         and time.time() - last_notice.stat().st_mtime < NOTICE_COOLDOWN_SECONDS)
        if args.action in ('code', 'notify') and not recent_notice:
            prepared = json.loads(request('/api/sub/prepare-download', jar, detail, {'sid': args.sid}))
            if prepared.get('success') is not True:
                raise SystemExit('SubHD could not prepare this download.')
            request(page, jar, detail)
        status = json.loads(request('/api/wechat-gate/status', jar, page))
        if status.get('verified') is True:
            message = 'Verified'
        elif status.get('verified') is False and args.action in ('code', 'notify'):
            if recent_notice:
                print('Notification recently attempted')
                return
            result = json.loads(request('/api/wechat-gate/code', jar, page, {}))
            code = str(result.get('code', ''))
            if not re.fullmatch(r'[0-9]{6}', code):
                raise SystemExit('SubHD did not issue a six-digit code.')
            message = 'Send to 火星研究社: ' + code
        elif status.get('verified') is False:
            message = 'Pending verification'
        else:
            raise SystemExit('SubHD returned an unrecognized verification status.')
        if not jar.is_file() or not jar.stat().st_size:
            raise SystemExit('Could not save the SubHD cookie jar.')
        jar.chmod(0o600)
        jar.replace(saved)
        if args.action == 'notify' and status.get('verified') is False:
            # Record the attempt before sending to prevent duplicates after a timeout.
            last_notice.touch()
            notify(code)
            message = 'Notification API accepted the code'
        elif status.get('verified') is True:
            last_notice.unlink(missing_ok=True)
        print(message)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        raise SystemExit('SubHD session request failed (' + type(exc).__name__ + ')') from None
