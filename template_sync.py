"""Automatic delivery for explicitly authorized destination serials.

Queue payloads stay encrypted. Set TEMPLATE_SYNC_DEVICE_SERIALS only after
verifying the destination identity and protecting the device connection.
"""
import base64
import hashlib
import json
import os
import logging
import re
from cryptography.fernet import Fernet, InvalidToken


def authorized(c, serial):
    if serial in {s.strip() for s in os.getenv('TEMPLATE_SYNC_DEVICE_SERIALS','').split(',') if s.strip()}:
        return True
    c.execute('SELECT template_sync_enabled FROM devices WHERE serial=%s',(serial,))
    row=c.fetchone()
    return bool(row and row['template_sync_enabled'])


def cipher():
    return Fernet(os.environ['BIOMETRIC_ENCRYPTION_KEY'].encode())


def wire_command(uid, finger, format_name, fields):
    template=base64.b64encode(base64.b64decode(fields['tmp'],validate=True)).decode()
    if format_name!='FP':
        raise ValueError('This device transfer supports FP templates only; BIODATA compatibility must be verified separately')
    if not template or not re.fullmatch(r'[A-Za-z0-9_-]{1,24}',uid) or not 0<=finger<=9 or fields.get('valid','1')!='1':
        raise ValueError('Invalid or unsupported template identity/type')
    return f'DATA UPDATE FINGERTMP PIN={uid}\tFID={finger}\tSize={len(template)}\tValid=1\tTMP={template}'


def prepare(c, serial):
    if not authorized(c,serial):
        return
    # Serialize queue creation with device polling and acknowledgment transactions.
    c.execute('SELECT serial FROM devices WHERE serial=%s FOR UPDATE',(serial,))
    c.fetchone()
    c.execute('UPDATE devices SET template_sync_checked_at=UTC_TIMESTAMP() WHERE serial=%s',(serial,))
    c.execute('''SELECT f.*,u.name,u.device_pin FROM fingerprint_templates f JOIN users u
        ON u.user_id=f.user_id AND u.device_sn=f.device_sn
        WHERE u.active=1 AND u.deleted_at IS NULL AND f.device_sn<>%s AND f.format_name='FP'
        AND f.template_index=0
        AND EXISTS(SELECT 1 FROM user_device_access a WHERE a.user_id=f.user_id AND a.device_sn=%s)
        AND NOT EXISTS(SELECT 1 FROM device_commands m WHERE m.user_id=u.user_id
          AND m.kind IN ('pin_profile','pin_template','pin_delete') AND m.state IN ('pending','sent','failed','held'))
        ORDER BY f.user_id,f.finger_id''',(serial,serial))
    templates=c.fetchall()
    pilot_users={s.strip() for s in os.getenv('TEMPLATE_SYNC_USER_IDS','').split(',') if s.strip()}
    for template in templates:
        uid=template['user_id'];finger=template['finger_id']
        if pilot_users and uid not in pilot_users:
            continue
        try:
            fields=json.loads(cipher().decrypt(bytes(template['encrypted_template'])))
            command=wire_command(template.get('device_pin') or uid,finger,template['format_name'],fields)
        except (InvalidToken, ValueError, KeyError, TypeError):
            logging.getLogger(__name__).warning('Template cannot be delivered user_id=%s finger=%s destination=%s',uid,finger,serial)
            marker='invalid:'+hashlib.sha256(bytes(template['encrypted_template'])).hexdigest()
            c.execute("SELECT command,state FROM device_commands WHERE user_id=%s AND device_sn=%s AND kind='template_sync' AND finger_id=%s ORDER BY id DESC LIMIT 1",(uid,serial,finger))
            previous=c.fetchone()
            if previous and previous['state']=='sent':
                continue
            if not previous or previous['command']!=marker or previous['state']=='superseded':
                c.execute("UPDATE device_commands SET state='superseded' WHERE user_id=%s AND device_sn=%s AND kind='template_sync' AND finger_id=%s AND state='pending'",(uid,serial,finger))
                c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind,finger_id,state,result) VALUES(%s,%s,%s,'template_sync',%s,'failed','invalid_or_unreadable_template')",(uid,serial,marker,finger))
            continue
        digest=hashlib.sha256(command.encode()).hexdigest()
        c.execute("SELECT command,state FROM device_commands WHERE user_id=%s AND device_sn=%s AND kind='template_sync' AND finger_id=%s ORDER BY id DESC LIMIT 1",(uid,serial,finger))
        previous=c.fetchone()
        if previous and previous['state']=='sent':
            continue  # Wait for acknowledgment before sending a newer revision.
        if previous and previous['state']!='superseded' and previous['command'].startswith(digest+':'):
            continue
        c.execute("SELECT state FROM device_commands WHERE user_id=%s AND device_sn=%s AND kind='userinfo' ORDER BY id DESC LIMIT 1",(uid,serial))
        profile=c.fetchone()
        if not profile or profile['state']=='superseded':
            name=''.join(ch for ch in template['name'] if ord(ch)>=32)
            pin=template.get('device_pin') or uid
            c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind) VALUES(%s,%s,%s,'userinfo')",(uid,serial,f'DATA UPDATE USERINFO PIN={pin}\tName={name}\tPri=0'))
        if profile and profile['state']=='failed':
            c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind,finger_id,state,result) VALUES(%s,%s,%s,'template_sync',%s,'failed','registration_failed')",(uid,serial,digest+':'+cipher().encrypt(command.encode()).decode(),finger))
            continue
        c.execute("UPDATE device_commands SET state='superseded' WHERE user_id=%s AND device_sn=%s AND kind='template_sync' AND finger_id=%s AND state='pending'",(uid,serial,finger))
        encrypted=digest+':'+cipher().encrypt(command.encode()).decode()
        c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind,finger_id) VALUES(%s,%s,%s,'template_sync',%s)",(uid,serial,encrypted,finger))
        logging.getLogger('uvicorn.error').info('Template queued destination=%s user_id=%s finger=%s command_id=%s',serial,uid,finger,c.lastrowid)


def deliver(row):
    if row['kind'] in ('template_sync','pin_template'):
        return cipher().decrypt(row['command'].split(':',1)[1].encode()).decode()
    return row['command']


def progress(enabled, eligible, counts, poll_age, check_age):
    if not enabled:
        return 'paused', 'Template delivery is not authorized for this device.'
    if poll_age is None or poll_age > 90:
        return 'offline', 'Waiting for the device to contact the receiver. Check its network and server address.'
    if check_age is None or check_age > 90:
        return 'receiver_update_required', 'The device is polling, but the receiver is not running template synchronization. Deploy the updated backend on the server configured in this machine and restart it.'
    if not eligible:
        return 'no_templates', 'No selected users have eligible templates for this device. Edit user profiles to select this destination; check active status, saved FP templates and any pilot-user filter.'
    if counts['failed']:
        return 'failed', 'Some deliveries failed. Review the results below and retry after resolving the cause.'
    if counts['sent']:
        return 'awaiting_acknowledgment', 'Templates were sent. Waiting for the device to acknowledge installation; this is not yet confirmed.'
    if counts['pending']:
        return 'pending', 'Templates are queued. Waiting for profile confirmation or the next device command poll.'
    if counts['confirmed']:
        return 'acknowledged', 'The device acknowledged template installations. Verify recognition with a physical finger scan.'
    return 'preparing', 'Eligible templates exist, but no delivery is queued yet. Check receiver logs and profile registration results.'
