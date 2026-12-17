import base64,csv,hashlib,hmac,io,os,re,secrets,uuid

from datetime import date,datetime,timedelta,timezone

from pathlib import Path

from typing import Literal

from fastapi import FastAPI,Depends,HTTPException,Request,Response,Query

from fastapi.responses import FileResponse,JSONResponse,StreamingResponse

from fastapi.staticfiles import StaticFiles

from mysql.connector import Error,IntegrityError

from PIL import Image,UnidentifiedImageError

from pydantic import BaseModel,Field,model_validator

from database import database

import enrollment
import template_sync
import student_registry
import device_identity

import logging

logger=logging.getLogger("uvicorn.error")

app=FastAPI(title='Campus Registration')



@app.exception_handler(Error)

async def db_error(request,error):
    logger.error('Database request failed: %s',error)
    return JSONResponse(status_code=503,content={'detail':'Database unavailable. Please retry shortly.'})



@app.middleware('http')

async def headers(request,call_next):

    response=await call_next(request)

    response.headers['X-Content-Type-Options']='nosniff'

    response.headers['X-Frame-Options']='DENY'

    if request.url.path.startswith('/api'):

        response.headers['Cache-Control']='no-store'

    return response



def admin(request:Request):

    if request.method not in ('GET','HEAD') and request.headers.get('x-campus-request')!='1':

        raise HTTPException(403,'Invalid request')

    with database() as (_,c):

        c.execute('SELECT token_hash FROM admin_sessions WHERE token_hash=%s AND expires_at>UTC_TIMESTAMP()',(hashlib.sha256(request.cookies.get('campus_session','').encode()).hexdigest(),))

        if not c.fetchone():

            raise HTTPException(401,'Please sign in')



class Login(BaseModel):

    username:str=Field(max_length=100)

    password:str=Field(max_length=300)



@app.post('/api/login')

def login(data:Login,request:Request,response:Response):

    address=request.client.host if request.client else 'unknown'

    with database() as (_,c):

        c.execute('DELETE FROM login_attempts WHERE started_at<UTC_TIMESTAMP()-INTERVAL 15 MINUTE')

        c.execute('SELECT failures FROM login_attempts WHERE address=%s',(address,))

        attempt=c.fetchone()

        if attempt and attempt['failures']>=10:

            raise HTTPException(429,'Too many attempts. Try again in 15 minutes.')

    salt,expected=os.environ['ADMIN_PASSWORD_HASH'].split(':')

    actual=hashlib.pbkdf2_hmac('sha256',data.password.encode(),salt.encode(),600000).hex()

    if not (hmac.compare_digest(actual,expected) and hmac.compare_digest(data.username,os.getenv('ADMIN_USERNAME','admin'))):

        with database() as (_,c):

            c.execute('INSERT INTO login_attempts VALUES(%s,1,UTC_TIMESTAMP()) ON DUPLICATE KEY UPDATE failures=failures+1',(address,))

        raise HTTPException(401,'Incorrect username or password')

    token=secrets.token_urlsafe(40)

    with database() as (_,c):

        c.execute('DELETE FROM admin_sessions WHERE expires_at<UTC_TIMESTAMP()')

        c.execute('DELETE FROM login_attempts WHERE address=%s',(address,))

        c.execute('INSERT INTO admin_sessions VALUES(%s,%s)',(hashlib.sha256(token.encode()).hexdigest(),datetime.now(timezone.utc).replace(tzinfo=None)+timedelta(hours=8)))

    response.set_cookie('campus_session',token,httponly=True,samesite='strict',secure=os.getenv('COOKIE_SECURE')=='true',max_age=28800)

    return {'username':data.username}



@app.get('/api/session',dependencies=[Depends(admin)])

def session():

    return {'username':os.getenv('ADMIN_USERNAME','admin')}



@app.post('/api/logout',dependencies=[Depends(admin)])

def logout(request:Request,response:Response):

    with database() as (_,c):

        c.execute('DELETE FROM admin_sessions WHERE token_hash=%s',(hashlib.sha256(request.cookies.get('campus_session','').encode()).hexdigest(),))

    response.delete_cookie('campus_session')

    return {'ok':True}



class Person(BaseModel):

    user_id:str=Field(default='',pattern=r'^(|[A-Za-z0-9_-]{1,24})$')

    registration_number:str|None=Field(default='',max_length=80)

    name:str=Field(min_length=2,max_length=100)

    roll_number:str=Field(default='',max_length=80)

    person_type:Literal['student','teaching','non_teaching']='student'

    department:str=Field(min_length=1,max_length=100)

    designation:str=Field(default='',max_length=100)

    unique_id:str=Field(min_length=1,max_length=36)

    sims_id:str|None=None

    mobile:str=Field(default='',pattern=r'^[+0-9 ()-]{0,20}$')
    parent_mobile:str=Field(default='',pattern=r'^[+0-9 ()-]{0,20}$')
    mother_mobile:str=Field(default='',pattern=r'^[+0-9 ()-]{0,20}$')

    email:str=Field(default='',max_length=254)

    gender:Literal['','Female','Male','Other','Prefer not to say']=''

    joining_date:date|None=None

    card_number:str=Field(default='',pattern=r'^\d{0,20}$')

    residence:Literal['day_scholar','boys_hostel','girls_hostel']='day_scholar'
    room_number:str=Field(default='',max_length=30)

    active:bool=True

    photo:str|None=Field(default=None,max_length=2800000)

    device_sn:str|None=Field(default=None,max_length=50,pattern=r'^[a-zA-Z0-9_-]*$')
    sync_devices:list[str]|None=Field(default=None,max_length=200)
    railway_student_id:int|None=Field(default=None,gt=0)

    @model_validator(mode='after')

    def clean(self):

        for key in ['name','registration_number','roll_number','department','designation','email','room_number']:

            value=(getattr(self,key) or '').strip()

            if any(ord(ch)<32 for ch in value):

                raise ValueError('Fields cannot contain control characters')

            setattr(self,key,value)

        if not self.name or not self.department or not self.unique_id:

            raise ValueError('Name, department and unique ID are required')

        if self.person_type=='student':
            if not self.registration_number:
                raise ValueError('Student registration number is required')
            # Preserve the existing report/storage field without asking twice.
            self.roll_number=self.registration_number

        if self.person_type!='student' and not self.roll_number:

            raise ValueError('Employee ID is required')
        if self.person_type!='student' and not self.designation:
            raise ValueError('Designation or role is required for staff')

        if self.person_type!='student':

            self.registration_number=None

            self.residence='day_scholar'
        else:
            self.designation=''

        if self.person_type=='student' and self.residence in ('boys_hostel','girls_hostel'):
            if not self.room_number:
                raise ValueError('Room number is required for hostel students')
        else:
            self.room_number=''

        if not re.fullmatch(r'[A-Za-z0-9_-]{4,36}',self.unique_id):

            raise ValueError('Unique ID must contain 4 to 36 letters or numbers')

        if self.email and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',self.email):

            raise ValueError('Enter a valid email address')

        if self.person_type!='student' and self.user_id and self.user_id.isdigit():self.user_id=str(int(self.user_id))

        if self.user_id=='0':

            raise ValueError('Biometric ID must be greater than zero')

        if self.photo:

            try:

                raw=base64.b64decode(self.photo.split(',',1)[1],validate=True)

                if len(raw)>2000000:

                    raise ValueError()

                with Image.open(io.BytesIO(raw)) as image:

                    if image.width*image.height>20000000:

                        raise ValueError()

                    image.thumbnail((512,512))

                    out=io.BytesIO()

                    image.convert('RGB').save(out,format='JPEG',quality=85)

                    self.photo='data:image/jpeg;base64,'+base64.b64encode(out.getvalue()).decode()

            except (ValueError,IndexError,UnidentifiedImageError,OSError) as exc:

                raise ValueError('Upload a valid JPG or PNG photo under 2 MB') from exc

        return self



def queue(c,data):

    c.execute("""UPDATE device_commands SET state='superseded' WHERE user_id=%s

                 AND state IN ('pending','sent') AND kind IN ('enroll','template_query') AND (device_sn<>%s OR kind='enroll')""",

              (data.user_id, data.device_sn or ''))

    if not data.active:

        c.execute("UPDATE device_commands SET state='superseded' WHERE user_id=%s AND state IN ('pending','sent')", (data.user_id,))

    if data.sync_devices is not None:
        serials=set(data.sync_devices)
        for serial in serials:
            c.execute('SELECT serial FROM devices WHERE serial=%s',(serial,))
            if not c.fetchone():raise HTTPException(400,'Select an existing device for fingerprint delivery')
        c.execute('DELETE FROM user_device_access WHERE user_id=%s',(data.user_id,))
        for serial in serials:
            c.execute('INSERT INTO user_device_access(user_id,device_sn) VALUES(%s,%s)',(data.user_id,serial))
        c.execute("""UPDATE device_commands d SET state='superseded' WHERE d.user_id=%s
          AND d.kind IN ('template_sync','userinfo') AND d.state='pending' AND d.device_sn<>%s
          AND NOT EXISTS(SELECT 1 FROM user_device_access a WHERE a.user_id=d.user_id AND a.device_sn=d.device_sn)""",(data.user_id,data.device_sn or ''))

    if data.device_sn:

        c.execute('SELECT serial FROM devices WHERE serial=%s',(data.device_sn,))

        if not c.fetchone():

            raise HTTPException(400,'Choose a device that has connected to this server')

        c.execute("UPDATE device_commands SET state='superseded' WHERE user_id=%s AND device_sn=%s AND kind='userinfo' AND state IN ('pending','sent')",(data.user_id,data.device_sn))

        if not data.active:

            return

        pin=device_identity.wire_pin(c,data.user_id)
        command=f'DATA UPDATE USERINFO PIN={pin}\tName={data.name}\tPri=0'

        c.execute('INSERT INTO device_commands(user_id,device_sn,command) VALUES(%s,%s,%s)',(data.user_id,data.device_sn,command))



@app.post('/api/users',dependencies=[Depends(admin)],status_code=201)

def create_person(data:Person):

    values=data.model_dump(exclude={'sims_id','sync_devices'})

    values.update(role='0')

    try:

        with database() as (_,c):

            if data.person_type=='student':
                if not re.fullmatch(r'[A-Za-z0-9_-]{1,24}',data.registration_number):
                    raise HTTPException(400,'Device registration ID must contain 1–24 letters, numbers, hyphens or underscores')
                data.user_id=data.registration_number
                values['user_id']=data.user_id
            if not data.user_id:
                for _ in range(100):
                    c.execute('INSERT INTO biometric_pin_sequence VALUES(NULL)')
                    pin=str(c.lastrowid)
                    if len(pin)>9:raise HTTPException(409,'Numeric device PIN range is full')
                    c.execute('SELECT 1 FROM users WHERE user_id=%s',(pin,))
                    if not c.fetchone():break
                else:raise HTTPException(409,'Could not allocate a free device PIN')
                values['user_id']=pin
                data.user_id=pin

            c.execute('INSERT INTO users ('+','.join(values)+') VALUES ('+','.join(['%s']*len(values))+')',tuple(values.values()))

            record_id=c.lastrowid
            device_identity.reserve(c,data.user_id,data.user_id)

            sims_id='SIMS'+str(record_id).zfill(6)

            c.execute('UPDATE users SET sims_id=%s WHERE id=%s',(sims_id,record_id))
            student_registry.link(c,data.railway_student_id,sims_id,data)

            queue(c,data)

    except IntegrityError:

        raise HTTPException(409,'Biometric ID, unique ID, registration or roll/employee number already exists.')

    return {'unique_id':values['unique_id'],'sims_id':sims_id,'user_id':data.user_id,'sync':'pending' if data.device_sn and data.active else 'not_requested'}



@app.put('/api/users/{user_id}',dependencies=[Depends(admin)])

def update_person(user_id:str,data:Person):

    if data.user_id!=user_id:

        raise HTTPException(400,'Biometric ID cannot change because attendance is linked to it')

    values=data.model_dump(exclude={'user_id','sims_id','sync_devices'})

    try:

        with database() as (_,c):

            c.execute('SELECT user_id,sims_id,railway_student_id FROM users WHERE user_id=%s AND deleted_at IS NULL FOR UPDATE',(user_id,))

            previous=c.fetchone()
            if not previous:

                raise HTTPException(404,'User not found')
            device_identity.ensure_ready(c,user_id)

            source_id=data.railway_student_id or previous['railway_student_id']
            if previous['railway_student_id'] and source_id!=previous['railway_student_id']:
                raise HTTPException(409,'An existing source-student link cannot be reassigned')
            values['railway_student_id']=source_id
            student_registry.link(c,source_id,previous['sims_id'],data)

            c.execute('UPDATE users SET '+','.join(k+'=%s' for k in values)+' WHERE user_id=%s',(*values.values(),user_id))

            queue(c,data)

    except IntegrityError:

        raise HTTPException(409,'Registration or roll/employee number already exists')

    return {'ok':True}



@app.get('/api/users/{user_id}',dependencies=[Depends(admin)])

def person(user_id:str,refresh_source:bool=False):

    with database() as (_,c):

        c.execute('SELECT * FROM users WHERE user_id=%s AND deleted_at IS NULL',(user_id,))

        row=c.fetchone()

        if row:
            c.execute('SELECT device_sn FROM user_device_access WHERE user_id=%s ORDER BY device_sn',(user_id,))
            row['sync_devices']=[item['device_sn'] for item in c.fetchall()]
            if refresh_source:
                row=student_registry.refresh_profile(c,row)

    if not row:

        raise HTTPException(404,'User not found')

    return row


@app.get('/api/student-registry',dependencies=[Depends(admin)])
def find_registry_student(q:str=Query(default='',max_length=120)):
    with database() as (_,c):
        return {'items':student_registry.lookup(c,q)}

@app.get('/api/staff-registry',dependencies=[Depends(admin)])
def find_registry_staff(q:str=Query(default='',max_length=120),person_type:Literal['teaching','non_teaching']='teaching'):
    with database() as (_,c):
        return {'items':student_registry.staff_lookup(c,q,person_type)}

@app.get('/api/profile-lookup',dependencies=[Depends(admin)])
def find_biometric_profile(q:str=Query(default='',min_length=3,max_length=120),person_type:Literal['student','teaching','non_teaching']='student'):
    term=q.strip()
    if len(term)<3:raise HTTPException(400,'Enter at least 3 characters')
    with database() as (_,c):
        c.execute('''SELECT user_id linked_user_id,sims_id linked_sims_id,name,registration_number,
          roll_number,unique_id,department,person_type,deleted_at IS NOT NULL deleted
          FROM users WHERE person_type=%s AND (registration_number=%s OR roll_number=%s
          OR unique_id=%s OR sims_id=%s OR name LIKE %s) ORDER BY id DESC LIMIT 20''',
          (person_type,term,term,term,term,'%'+term+'%'))
        return {'items':c.fetchall()}

@app.post('/api/users/{user_id}/retrieve',dependencies=[Depends(admin)])
def retrieve_person(user_id:str):
    with database() as (_,c):
        c.execute('SELECT * FROM users WHERE user_id=%s FOR UPDATE',(user_id,))
        user=c.fetchone()
        if not user:raise HTTPException(404,'Linked biometric profile not found')
        if user['deleted_at']:
            c.execute("SELECT id FROM device_commands WHERE user_id=%s AND kind='user_delete' AND state<>'confirmed' LIMIT 1",(user_id,))
            if c.fetchone():
                raise HTTPException(409,'Device removal is still pending or failed. Open User directory → Deleted profiles → Removal status and complete removal before retrieving this profile.')
            # Keep the identity/history. Never resurrect erased templates or old access grants.
            c.execute('UPDATE users SET deleted_at=NULL,active=0,device_sn=NULL WHERE user_id=%s',(user_id,))
        return {'user_id':user_id,'sims_id':user['sims_id'],'restored':bool(user['deleted_at'])}

@app.get('/api/users/{user_id}/device-id',dependencies=[Depends(admin)])
def device_id_status(user_id:str):
    with database() as (_,c):return device_identity.status(c,user_id)

@app.post('/api/users/{user_id}/device-id',dependencies=[Depends(admin)])
def migrate_device_id(user_id:str):
    with database() as (_,c):return device_identity.start(c,user_id)

@app.post('/api/users/{user_id}/device-id/retry',dependencies=[Depends(admin)])
def retry_device_id(user_id:str):
    with database() as (_,c):
        c.execute('SELECT user_id FROM users WHERE user_id=%s AND deleted_at IS NULL FOR UPDATE',(user_id,))
        if not c.fetchone():raise HTTPException(404,'User not found')
        c.execute("""UPDATE device_commands SET state='pending',result=NULL,sent_at=NULL WHERE user_id=%s
          AND kind IN ('pin_profile','pin_template','pin_delete')
          AND (state='failed' OR (state='sent' AND sent_at<UTC_TIMESTAMP()-INTERVAL 2 MINUTE))""",(user_id,))
        return device_identity.status(c,user_id)


def removal_status(c,user_id):
    c.execute('SELECT deleted_at FROM users WHERE user_id=%s',(user_id,))
    user=c.fetchone()
    if not user or not user['deleted_at']:
        raise HTTPException(404,'Deleted profile not found')
    c.execute("""SELECT d.id,d.device_sn,v.nickname,d.state,d.result,d.sent_at,
      TIMESTAMPDIFF(SECOND,v.last_poll_at,UTC_TIMESTAMP()) poll_age
      FROM device_commands d LEFT JOIN devices v ON v.serial=d.device_sn
      WHERE d.user_id=%s AND d.kind='user_delete' ORDER BY d.device_sn""",(user_id,))
    devices=c.fetchall()
    for row in devices:
        if row['sent_at']:row['sent_at']=row['sent_at'].replace(tzinfo=timezone.utc)
    return {'user_id':user_id,'devices':devices,'complete':all(d['state']=='confirmed' for d in devices),
            'deleted_at':user['deleted_at'].replace(tzinfo=timezone.utc)}


@app.delete('/api/users/{user_id}',dependencies=[Depends(admin)],status_code=202)
def delete_person(user_id:str):
    with database() as (_,c):
        c.execute('SELECT user_id,device_sn,deleted_at FROM users WHERE user_id=%s FOR UPDATE',(user_id,))
        user=c.fetchone()
        if not user:raise HTTPException(404,'User not found')
        if not user['deleted_at']:
            # Include former destinations, not just currently selected machines.
            c.execute('''SELECT device_sn FROM device_commands WHERE user_id=%s
              UNION SELECT device_sn FROM fingerprint_templates WHERE user_id=%s
              UNION SELECT device_sn FROM user_device_access WHERE user_id=%s
              UNION SELECT device_sn FROM attendance_logs WHERE user_id=%s''',(user_id,)*4)
            serials={r['device_sn'] for r in c.fetchall() if r['device_sn']}
            if user['device_sn']:serials.add(user['device_sn'])
            c.execute("UPDATE users SET deleted_at=UTC_TIMESTAMP(),active=0,photo=NULL WHERE user_id=%s",(user_id,))
            c.execute("UPDATE device_commands SET state='superseded' WHERE user_id=%s AND state IN ('pending','sent','held')",(user_id,))
            c.execute('DELETE FROM user_device_access WHERE user_id=%s',(user_id,))
            c.execute('DELETE FROM fingerprint_templates WHERE user_id=%s',(user_id,))
            # Erase encrypted copies in old delivery jobs as well as the template table.
            c.execute("UPDATE device_commands SET command='removed',state='superseded',result='profile_deleted' WHERE user_id=%s AND kind IN ('template_sync','pin_template')",(user_id,))
            for serial in sorted(serials):enrollment.queue_removal(c,user_id,serial)
            logger.info('Profile deletion queued user_id=%s devices=%s',user_id,len(serials))
        return removal_status(c,user_id)


@app.get('/api/users/{user_id}/deletion',dependencies=[Depends(admin)])
def deletion_status(user_id:str):
    with database() as (_,c):return removal_status(c,user_id)


@app.post('/api/users/{user_id}/deletion/retry',dependencies=[Depends(admin)])
def retry_deletion(user_id:str):
    with database() as (_,c):
        c.execute('SELECT deleted_at FROM users WHERE user_id=%s FOR UPDATE',(user_id,))
        user=c.fetchone()
        if not user or not user['deleted_at']:raise HTTPException(404,'Deleted profile not found')
        c.execute("UPDATE device_commands SET state='pending',result=NULL,sent_at=NULL WHERE user_id=%s AND kind='user_delete' AND state='failed'",(user_id,))
        return removal_status(c,user_id)



@app.get('/api/users',dependencies=[Depends(admin)])

def people(q:str='',department:str='',residence:str='',person_type:str='',active:str='',page:int=1,deleted:bool=False):

    conditions,args=['deleted_at IS NOT NULL' if deleted else 'deleted_at IS NULL'],[]

    if q:

        conditions.append('(name LIKE %s OR user_id LIKE %s OR registration_number LIKE %s OR roll_number LIKE %s OR unique_id LIKE %s OR sims_id LIKE %s)')

        args+=['%'+q+'%']*6

    for key,value in [('department',department),('residence',residence),('person_type',person_type),('active',active)]:

        if value!='':

            conditions.append(key+'=%s')

            args.append(value)

    where=' AND '.join(conditions)

    with database() as (_,c):

        c.execute('SELECT COUNT(*) total FROM users WHERE '+where,args)

        total=c.fetchone()['total']

        c.execute('SELECT id,user_id,name,registration_number,roll_number,unique_id,sims_id,person_type,department,designation,residence,active,device_sn,deleted_at,(SELECT state FROM device_commands d WHERE d.user_id=users.user_id AND d.device_sn=users.device_sn AND d.kind="userinfo" ORDER BY d.id DESC LIMIT 1) sync_state FROM users WHERE '+where+' ORDER BY id DESC LIMIT 20 OFFSET %s',(*args,max(page-1,0)*20))

        return {'items':c.fetchall(),'total':total}



@app.get('/api/overview',dependencies=[Depends(admin)])

def overview():

    with database() as (_,c):

        c.execute("SELECT COUNT(*) total,COALESCE(SUM(person_type='student'),0) students,COALESCE(SUM(residence IN ('boys_hostel','girls_hostel')),0) hostel,COALESCE(SUM(active=1),0) active FROM users WHERE deleted_at IS NULL")

        stats=c.fetchone()

        c.execute("SELECT department,COUNT(*) total FROM users WHERE deleted_at IS NULL AND department IS NOT NULL AND department<>'' GROUP BY department ORDER BY department")

        departments=c.fetchall()

        c.execute('SELECT serial,nickname,last_seen,last_poll_at,attendance_mode,TIMESTAMPDIFF(SECOND,last_poll_at,UTC_TIMESTAMP()) poll_age FROM devices ORDER BY last_seen DESC')

        devices=c.fetchall()

        for device in devices:

            if device['last_poll_at']:

                device['last_poll_at']=device['last_poll_at'].replace(tzinfo=timezone.utc)

            if device['last_seen']:

                device['last_seen']=device['last_seen'].replace(tzinfo=timezone.utc)

        c.execute('SELECT COUNT(DISTINCT a.user_id) total FROM attendance_logs a LEFT JOIN users u ON a.user_id=u.user_id WHERE u.id IS NULL')

        stats['unmatched']=c.fetchone()['total']

        return {'stats':stats,'departments':departments,'devices':devices}



EVENTS={0:'Check-in',1:'Check-out',2:'Break-out',3:'Break-in',4:'Overtime-in',5:'Overtime-out'}

def classify_event(device,status,mode=None):
    if mode=='checkin':return 'Check-in'
    if mode=='checkout':return 'Check-out'

    entry={x.strip() for x in os.getenv('CHECKIN_DEVICE_SERIALS','').split(',') if x.strip()}

    exit={x.strip() for x in os.getenv('CHECKOUT_DEVICE_SERIALS','').split(',') if x.strip()}

    if device in entry and device not in exit:return 'Check-in'

    if device in exit and device not in entry:return 'Check-out'

    return EVENTS.get(status,'Unknown ('+str(status)+')')



@app.get('/api/attendance',dependencies=[Depends(admin)])

def attendance(start:date,end:date,department:str='',residence:str='',user_id:str='',format:str='json'):

    if end<start or (end-start).days>366:

        raise HTTPException(400,'Choose a valid date range of up to 366 days')

    if format not in ('json','csv','xlsx'):

        raise HTTPException(400,'Supported export formats are CSV and Excel')

    conditions,args=['a.punch_time>=%s','a.punch_time<%s'],[start,end+timedelta(days=1)]

    for key,value in [('u.department',department),('u.residence',residence),('a.user_id',user_id)]:

        if value:

            conditions.append(key+'=%s')

            args.append(value)

    with database() as (_,c):

        c.execute('SELECT a.user_id,u.name,u.roll_number,u.department,u.residence,a.punch_time,a.status,a.verify_mode,a.device_sn,a.event_type FROM attendance_logs a LEFT JOIN users u ON u.user_id=a.user_id WHERE '+' AND '.join(conditions)+' ORDER BY a.punch_time DESC LIMIT 50001',args)

        rows=c.fetchall()

    if len(rows)>50000:

        raise HTTPException(400,'Over 50,000 punches. Narrow the filters.')

    for row in rows:

        row['event']=row['event_type'] or EVENTS.get(row['status'],'Unknown ('+str(row['status'])+')')

        row['name']=row['name'] or 'Unregistered user'

    if format=='json':

        return {'items':rows[:1000],'total':len(rows),'display_limit':1000}

    columns=['user_id','name','roll_number','department','residence','punch_time','status','event','verify_mode','device_sn']

    def safe(value):

        text=str(value) if value is not None else ''

        return "'"+text if text.startswith(('=','+','-','@','\t','\r')) else text

    if format=='csv':

        output=io.StringIO()

        writer=csv.writer(output)

        writer.writerow(columns)

        writer.writerows([[safe(r[k]) for k in columns] for r in rows])

        payload=io.BytesIO(('\ufeff'+output.getvalue()).encode())

        media='text/csv'

    else:

        from openpyxl import Workbook

        wb=Workbook()

        sheet=wb.active

        sheet.title='Attendance'

        sheet.append(columns)

        for row in rows:

            sheet.append([safe(row[k]) for k in columns])

        sheet.freeze_panes='A2'

        sheet.auto_filter.ref=sheet.dimensions
        sheet.oddFooter.center.text='sircrrcoestd.in | Developed by CSE-Cyber Security'

        payload=io.BytesIO()

        wb.save(payload)

        payload.seek(0)

        media='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'

    return StreamingResponse(payload,media_type=media,headers={'Content-Disposition':f'attachment; filename="attendance-{start}-{end}.{format}"'})



def build_presence_rows(logs):
    grouped={}
    open_exits={}
    for row in sorted(logs,key=lambda item:(item['user_id'],item['punch_time'],item['id'])):
        key=(row['user_id'],row['punch_time'].date())
        if key not in grouped:
            grouped[key]={'user_id':row['user_id'],'name':row['name'] or 'Unregistered user',
                'roll_number':row['roll_number'] or '', 'department':row['department'] or '',
                'residence':row['residence'] or '', 'date':row['punch_time'].date(),
                'check_in':None,'check_out':None,'outside_minutes':0,'open_exit':None,
                'checkin_count':0,'checkout_count':0}
        record=grouped[key]
        event=row['event_type'] or EVENTS.get(row['status'],'Unknown ('+str(row['status'])+')')
        stamp=row['punch_time']
        if event=='Check-out':
            record['check_out']=stamp
            record['checkout_count']+=1
            if row['user_id'] not in open_exits:
                open_exits[row['user_id']]=(stamp,record)
        elif event=='Check-in':
            record['checkin_count']+=1
            if record['check_in'] is None:
                record['check_in']=stamp
            prior=open_exits.pop(row['user_id'],None)
            if prior and stamp>=prior[0]:
                prior[1]['outside_minutes']+=round((stamp-prior[0]).total_seconds()/60)
    result=[]
    for row in grouped.values():
        row['unmatched_checkout']=any(prior[1] is row for prior in open_exits.values())
        row.pop('open_exit')
        minutes=row.pop('outside_minutes')
        row['outside_time']=f'{minutes//60:02d}:{minutes%60:02d}'
        result.append(row)
    return result

@app.get('/api/presence',dependencies=[Depends(admin)])
def presence(start:date,end:date,department:str='',residence:str='',user_id:str='',format:str='json'):
    if end<start or (end-start).days>366:raise HTTPException(400,'Choose a valid date range of up to 366 days')
    if format not in ('json','csv','xlsx'):raise HTTPException(400,'Unsupported format')
    conditions=['a.punch_time >= %s','a.punch_time < %s']
    args=[start,end+timedelta(days=2)]
    for field,value in [('u.department',department),('u.residence',residence),('a.user_id',user_id)]:
        if value:conditions.append(field+'=%s');args.append(value)
    with database() as (_,c):
        c.execute('SELECT a.id,a.user_id,u.name,u.roll_number,u.department,u.residence,a.punch_time,a.status,a.device_sn,a.event_type FROM attendance_logs a LEFT JOIN users u ON u.user_id=a.user_id WHERE '+' AND '.join(conditions)+' ORDER BY a.user_id,a.punch_time,a.id LIMIT 50001',args)
        logs=c.fetchall()
    if len(logs)>50000:raise HTTPException(400,'Narrow the range to fewer than 50,000 punches')
    rows=[row for row in build_presence_rows(logs) if start<=row['date']<=end]
    rows.sort(key=lambda r:(r['date'],r['user_id']),reverse=True)
    if format=='json':return {'items':rows[:1000],'total':len(rows)}
    columns=['date','user_id','name','roll_number','department','residence','check_in','check_out','outside_time','unmatched_checkout','checkin_count','checkout_count']
    def cell(value):
        result=str(value) if value is not None else ''
        return "'"+result if result.startswith(('=','+','-','@')) else result
    if format=='csv':
        output=io.StringIO();writer=csv.writer(output)
        writer.writerow(columns)
        writer.writerows([[cell(row[k]) for k in columns] for row in rows])
        data=io.BytesIO(('\ufeff'+output.getvalue()).encode())
        media='text/csv'
    else:
        from openpyxl import Workbook
        book=Workbook();sheet=book.active;sheet.title='Daily attendance'
        sheet.append(columns)
        for row in rows:sheet.append([cell(row[k]) for k in columns])
        sheet.freeze_panes='A2';sheet.auto_filter.ref=sheet.dimensions
        sheet.oddFooter.center.text='sircrrcoestd.in | Developed by CSE-Cyber Security'
        data=io.BytesIO();book.save(data);data.seek(0)
        media='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    return StreamingResponse(data,media_type=media,headers={'Content-Disposition':f'attachment; filename="presence-{start}-{end}.{format}"'})

def device_seen(c,sn):

    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,50}',sn):

        raise HTTPException(400,'Device serial is required')

    allowed=os.getenv('DEVICE_SERIALS','')

    if allowed and sn not in allowed.split(','):

        raise HTTPException(403,'Unknown device')

    c.execute('INSERT INTO devices(serial) VALUES(%s) ON DUPLICATE KEY UPDATE last_seen=CURRENT_TIMESTAMP',(sn,))



@app.get('/iclock/cdata')

def handshake(SN:str=''):

    with database() as (_,c):

        device_seen(c,SN)

    return Response(f'GET OPTION FROM: {SN}\nStamp=0\nOpStamp=0\nErrorDelay=60\nDelay=10\nTransTimes=00:00;14:05\nTransInterval=1\nTransFlag=1101111000\nRealtime=1\nEncrypt=0\n',media_type='text/plain')



@app.post('/iclock/cdata')

async def receive(request:Request,SN:str='',table:str=''):

    body=await request.body()

    if len(body)>5000000:

        raise HTTPException(413,'Payload too large')

    with database() as (_,c):

        device_seen(c,SN)

        c.execute('SELECT attendance_mode FROM devices WHERE serial=%s FOR UPDATE',(SN,))

        device_mode=c.fetchone()['attendance_mode']

        for line in body.decode('utf-8',errors='replace').strip().splitlines():

            if enrollment.receive_template(c,SN,line,table):

                continue

            if table=='ATTLOG':

                parts=line.split('\t')

                if len(parts)<2:

                    raise HTTPException(400,'Invalid attendance record')

                try:

                    stamp=datetime.fromisoformat(parts[1].strip())

                    status=int(parts[2]) if len(parts)>2 else 0

                    mode=int(parts[3]) if len(parts)>3 else 0

                except ValueError:

                    raise HTTPException(400,'Invalid attendance timestamp or event code')

                uid=device_identity.resolve(c,parts[0].strip())

                c.execute('SELECT id FROM attendance_logs WHERE user_id=%s AND punch_time=%s AND device_sn=%s AND status=%s AND verify_mode=%s LIMIT 1',(uid,stamp,SN,status,mode))

                if not c.fetchone():

                    event_type=classify_event(SN,status,device_mode)
                    c.execute('INSERT INTO attendance_logs(user_id,punch_time,status,verify_mode,device_sn,event_type) VALUES(%s,%s,%s,%s,%s,%s)',(uid,stamp,status,mode,SN,event_type))

            elif table in ('OPERLOG','USERINFO') and not line.startswith('OPLOG '):

                fields=dict(item.split('=',1) for item in line.removeprefix('USER ').split('\t') if '=' in item)

                if fields.get('PIN'):

                    fields['PIN']=device_identity.resolve(c,fields['PIN'])

                    c.execute('SELECT deleted_at FROM users WHERE user_id=%s FOR UPDATE',(fields['PIN'],))
                    existing=c.fetchone()
                    if existing and existing['deleted_at']:
                        enrollment.queue_removal(c,fields['PIN'],SN)
                        continue

                    c.execute('INSERT IGNORE INTO users(user_id,name,role,card_number,unique_id,device_sn) VALUES(%s,%s,%s,%s,%s,%s)',(fields['PIN'],fields.get('Name',''),fields.get('Pri','0'),fields.get('Card',''),str(uuid.uuid4()),SN))

    return Response('OK',media_type='text/plain')



@app.get('/iclock/getrequest')

def commands(SN:str=''):

    with database() as (_,c):

        device_seen(c,SN)

        c.execute("UPDATE devices SET last_poll_at=UTC_TIMESTAMP() WHERE serial=%s",(SN,))

        enrollment.expire(c,SN)
        device_identity.advance(c,SN)
        template_sync.prepare(c,SN)

        # A scan must never be delivered in the same poll as an unconfirmed profile.

        c.execute("""SELECT d.* FROM device_commands d

                     WHERE d.device_sn=%s AND (d.state='pending' OR

                     (d.state='sent' AND d.kind IN ('userinfo','user_delete','pin_profile','pin_delete') AND d.sent_at<UTC_TIMESTAMP()-INTERVAL 60 SECOND))

                     AND (d.kind='user_delete' OR EXISTS(SELECT 1 FROM users live
                       WHERE live.user_id=d.user_id AND live.deleted_at IS NULL))

                     AND (d.kind IN ('user_delete','pin_profile','pin_template','pin_delete') OR NOT EXISTS(
                       SELECT 1 FROM device_commands migration WHERE migration.user_id=d.user_id
                       AND migration.kind IN ('pin_profile','pin_template','pin_delete') AND migration.state IN ('pending','sent','failed','held')))

                     AND (d.kind<>'pin_template' OR (SELECT p.state FROM device_commands p
                       WHERE p.user_id=d.user_id AND p.device_sn=d.device_sn AND p.kind='pin_profile'
                       ORDER BY p.id DESC LIMIT 1)='confirmed')
                     AND (d.kind<>'pin_delete' OR NOT EXISTS(SELECT 1 FROM device_commands p
                       WHERE p.user_id=d.user_id AND p.device_sn=d.device_sn AND p.kind IN ('pin_profile','pin_template')
                       AND p.state NOT IN ('confirmed','superseded')))

                     AND (d.kind<>'enroll' OR (d.expires_at>=UTC_TIMESTAMP() AND

                       (SELECT r.state FROM device_commands r WHERE r.device_sn=d.device_sn

                        AND r.user_id=d.user_id AND r.kind='userinfo' ORDER BY r.id DESC LIMIT 1)='confirmed'))

                     AND (d.kind<>'template_sync' OR (
                       EXISTS(SELECT 1 FROM users u WHERE u.user_id=d.user_id AND u.active=1)
                       AND EXISTS(SELECT 1 FROM user_device_access a WHERE a.user_id=d.user_id AND a.device_sn=d.device_sn)
                       AND (SELECT p.state FROM device_commands p WHERE p.user_id=d.user_id
                         AND p.device_sn=d.device_sn AND p.kind='userinfo' ORDER BY p.id DESC LIMIT 1)='confirmed'))
                     AND (d.kind<>'userinfo' OR EXISTS(SELECT 1 FROM users u WHERE u.user_id=d.user_id
                       AND (u.device_sn=d.device_sn OR EXISTS(SELECT 1 FROM user_device_access a
                         WHERE a.user_id=d.user_id AND a.device_sn=d.device_sn))))
                     ORDER BY (d.kind='user_delete') DESC,d.id LIMIT 20 FOR UPDATE""",(SN,))

        rows=c.fetchall()

        for row in rows:
            if row['kind']=='pin_template':
                c.execute('SELECT device_sn FROM users WHERE user_id=%s',(row['user_id'],))
                source=c.fetchone()
                if source and source['device_sn']!=SN and not template_sync.authorized(c,SN):
                    row['withheld']=True
                    continue
            if row['kind']=='template_sync' and not template_sync.authorized(c,SN):
                row['withheld']=True
                continue
            row['command']=template_sync.deliver(row)

            c.execute("UPDATE device_commands SET state='sent',sent_at=UTC_TIMESTAMP() WHERE id=%s",(row['id'],))

            logger.info("Device command sent serial=%s command_id=%s kind=%s",SN,row['id'],row['kind'])

    return Response('\n'.join(f"C:{r['id']}:{r['command']}" for r in rows if not r.get('withheld')) or 'OK',media_type='text/plain')



@app.post('/iclock/devicecmd')

async def acknowledgement(request:Request,SN:str=''):

    from urllib.parse import parse_qs

    body=(await request.body()).decode()

    with database() as (_,c):

        device_seen(c,SN)

        for line in body.splitlines():

            fields=parse_qs(line)

            if 'ID' in fields and 'Return' in fields:

                result=fields['Return'][0]

                c.execute("SELECT * FROM device_commands WHERE id=%s AND device_sn=%s AND state='sent' FOR UPDATE",(fields['ID'][0],SN))

                command=c.fetchone()

                if command:

                    c.execute("UPDATE device_commands SET state=%s,result=%s WHERE id=%s",('confirmed' if result=='0' else 'failed',result[:100],command['id']))

                    enrollment.acknowledged(c,command,result)
                    device_identity.acknowledged(c,command,result)

                    logger.info("Device command acknowledged serial=%s command_id=%s kind=%s result=%s",SN,command['id'],command['kind'],result)

    return Response('OK',media_type='text/plain')



if Path('dist/assets').exists():

    app.mount('/assets',StaticFiles(directory='dist/assets'),name='assets')

@app.get('/college-logo.png')

def logo():

    return FileResponse('public/college-logo.png')



@app.get('/')

def frontend():

    if not Path('dist/index.html').exists():

        raise HTTPException(503,'Build the frontend with npm run build first')

    return FileResponse('dist/index.html')





class EnrollmentRequest(BaseModel):

    finger_id:int=Field(default=0,ge=0,le=9)
    replace:bool=False



@app.post('/api/users/{user_id}/enrollment',dependencies=[Depends(admin)],status_code=202)

def enroll_fingerprint(user_id:str,data:EnrollmentRequest):

    try:

        with database() as (_,c):

            result=enrollment.start(c,user_id,data.finger_id,data.replace)

        logger.info("Enrollment queued user_id=%s command_id=%s",user_id,result['id'])

        return result

    except HTTPException as error:

        logger.warning("Enrollment refused user_id=%s reason=%s",user_id,error.detail)

        raise



@app.get('/api/users/{user_id}/enrollment',dependencies=[Depends(admin)])

def enrollment_status(user_id:str):

    with database() as (_,c):

        return enrollment.status(c,user_id)

@app.post('/api/users/{user_id}/enrollment/upload',dependencies=[Depends(admin)],status_code=202)
def request_template_upload(user_id:str,data:EnrollmentRequest):
    try:
        with database() as (_,c):
            result=enrollment.request_template(c,user_id,data.finger_id)
        logger.info("Template upload requested user_id=%s command_id=%s",user_id,result['id'])
        return result
    except HTTPException as error:
        logger.warning("Template upload refused user_id=%s reason=%s",user_id,error.detail)
        raise



class DeviceMode(BaseModel):
    mode:Literal['device_status','checkin','checkout']

class TemplateSyncSettings(BaseModel):
    enabled:bool

@app.put('/api/devices/{serial}/template-sync',dependencies=[Depends(admin)])
def configure_template_sync(serial:str,data:TemplateSyncSettings):
    if not data.enabled and serial in {s.strip() for s in os.getenv('TEMPLATE_SYNC_DEVICE_SERIALS','').split(',')}:
        raise HTTPException(409,'Remove this serial from TEMPLATE_SYNC_DEVICE_SERIALS on the server before disabling it here')
    with database() as (_,c):
        c.execute('SELECT serial FROM devices WHERE serial=%s FOR UPDATE',(serial,))
        if not c.fetchone():raise HTTPException(404,'Device not found')
        c.execute('UPDATE devices SET template_sync_enabled=%s WHERE serial=%s',(data.enabled,serial))
        logger.info('Template synchronization authorization serial=%s enabled=%s',serial,data.enabled)
    return {'enabled':data.enabled}

@app.get('/api/devices/{serial}/template-sync',dependencies=[Depends(admin)])
def device_template_sync(serial:str):
    with database() as (_,c):
        enabled=template_sync.authorized(c,serial)
        c.execute('''SELECT template_sync_checked_at,TIMESTAMPDIFF(SECOND,last_poll_at,UTC_TIMESTAMP()) poll_age,
          TIMESTAMPDIFF(SECOND,template_sync_checked_at,UTC_TIMESTAMP()) check_age FROM devices WHERE serial=%s''',(serial,))
        receiver=c.fetchone()
        if not receiver:raise HTTPException(404,'Device not found')
        c.execute("""SELECT f.user_id FROM fingerprint_templates f JOIN users u
          ON u.user_id=f.user_id AND u.device_sn=f.device_sn WHERE u.active=1
          AND f.device_sn<>%s AND f.format_name='FP' AND f.template_index=0
          AND EXISTS(SELECT 1 FROM user_device_access a WHERE a.user_id=f.user_id AND a.device_sn=%s)""",(serial,serial))
        pilot={s.strip() for s in os.getenv('TEMPLATE_SYNC_USER_IDS','').split(',') if s.strip()}
        eligible=sum(not pilot or r['user_id'] in pilot for r in c.fetchall())
        c.execute("""SELECT d.user_id,u.name,d.finger_id,d.state,d.result
          FROM device_commands d LEFT JOIN users u ON u.user_id=d.user_id
          WHERE d.device_sn=%s AND d.kind='template_sync'
          AND NOT EXISTS(SELECT 1 FROM device_commands n WHERE n.user_id=d.user_id
            AND n.device_sn=d.device_sn AND n.finger_id=d.finger_id
            AND n.kind='template_sync' AND n.id>d.id)
          ORDER BY d.id DESC""",(serial,))
        items=c.fetchall()
        counts={state:sum(r['state']==state for r in items) for state in ('pending','sent','confirmed','failed')}
        state,message=template_sync.progress(enabled,eligible,counts,receiver['poll_age'],receiver['check_age'])
        checked=receiver['template_sync_checked_at']
        return {'enabled':enabled,'counts':counts,'items':items[:100], 'eligible':eligible,
          'status':state,'message':message,'last_sync_check':checked.replace(tzinfo=timezone.utc) if checked else None}

@app.post('/api/devices/{serial}/template-sync/retry',dependencies=[Depends(admin)])
def retry_template_sync(serial:str):
    with database() as (_,c):
        c.execute('SELECT serial FROM devices WHERE serial=%s FOR UPDATE',(serial,))
        if not c.fetchone():raise HTTPException(404,'Device not found')
        if not template_sync.authorized(c,serial):raise HTTPException(409,'Enable template synchronization first')
        c.execute("""UPDATE device_commands SET state='superseded' WHERE device_sn=%s
          AND kind='template_sync' AND state='failed'""",(serial,))
        c.execute("""UPDATE device_commands p SET state='pending',result=NULL,sent_at=NULL
          WHERE p.device_sn=%s AND p.kind='userinfo' AND p.state='failed'
          AND EXISTS(SELECT 1 FROM fingerprint_templates f JOIN users u ON u.user_id=f.user_id
            AND u.device_sn=f.device_sn WHERE f.user_id=p.user_id AND u.active=1)""",(serial,))
    return {'message':'Failed deliveries will be retried on the next device poll'}

@app.get('/api/users/{user_id}/template-sync',dependencies=[Depends(admin)])
def template_sync_status(user_id:str):
    with database() as (_,c):
        c.execute("""SELECT d.id,d.device_sn,d.finger_id,d.state,d.result,d.created_at,d.sent_at
          FROM device_commands d WHERE d.user_id=%s AND d.kind='template_sync'
          AND NOT EXISTS(SELECT 1 FROM device_commands newer WHERE newer.user_id=d.user_id
            AND newer.device_sn=d.device_sn AND newer.finger_id=d.finger_id
            AND newer.kind='template_sync' AND newer.id>d.id) ORDER BY d.device_sn,d.finger_id""",(user_id,))
        return {'items':c.fetchall()}

class DeviceCreate(BaseModel):
    serial:str=Field(min_length=1,max_length=50,pattern=r'^[a-zA-Z0-9_-]+$')
    mode:Literal['device_status','checkin','checkout']='device_status'
    nickname:str=Field(default='',max_length=80,pattern=r'^[^\x00-\x1f\x7f]*$')

class DeviceName(BaseModel):
    nickname:str=Field(max_length=80,pattern=r'^[^\x00-\x1f\x7f]*$')

@app.put('/api/devices/{serial}/name',dependencies=[Depends(admin)])
def rename_device(serial:str,data:DeviceName):
    with database() as (_,c):
        c.execute('SELECT serial FROM devices WHERE serial=%s FOR UPDATE',(serial,))
        if not c.fetchone():raise HTTPException(404,'Device not found')
        c.execute('UPDATE devices SET nickname=%s WHERE serial=%s',(data.nickname.strip(),serial))
    return {'serial':serial,'nickname':data.nickname.strip()}

@app.post('/api/devices',dependencies=[Depends(admin)],status_code=201)
def add_device(data:DeviceCreate):
    with database() as (_,c):
        c.execute("INSERT INTO devices(serial,attendance_mode,nickname) VALUES(%s,%s,%s) ON DUPLICATE KEY UPDATE attendance_mode=VALUES(attendance_mode),nickname=IF(VALUES(nickname)<>'',VALUES(nickname),nickname)",(data.serial,data.mode,data.nickname.strip()))
    return {'serial':data.serial,'mode':data.mode}

@app.put('/api/devices/{serial}/mode',dependencies=[Depends(admin)])
def set_device_mode(serial:str,data:DeviceMode):
    with database() as (_,c):
        c.execute('UPDATE devices SET attendance_mode=%s WHERE serial=%s',(data.mode,serial))
        if c.rowcount!=1:raise HTTPException(404,'Device not found')
    return {'serial':serial,'mode':data.mode}
