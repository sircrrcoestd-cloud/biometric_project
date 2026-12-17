"""Device PIN aliases and staged, acknowledged student-ID migration."""
import hashlib
import json
import re
from fastapi import HTTPException
import template_sync


def resolve(c,pin):
    c.execute('SELECT user_id FROM device_pin_aliases WHERE pin=%s',(pin,))
    row=c.fetchone()
    return row['user_id'] if row else pin


def wire_pin(c,uid):
    c.execute('SELECT device_pin FROM users WHERE user_id=%s',(uid,))
    row=c.fetchone()
    return (row or {}).get('device_pin') or uid


def reserve(c,uid,pin):
    c.execute('SELECT user_id FROM users WHERE user_id=%s OR device_pin=%s FOR UPDATE',(pin,pin))
    if any(row['user_id']!=uid for row in c.fetchall()):
        raise HTTPException(409,'This registration number is already used as another device identity')
    c.execute('SELECT user_id FROM device_pin_aliases WHERE pin=%s FOR UPDATE',(pin,))
    row=c.fetchone()
    if row and row['user_id']!=uid:
        raise HTTPException(409,'This device ID is reserved by another profile or its attendance history')
    if not row:
        c.execute('INSERT INTO device_pin_aliases(pin,user_id) VALUES(%s,%s)',(pin,uid))


def pending(c,uid):
    c.execute("SELECT id FROM device_commands WHERE user_id=%s AND kind IN ('pin_profile','pin_template','pin_delete') AND state IN ('pending','sent','failed','held') LIMIT 1",(uid,))
    return bool(c.fetchone())


def ensure_ready(c,uid):
    if pending(c,uid):
        raise HTTPException(409,'Device ID migration is in progress. Finish or retry it before editing or enrolling this profile.')


def status(c,uid):
    c.execute('SELECT user_id,device_pin,registration_number,person_type,deleted_at FROM users WHERE user_id=%s',(uid,))
    user=c.fetchone()
    if not user or user['deleted_at']:raise HTTPException(404,'User not found')
    c.execute("""SELECT d.id,d.device_sn,v.nickname,d.kind,d.finger_id,d.state,d.result
      FROM device_commands d LEFT JOIN devices v ON v.serial=d.device_sn
      WHERE d.user_id=%s AND d.kind IN ('pin_profile','pin_template','pin_delete')
      AND d.state<>'superseded' ORDER BY d.id""",(uid,))
    rows=c.fetchall()
    return {'device_pin':user['device_pin'] or uid,'registration_number':user['registration_number'],
            'items':rows,'in_progress':any(r['state']!='confirmed' for r in rows),
            'complete':bool(rows) and all(r['state']=='confirmed' for r in rows)}


def start(c,uid):
    c.execute('SELECT * FROM users WHERE user_id=%s FOR UPDATE',(uid,))
    user=c.fetchone()
    if not user or user['deleted_at']:raise HTTPException(404,'User not found')
    if user['person_type']!='student':raise HTTPException(400,'Registration-number migration is for student profiles')
    ensure_ready(c,uid)
    target=user['registration_number'] or ''
    old=user['device_pin'] or uid
    if user.get('railway_student_id'):
        c.execute('SELECT reg_no FROM railway.students WHERE id=%s',(user['railway_student_id'],))
        source=c.fetchone()
        if not source or (source['reg_no'] or '').strip()!=target:
            raise HTTPException(409,'Refresh student details and save the current registration number before migrating the device ID')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,24}',target):
        raise HTTPException(400,'Registration number must contain 1–24 letters, numbers, hyphens or underscores')
    if old==target:return status(c,uid)
    if not user['active']:raise HTTPException(409,'Activate and save this student profile before migrating the device ID')
    c.execute("SELECT id FROM device_commands WHERE user_id=%s AND state='sent' AND kind IN ('userinfo','enroll','template_query','template_sync') LIMIT 1",(uid,))
    if c.fetchone():raise HTTPException(409,'Wait for outstanding device commands to finish before migrating the ID')
    reserve(c,uid,old)
    reserve(c,uid,target)
    c.execute('SELECT device_sn FROM user_device_access WHERE user_id=%s',(uid,))
    serials={r['device_sn'] for r in c.fetchall()}
    if user['device_sn']:serials.add(user['device_sn'])
    for sn in serials:
        if sn!=user['device_sn'] and not template_sync.authorized(c,sn):
            raise HTTPException(409,'Enable fingerprint delivery for each selected destination before migrating the ID')
    c.execute('SELECT * FROM fingerprint_templates WHERE user_id=%s AND device_sn=%s ORDER BY finger_id',(uid,user['device_sn']))
    templates=c.fetchall()
    if serials and not templates:
        raise HTTPException(409,'Save the enrolled fingerprints to the server before migrating. No device IDs were changed.')
    # Prepare all encrypted payloads before making any changes.
    payloads=[]
    for row in templates:
        try:
            if row['template_index']!=0:raise ValueError()
            fields=json.loads(template_sync.cipher().decrypt(bytes(row['encrypted_template'])))
            command=template_sync.wire_command(target,row['finger_id'],row['format_name'],fields)
            encrypted=hashlib.sha256(command.encode()).hexdigest()+':'+template_sync.cipher().encrypt(command.encode()).decode()
            payloads.append((row['finger_id'],encrypted))
        except Exception as exc:
            raise HTTPException(409,'A saved fingerprint cannot be migrated. Verify template format and encryption configuration first.') from exc
    c.execute("UPDATE device_commands SET state='superseded' WHERE user_id=%s AND state IN ('pending','sent')",(uid,))
    c.execute("UPDATE device_commands SET state='superseded' WHERE user_id=%s AND kind IN ('pin_profile','pin_template','pin_delete')",(uid,))
    c.execute('UPDATE users SET device_pin=%s WHERE user_id=%s',(target,uid))
    for sn in sorted(serials):
        name=''.join(ch for ch in user['name'] if ord(ch)>=32)
        c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind) VALUES(%s,%s,%s,'pin_profile')",(uid,sn,f'DATA UPDATE USERINFO PIN={target}\tName={name}\tPri=0'))
        for finger,payload in payloads:
            c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind,finger_id,state) VALUES(%s,%s,%s,'pin_template',%s,'held')",(uid,sn,payload,finger))
        c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind,state) VALUES(%s,%s,%s,'pin_delete','held')",(uid,sn,f'DATA DELETE USERINFO PIN={old}'))
    return status(c,uid)


def advance(c,sn):
    # Persistently hold later stages so even an older receiver cannot send cleanup early.
    c.execute("""SELECT d.id,d.user_id,d.kind FROM device_commands d JOIN users u ON u.user_id=d.user_id
      WHERE d.device_sn=%s AND d.state='held' AND d.kind IN ('pin_template','pin_delete')
      AND u.deleted_at IS NULL FOR UPDATE""",(sn,))
    for row in c.fetchall():
        c.execute("SELECT state FROM device_commands WHERE user_id=%s AND device_sn=%s AND kind='pin_profile' ORDER BY id DESC LIMIT 1",(row['user_id'],sn))
        profile=c.fetchone()
        if not profile or profile['state']!='confirmed':continue
        if row['kind']=='pin_delete':
            c.execute("SELECT id FROM device_commands WHERE user_id=%s AND device_sn=%s AND kind='pin_template' AND state NOT IN ('confirmed','superseded') LIMIT 1",(row['user_id'],sn))
            if c.fetchone():continue
        c.execute("UPDATE device_commands SET state='pending' WHERE id=%s AND state='held'",(row['id'],))


def acknowledged(c,row,result):
    if row['kind']=='pin_template' and result=='0':
        # Normal synchronization must know this exact payload is already installed.
        c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind,finger_id,state,result) VALUES(%s,%s,%s,'template_sync',%s,'confirmed','0')",(row['user_id'],row['device_sn'],row['command'],row['finger_id']))
    if row['kind']=='pin_profile' and result=='0':
        c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind,state,result) VALUES(%s,%s,%s,'userinfo','confirmed','0')",(row['user_id'],row['device_sn'],row['command']))
