"""Linux side of deployment. Invoked by deploy_receiver.py over SSH."""
import datetime
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import urllib.request
from urllib.error import HTTPError


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def environment_file(config):
    lines = []
    for key, value in config.items():
        if not key.replace('_', '').isalnum() or not isinstance(value, str) or any(c in value for c in '\r\n\x00'):
            raise ValueError('Invalid environment configuration')
        lines.append(key + '="' + value.replace('\\', '\\\\').replace('"', '\\"') + '"')
    return '\n'.join(lines) + '\n'


def main():
    port = int(sys.argv[1])
    if os.geteuid() != 0:
        raise RuntimeError('Run deployment with the VPS root account.')
    if not shutil.which('systemctl'):
        raise RuntimeError('This deployment needs systemd.')
    state = subprocess.run(['systemctl', 'show', 'biometric.service', '--property=LoadState,Description,ActiveState'],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout
    if 'LoadState=loaded' in state and 'Description=Campus biometric receiver' not in state:
        raise RuntimeError('An existing service needs inspection before it can be replaced.')
    # Refuse to take over a port currently occupied by another receiver or service.
    with socket.socket() as probe:
        probe.bind(('0.0.0.0', port))
    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    base = Path('/opt/campus-biometric')
    base.mkdir(mode=0o755, parents=True, exist_ok=True)
    releases = base / 'releases'
    releases.mkdir(mode=0o755, exist_ok=True)
    release = releases / timestamp
    release.mkdir(mode=0o755)
    log = base / ('deploy-' + timestamp + '.log')
    log.touch(mode=0o600)
    unit = Path('/etc/systemd/system/biometric.service')
    config_path = Path('/etc/campus-biometric.env')
    old_unit = unit.read_bytes() if unit.exists() else None
    old_config = config_path.read_bytes() if config_path.exists() else None
    backups = base / ('backup-' + timestamp)
    backups.mkdir(mode=0o700)
    if old_unit is not None:
        (backups / 'biometric.service').write_bytes(old_unit)
    if old_config is not None:
        secret_backup = backups / 'campus-biometric.env'
        secret_backup.touch(mode=0o600)
        secret_backup.write_bytes(old_config)
    changed = False
    was_enabled = subprocess.run(['systemctl', 'is-enabled', 'biometric.service'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    try:
        payload = sys.stdin.buffer.read(20_000_001)
        if len(payload) > 20_000_000:
            raise ValueError('Deployment package is unexpectedly large')
        config = None
        with tarfile.open(fileobj=io.BytesIO(payload), mode='r:gz') as archive:
            total = 0
            for member in archive:
                name = PurePosixPath(member.name)
                if not member.isfile() or name.is_absolute() or '..' in name.parts:
                    raise ValueError('Invalid archive member')
                if member.size > 10_000_000:
                    raise ValueError('Archive member too large')
                total += member.size
                if total > 30_000_000:
                    raise ValueError('Expanded package too large')
                raw = archive.extractfile(member).read()
                if member.name == '_config.json':
                    config = json.loads(raw)
                    continue
                destination = release.joinpath(*name.parts)
                destination.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
                destination.write_bytes(raw)
                destination.chmod(0o644)
        if not config:
            raise ValueError('Missing application configuration')
        # Do not silently replace an existing deployment's fingerprint encryption key.
        if old_config:
            line = next((x for x in old_config.decode().splitlines() if x.startswith('BIOMETRIC_ENCRYPTION_KEY=')), '')
            if line and line.split('=', 1)[1].strip('"\'') != config['BIOMETRIC_ENCRYPTION_KEY']:
                raise RuntimeError('Existing template encryption key differs. Review before deploying.')
        with log.open('ab') as detail:
            print('Creating isolated Python environment...', flush=True)
            run(['python3', '-m', 'venv', str(release / 'venv')], stdout=detail, stderr=detail)
            python = str(release / 'venv/bin/python')
            print('Installing backend dependencies...', flush=True)
            run([python, '-m', 'pip', 'install', '--disable-pip-version-check', '-r', str(release / 'requirements.txt')], stdout=detail, stderr=detail, timeout=600)
            runtime_env = {**os.environ, **config, 'PYTHON_DOTENV_DISABLED': '1', 'PYTHONDONTWRITEBYTECODE': '1'}
            print('Checking database schema and application imports...', flush=True)
            run([python, 'database.py'], cwd=release, env=runtime_env, stdout=detail, stderr=detail, timeout=90)
            run([python, '-c', 'import main; assert main.app'], cwd=release, env=runtime_env, stdout=detail, stderr=detail, timeout=30)
        # Root-owned config is read by systemd. The service uses an unprivileged dynamic user.
        config_path.touch(mode=0o600, exist_ok=True)
        config_path.chmod(0o600)
        config_path.write_text(environment_file(config))
        changed = True
        unit.write_text(f'''[Unit]
Description=Campus biometric receiver
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
DynamicUser=yes
WorkingDirectory={release}
EnvironmentFile={config_path}
Environment=PYTHON_DOTENV_DISABLED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ExecStart={release}/venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port {port}
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
UMask=0077

[Install]
WantedBy=multi-user.target
''')
        unit.chmod(0o644)
        print('Starting biometric.service...', flush=True)
        run(['systemctl', 'daemon-reload'])
        run(['systemctl', 'start', 'biometric.service'])
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for attempt in range(20):
            try:
                with opener.open(f'http://127.0.0.1:{port}/openapi.json', timeout=2) as response:
                    routes = json.load(response)['paths']
                if '/api/users/{user_id}/enrollment' not in routes:
                    raise RuntimeError('Unexpected receiver application')
                # This route checks the database before returning an expected login error.
                try:
                    opener.open(f'http://127.0.0.1:{port}/api/session', timeout=10)
                    raise RuntimeError('Authentication check unexpectedly allowed anonymous access')
                except HTTPError as error:
                    if error.code != 401:
                        raise RuntimeError('Database/session check failed')
                break
            except (OSError, ValueError):
                if attempt == 19:
                    raise RuntimeError('The service did not pass its local HTTP check')
                time.sleep(1)
        run(['systemctl', 'enable', 'biometric.service'])
        report = {'service': 'active', 'port': port, 'release': str(release), 'backup': str(backups), 'local_http': 200}
        (base / 'last-deploy.json').write_text(json.dumps(report, indent=2))
        print(json.dumps(report), flush=True)
        print('Original project at /var/www/html/biometric_project is preserved. Firewall rules were not changed.', flush=True)
    except Exception as exc:
        if changed:
            subprocess.run(['systemctl', 'stop', 'biometric.service'], check=False)
            if old_unit is None:
                unit.unlink(missing_ok=True)
            else:
                unit.write_bytes(old_unit)
            if old_config is None:
                config_path.unlink(missing_ok=True)
            else:
                config_path.write_bytes(old_config)
            subprocess.run(['systemctl', 'daemon-reload'], check=False)
            if not was_enabled:
                subprocess.run(['systemctl', 'disable', 'biometric.service'], check=False, stderr=subprocess.DEVNULL)
        # Report only operational error names. Dependency output stays in a root-only log.
        print('Deployment stopped:', type(exc).__name__, flush=True)
        print('Detailed server log:', log, flush=True)
        print('Additive database migrations, if applied, are retained.', flush=True)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
