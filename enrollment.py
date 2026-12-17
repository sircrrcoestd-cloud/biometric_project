"""Remote enrollment and encrypted template receipt. No template-reading API."""
import base64
import json
import os
import re
from datetime import datetime,timezone
from cryptography.fernet import Fernet
from fastapi import HTTPException
import device_identity

ERRORS={'registration_failed':'Device rejected the profile. Check registration before retrying.','-1002':'Remote enrollment is not supported by this device.','-1003':'Device enrollment timed out.','-1005':'Device is busy.','2':'This finger slot is already enrolled.','4':'Fingerprint capture failed. Please retry.','5':'This fingerprint already exists on the device.','6':'Enrollment was cancelled on the device.','7':'Device is busy.','-10':'The user is not registered on this device.'}

def queue_removal(c,uid,sn):
    """Single-user removal only. Call while holding the user's row lock."""
    c.execute('SELECT pin FROM device_pin_aliases WHERE user_id=%s',(uid,))
    pins={r['pin'] for r in c.fetchall()} | {uid,device_identity.wire_pin(c,uid)}
    for pin in sorted(pins):
        _queue_pin_removal(c,uid,sn,pin)

def _queue_pin_removal(c,uid,sn,pin):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,50}',pin):
        raise HTTPException(400,'This device ID needs manual review before removal')
    command=f'DATA DELETE USERINFO PIN={pin}'
    c.execute("SELECT id,state FROM device_commands WHERE user_id=%s AND device_sn=%s AND kind='user_delete' AND command=%s ORDER BY id DESC LIMIT 1 FOR UPDATE",(uid,sn,command))
    previous=c.fetchone()
    if not previous:
        c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind) VALUES(%s,%s,%s,'user_delete')",(uid,sn,command))
    elif previous['state']=='confirmed':
        # A later upload shows that this device still has the deleted identity.
        c.execute("UPDATE device_commands SET state='pending',result=NULL,sent_at=NULL WHERE id=%s",(previous['id'],))

def expire(c,sn=None):
    c.execute("""UPDATE device_commands SET state='expired' WHERE device_sn=%s
                 AND kind='enroll' AND state IN ('pending','sent') AND expires_at<UTC_TIMESTAMP()""",(sn,))

def start(c,uid,finger,replace=False):
    c.execute('SELECT * FROM users WHERE user_id=%s FOR UPDATE',(uid,))
    user=c.fetchone()
    if not user or user.get('deleted_at'):
        raise HTTPException(404,'User not found')
    device_identity.ensure_ready(c,uid)
    if not user['active']:
        raise HTTPException(400,'Activate the profile before enrolling a fingerprint')
    sn=user['device_sn']
    if not sn:
        raise HTTPException(400,'Edit this profile and select its biometric device first')
    # Lock the device so only one person can occupy its scanner at a time.
    c.execute('SELECT serial FROM devices WHERE serial=%s FOR UPDATE',(sn,))
    if not c.fetchone():
        raise HTTPException(400,'Device is not registered')
    expire(c,sn)
    c.execute("SELECT id FROM device_commands WHERE device_sn=%s AND kind='enroll' AND state IN ('pending','sent') LIMIT 1",(sn,))
    if c.fetchone():
        raise HTTPException(409,'Another enrollment is in progress on this device. Wait for it to finish or expire.')
    c.execute("SELECT state FROM device_commands WHERE user_id=%s AND device_sn=%s AND kind='userinfo' ORDER BY id DESC LIMIT 1",(uid,sn))
    sync=c.fetchone()
    if not sync or sync['state'] not in ('pending','sent','confirmed'):
        raise HTTPException(409,'Save the profile with this device to retry registration first.')
    c.execute('SELECT finger_id FROM fingerprint_templates WHERE user_id=%s AND device_sn=%s AND finger_id=%s LIMIT 1',(uid,sn,finger))
    if c.fetchone() and not replace:
        raise HTTPException(409,'This finger slot already has a saved template. Select another slot.')
    try:
        Fernet(os.environ['BIOMETRIC_ENCRYPTION_KEY'].encode())
    except (KeyError,ValueError):
        raise HTTPException(503,'Biometric template encryption is not configured')
    pin=user.get('device_pin') or uid
    command=f'ENROLL_FP PIN={pin}\tFID={finger}\tRETRY=3\tOVERWRITE={int(replace)}'
    c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind,finger_id,expires_at) VALUES(%s,%s,%s,'enroll',%s,UTC_TIMESTAMP()+INTERVAL 3 MINUTE)",(uid,sn,command,finger))
    return {'id':c.lastrowid,'state':'pending','device_sn':sn,'finger_id':finger}

def status(c,uid):
    c.execute("""SELECT u.device_sn,d.last_seen,d.last_poll_at,
                TIMESTAMPDIFF(SECOND,d.last_poll_at,UTC_TIMESTAMP()) poll_age
                FROM users u LEFT JOIN devices d ON u.device_sn=d.serial WHERE u.user_id=%s""",(uid,))
    device=c.fetchone()
    if not device:
        raise HTTPException(404,'User not found')
    sn=device['device_sn']
    for key in ('last_seen','last_poll_at'):
        if device[key]:
            device[key]=device[key].replace(tzinfo=timezone.utc)
    c.execute("""SELECT id,device_sn,finger_id,state,result,created_at,sent_at,expires_at,command,
                 expires_at<UTC_TIMESTAMP() expired FROM device_commands
                 WHERE user_id=%s AND device_sn=%s AND kind='enroll' ORDER BY id DESC LIMIT 1""",(uid,sn))
    request=c.fetchone()
    if request and request.pop('expired') and request['state'] in ('pending','sent'):
        request['state']='expired'
    c.execute('SELECT device_sn,finger_id,format_name,received_at FROM fingerprint_templates WHERE user_id=%s AND device_sn=%s ORDER BY received_at DESC',(uid,sn))
    templates=c.fetchall()
    if request:
        replacing='OVERWRITE=1' in request.pop('command')
        request['message']=ERRORS.get(request['result'],'Device returned code '+str(request['result']) if request['state']=='failed' else '')
        if request['state']=='confirmed':
            saved=any(t['device_sn']==request['device_sn'] and t['finger_id']==request['finger_id'] and t['received_at']>=request['created_at'] for t in templates) if not replacing else False
            request['state']='template_saved' if saved else 'awaiting_template'
        for key in ('created_at','sent_at','expires_at'):
            if request[key]:
                request[key]=request[key].replace(tzinfo=timezone.utc)
    c.execute("""SELECT id,state,sent_at,result FROM device_commands WHERE user_id=%s
                 AND device_sn=%s AND kind='userinfo' ORDER BY id DESC LIMIT 1""",(uid,sn))
    registration=c.fetchone()
    if registration and registration['sent_at']:
        registration['sent_at']=registration['sent_at'].replace(tzinfo=timezone.utc)
    return {'request':request,'templates':templates,'registration':registration,'device':device}

def receive_template(c,sn,line,table):
    tag=line.split(' ',1)[0].upper()
    is_bio=tag=='BIODATA' or table.upper()=='BIODATA'
    if tag not in ('FP','FINGERTMP','BIODATA') and table.upper() not in ('FP','FINGERTMP','BIODATA'):
        return False
    content=line.split(' ',1)[1] if tag in ('FP','FINGERTMP','BIODATA') else line
    fields={k.lower():v for k,v in (part.split('=',1) for part in re.split(r'[\t ]+(?=[A-Za-z][A-Za-z0-9]*=)',content) if '=' in part)}
    if is_bio and fields.get('type')!='1':
        return True
    try:
        uid=fields['pin']
        fid=int(fields.get('no') if is_bio else fields['fid'])
        index=int(fields.get('index','0'))
        raw=base64.b64decode(fields['tmp'],validate=True)
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,24}',uid) or not 0<=fid<=9 or not 0<=index<=100 or not 1<=len(raw)<=65536:
            raise ValueError()
        if fields.get('valid','1') not in ('1','3'):
            return True
    except (KeyError,TypeError,ValueError):
        raise HTTPException(400,'Invalid fingerprint template record')
    uid=device_identity.resolve(c,uid)
    c.execute('SELECT user_id,deleted_at FROM users WHERE user_id=%s FOR UPDATE',(uid,))
    user=c.fetchone()
    if not user:
        raise HTTPException(409,'Register the user before uploading a fingerprint template')
    if user['deleted_at']:
        # A delayed device upload must not restore a deleted fingerprint.
        queue_removal(c,uid,sn)
        return True
    try:
        cipher=Fernet(os.environ['BIOMETRIC_ENCRYPTION_KEY'].encode())
    except (KeyError,ValueError):
        raise HTTPException(503,'Biometric template encryption is not configured')
    encrypted=cipher.encrypt(json.dumps(fields,separators=(',',':')).encode())
    fmt='BIODATA' if is_bio else 'FP'
    version=(fields.get('majorver','')+'.'+fields.get('minorver','')).strip('.')
    c.execute('''INSERT INTO fingerprint_templates(user_id,device_sn,finger_id,template_index,format_name,algorithm_version,encrypted_template,received_at)
        VALUES(%s,%s,%s,%s,%s,%s,%s,UTC_TIMESTAMP())
        ON DUPLICATE KEY UPDATE encrypted_template=VALUES(encrypted_template),algorithm_version=VALUES(algorithm_version),received_at=UTC_TIMESTAMP()''',(uid,sn,fid,index,fmt,version,encrypted))
    c.execute("""UPDATE device_commands SET state='template_saved' WHERE user_id=%s AND device_sn=%s
                 AND finger_id=%s AND kind='enroll' AND state='confirmed'""",(uid,sn,fid))
    return True

def request_template(c,uid,finger):
    device_identity.ensure_ready(c,uid)
    c.execute('SELECT device_sn FROM users WHERE user_id=%s AND deleted_at IS NULL FOR UPDATE',(uid,))
    user=c.fetchone()
    if not user or not user['device_sn']:
        raise HTTPException(400,'The user has no biometric device assigned')
    sn=user['device_sn']
    c.execute("""UPDATE device_commands SET state='expired' WHERE user_id=%s AND device_sn=%s
                 AND kind='template_query' AND state IN ('pending','sent')
                 AND created_at<UTC_TIMESTAMP()-INTERVAL 3 MINUTE""",(uid,sn))
    c.execute("SELECT state FROM device_commands WHERE user_id=%s AND device_sn=%s AND kind='enroll' AND finger_id=%s ORDER BY id DESC LIMIT 1",(uid,sn,finger))
    enrollment_row=c.fetchone()
    if not enrollment_row or enrollment_row['state'] not in ('confirmed','template_saved','awaiting_template'):
        raise HTTPException(409,'Complete fingerprint enrollment on the device first')
    c.execute("SELECT id,state FROM device_commands WHERE user_id=%s AND device_sn=%s AND kind='template_query' AND finger_id=%s AND state IN ('pending','sent') ORDER BY id DESC LIMIT 1",(uid,sn,finger))
    existing=c.fetchone()
    if existing:
        return {'id':existing['id'],'state':existing['state'],'device_sn':sn,'finger_id':finger}
    command=f"DATA QUERY FINGERTMP PIN={device_identity.wire_pin(c,uid)}\tFingerID={finger}"
    c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind,finger_id) VALUES(%s,%s,%s,'template_query',%s)",(uid,sn,command,finger))
    return {'id':c.lastrowid,'state':'pending','device_sn':sn,'finger_id':finger}

def acknowledged(c,row,result):
    if row['kind']=='userinfo' and result!='0':
        c.execute("""UPDATE device_commands SET state='failed',result='registration_failed'
                     WHERE kind IN ('enroll','template_sync') AND user_id=%s AND device_sn=%s AND state='pending'""",(row['user_id'],row['device_sn']))
    if row['kind']=='enroll' and result=='0':
        # Query only this person's selected finger if the device does not push it automatically.
        command=f"DATA QUERY FINGERTMP PIN={device_identity.wire_pin(c,row['user_id'])}\tFingerID={row['finger_id']}"
        c.execute("INSERT INTO device_commands(user_id,device_sn,command,kind,finger_id) VALUES(%s,%s,%s,'template_query',%s)",(row['user_id'],row['device_sn'],command,row['finger_id']))

