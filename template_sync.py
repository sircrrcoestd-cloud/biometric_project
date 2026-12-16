"""Automatic delivery for explicitly authorized destination serials.

Queue payloads stay encrypted. Set TEMPLATE_SYNC_DEVICE_SERIALS only after
verifying the destination identity and protecting the device connection.
"""
import base64
import hashlib
import json
import os
from cryptography.fernet import Fernet


def cipher():
    return Fernet(os.environ['BIOMETRIC_ENCRYPTION_KEY'].encode())


def wire_command(uid, finger, format_name, fields):
    template=base64.b64encode(base64.b64decode(fields['tmp'],validate=True)).decode()
    if format_name!='FP':
        raise ValueError('This device transfer supports FP templates only; BIODATA compatibility must be verified separately')
    if not uid.isdigit() or not 0<=finger<=9 or fields.get('valid','1')!='1':
        raise ValueError('Invalid or unsupported template identity/type')
    return f'DATA UPDATE FINGERTMP PIN={uid}\tFID={finger}\tSize={len(template)}\tValid=1\tTMP={template}'


def prepare(c, serial):
    allowed={s.strip() for s in os.getenv('TEMPLATE_SYNC_DEVICE_SERIALS','').split(',') if s.strip()}
    if serial not in allowed:
        return
    # Serialize queue creation with device polling and acknowledgment transactions.
    c.execute('SELECT serial FROM devices WHERE serial=%s FOR UPDATE',(serial,))
    c.fetchone()
    c.execute('''SELECT f.*,u.name FROM fingerprint_templates f JOIN users u
        ON u.user_id=f.user_id AND u.device_sn=f.device_sn
        WHERE u.active=1 AND f.device_sn<>%s AND f.format_name='FP'
        AND f.template_index=0 ORDER BY f.user_id,f.finger_id''',(serial,))
    templates=c.fetchall()
    pilot_users={s.strip() for s in os.getenv('TEMPLATE_SYNC_USER_IDS','').split(',') if s.strip()}
    for template in templates:
        uid=template['user_id'];finger=template['finger_id']
        if pilot_users and uid not in pilot_users:
            continue
        fields=json.loads(cipher().decrypt(bytes(template['encrypted_template'])))
        command=wire_command(uid,finger,template['format_name'],fields)
        digest=hashlib.sha256(command.encode()).hexdigest()
        c.execute("SELECT command,state FROM device_commands WHERE user_id=%s AND device_sn=%s AND kind='template_sync' AND finger_id=%s ORDER BY id DESC LIMIT 1",(uid,serial,finger))
        previous=c.fetchone()
        if previous and previous['command'].startswith(digest+':'):
            continue
        c.execute("SELECT state FROM device_commands WHERE user_id=%s AND device_sn=%s AND kind='userinfo' ORDER BY id DESC LIMIT 1",(uid,serial))
        profile=c.fetchone()
        if not profile:
            name=''.join(ch for ch in template['name'] if ord(ch)>=32)
            c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind) VALUES(%s,%s,%s,'userinfo')",(uid,serial,f'DATA UPDATE USERINFO PIN={uid}\tName={name}\tPri=0'))
        c.execute("UPDATE device_commands SET state='superseded' WHERE user_id=%s AND device_sn=%s AND kind='template_sync' AND finger_id=%s AND state='pending'",(uid,serial,finger))
        encrypted=digest+':'+cipher().encrypt(command.encode()).decode()
        c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind,finger_id) VALUES(%s,%s,%s,'template_sync',%s)",(uid,serial,encrypted,finger))


def deliver(row):
    if row['kind']=='template_sync':
        return cipher().decrypt(row['command'].split(':',1)[1].encode()).decode()
    return row['command']
