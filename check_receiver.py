"""Run from Windows to collect a read-only summary of the Linux receiver."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys


REMOTE_CHECK = r"""
import json, pathlib, re, shutil, subprocess, sys, urllib.request

port = int(sys.argv[1])
def run(*args):
    if not shutil.which(args[0]):
        return ''
    try:
        return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              text=True, timeout=8, errors='replace').stdout.strip()
    except subprocess.TimeoutExpired:
        return ''

summary = {'port': port, 'python': sys.version.split()[0]}
service = 'biometric.service'
summary['service'] = run('systemctl','show',service,'--property=LoadState,ActiveState,SubState,Result') or 'Unknown'
summary['listener'] = run('ss','-H','-ltnp','sport = :'+str(port)) or 'No listener found or ss unavailable'
project = pathlib.Path('/var/www/html/biometric_project')
deployment = pathlib.Path('/opt/campus-biometric/last-deploy.json')
if deployment.is_file():
    try:
        candidate = pathlib.Path(json.loads(deployment.read_text())['release']).resolve()
        if candidate.is_relative_to(pathlib.Path('/opt/campus-biometric/releases')) and candidate.is_dir():
            project = candidate
    except (ValueError, KeyError, OSError):
        pass
summary['project_directory'] = str(project)
summary['files'] = {f:(project/f).is_file() for f in ('main.py','enrollment.py','database.py','venv/bin/python')}
try:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open('http://127.0.0.1:%d/openapi.json' % port, timeout=4) as response:
        paths = json.load(response)['paths']
    summary['routes'] = {name:name in paths for name in (
        '/iclock/getrequest','/iclock/devicecmd','/iclock/cdata','/api/users/{user_id}/enrollment')}
except Exception as exc:
    summary['local_api'] = type(exc).__name__
logs = run('journalctl','-u',service,'-n','2000','--no-pager','--output=short-iso')
summary['recent_device_requests'] = {}
for path in ('getrequest','cdata','devicecmd'):
    rows = [line for line in logs.splitlines() if '/iclock/'+path in line]
    item = {'count': len(rows)}
    if rows:
        stamp = re.match(r'[0-9T:.+-]+', rows[-1])
        code = re.search(r'HTTP/[0-9.]+[" ]+([1-5][0-9]{2})',rows[-1])
        item.update(last=stamp[0] if stamp else 'unknown', http=code[1] if code else 'unknown')
    summary['recent_device_requests'][path] = item
summary['errors'] = {name:logs.count(name) for name in (
    'ModuleNotFoundError','PermissionError','Address already in use','OperationalError','Access denied','Traceback')}
print(json.dumps(summary))
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--user', default='root')
    parser.add_argument('--port', default=8005, type=int)
    parser.add_argument('--identity', type=Path)
    args = parser.parse_args()
    if not re.fullmatch('[a-zA-Z0-9_.-]+', args.user) or not 1 <= args.port <= 65535:
        parser.error('Invalid username or receiver port')
    cmd = ['ssh', '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=10']
    if args.identity:
        cmd.extend(['-i', str(args.identity)])
    # SSH prompts the operator on the terminal. The script never reads the password.
    command = f"python3 - {args.port}"
    print('Checking the VPS receiver on port', args.port, flush=True)
    response = subprocess.run([*cmd, '-l', args.user, '147.93.96.24', command],
                              input=REMOTE_CHECK, stdout=subprocess.PIPE, text=True)
    if response.returncode:
        return response.returncode
    report = json.loads(response.stdout.strip().splitlines()[-1])
    output = Path(__file__).with_name('receiver-check.log')
    output.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(output.read_text(encoding='utf-8'))
    print('Saved diagnostic summary to', output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
