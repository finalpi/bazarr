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


BASE = 'https://subhd.me'


def request(path, jar, referer, body=None):
    args = ['curl', '--silent', '--show-error', '--fail', '--max-time', '20',
            '--cookie', str(jar), '--cookie-jar', str(jar), '--referer', BASE + referer]
    if body is not None:
        args.extend(['--header', 'Origin: ' + BASE, '--header', 'Content-Type: application/json',
                     '--data', json.dumps(body)])
    return subprocess.run(args + [BASE + path], check=True, capture_output=True).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('code', 'status'))
    parser.add_argument('sid', help='Alphanumeric SubHD subtitle ID')
    args = parser.parse_args()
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
        if saved.is_file():
            shutil.copyfile(saved, jar)
        elif args.action == 'status':
            raise SystemExit('No saved session. Request a code first.')
        if args.action == 'code':
            prepared = json.loads(request('/api/sub/prepare-download', jar, detail, {'sid': args.sid}))
            if prepared.get('success') is not True:
                raise SystemExit('SubHD could not prepare this download.')
            request(page, jar, detail)
        status = json.loads(request('/api/wechat-gate/status', jar, page))
        if status.get('verified') is True:
            message = 'Verified'
        elif status.get('verified') is False and args.action == 'code':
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
        print(message)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        raise SystemExit('SubHD session request failed (' + type(exc).__name__ + ')') from None
