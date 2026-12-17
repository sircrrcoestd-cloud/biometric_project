"""Deploy the receiver through OpenSSH. SSH handles the password prompt."""
import argparse
import base64
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent


def build_archive():
    config = dotenv_values(ROOT / '.env')
    required = ['DB_HOST', 'DB_USER', 'DB_PASSWORD', 'DB_DATABASE',
                'ADMIN_USERNAME', 'ADMIN_PASSWORD_HASH', 'BIOMETRIC_ENCRYPTION_KEY']
    if any(not config.get(key) for key in required):
        raise ValueError('The project .env is missing required configuration.')
    # Ship only application configuration, never unrelated environment values.
    keys = required + ['DB_PORT', 'DEVICE_SERIALS', 'COOKIE_SECURE', 'TEMPLATE_SYNC_DEVICE_SERIALS', 'TEMPLATE_SYNC_USER_IDS']
    config = {key: config[key] for key in keys if config.get(key) is not None}
    paths = [ROOT / name for name in ('main.py', 'database.py', 'enrollment.py', 'template_sync.py', 'student_registry.py', 'device_identity.py',
                                     'requirements.txt', 'public/college-logo.png')]
    paths += sorted((ROOT / 'dist').rglob('*'))
    if not (ROOT / 'dist/index.html').is_file():
        raise ValueError('Build the frontend with npm run build first.')
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w:gz') as archive:
        for path in paths:
            if path.is_dir():
                continue
            if path.is_symlink() or not path.is_file():
                raise ValueError('Missing or invalid application file: ' + str(path))
            archive.add(path, arcname=path.relative_to(ROOT).as_posix(), recursive=False)
        payload = json.dumps(config).encode()
        info = tarfile.TarInfo('_config.json')
        info.size = len(payload)
        info.mode = 0o600
        archive.addfile(info, io.BytesIO(payload))
    return output.getvalue()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--user', default='root')
    parser.add_argument('--port', type=int, default=8005)
    parser.add_argument('--identity', type=Path)
    parser.add_argument('--check', action='store_true', help='Validate local files without connecting or deploying')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-zA-Z0-9_.-]+', args.user) or not 1024 <= args.port <= 65535:
        parser.error('Invalid SSH username or receiver port')
    archive = build_archive()
    remote = (ROOT / 'deploy_receiver_remote.py').read_bytes()
    compile(remote, 'deploy_receiver_remote.py', 'exec')
    if args.check:
        print('Deployment package validated. Configuration is held in memory only.')
        return 0
    print('Installing the updated receiver on your VPS, port', args.port, flush=True)
    print('Existing application files will be preserved. Pending registrations may sync when the device reconnects.', flush=True)
    print('Enter your VPS password at the SSH prompt. It will not be stored by this script.', flush=True)
    cmd = ['ssh', '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=10']
    if args.identity:
        cmd += ['-i', str(args.identity)]
    # The encoded program contains no secrets. Configuration travels inside SSH stdin.
    program = base64.b64encode(remote).decode()
    command = f"python3 -c \"import base64;exec(base64.b64decode('{program}'))\" {args.port}"
    process = subprocess.Popen([*cmd, '-l', args.user, '147.93.96.24', command], stdin=subprocess.PIPE)
    process.communicate(input=archive)
    if process.returncode:
        print('Deployment did not complete. Keep the output above for diagnosis.')
        return process.returncode
    print('Deployment finished. Checking the receiver from this computer...', flush=True)
    import httpx
    report = {'deployment': 'completed', 'port': args.port}
    try:
        response = httpx.get(f'http://147.93.96.24:{args.port}/openapi.json', timeout=10, trust_env=False)
        report['external_http'] = response.status_code
        report['enrollment_route'] = '/api/users/{user_id}/enrollment' in response.json().get('paths', {})
        report['template_sync_route'] = '/api/devices/{serial}/template-sync' in response.json().get('paths', {})
    except Exception as exc:
        report['external_error'] = type(exc).__name__
        print('The receiver started inside the VPS, but external access still needs checking.')
    (ROOT / 'receiver-deploy.log').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
