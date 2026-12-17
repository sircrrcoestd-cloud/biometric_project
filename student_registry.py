"""Student lookup and atomic SIMS linkage on the existing MySQL connection."""
from fastapi import HTTPException

def migrate(c):
    c.execute("SELECT ENGINE FROM information_schema.tables WHERE TABLE_SCHEMA='railway' AND TABLE_NAME='students'")
    row=c.fetchone()
    if not row:
        return  # Independent deployments can still register users manually.
    if row['ENGINE']!='InnoDB':
        raise RuntimeError('railway.students must use InnoDB for atomic SIMS linking')
    c.execute("SHOW COLUMNS FROM railway.students LIKE 'SIMS_Id'")
    if not c.fetchone():
        c.execute('ALTER TABLE railway.students ADD COLUMN SIMS_Id VARCHAR(50) NULL')
    c.execute('SHOW INDEX FROM railway.students')
    if 'uq_student_sims_id' not in {r['Key_name'] for r in c.fetchall()}:
        c.execute('ALTER TABLE railway.students ADD UNIQUE INDEX uq_student_sims_id (SIMS_Id)')

def clean(value):
    value=str(value or '').strip()
    return '' if value.upper() in ('NULL','NONE') else value

def profile(row):
    gender=clean(row['gender']).upper()
    return {
        'railway_student_id':row['id'], 'name':clean(row['name']),
        'registration_number':clean(row['reg_no']), 'roll_number':clean(row['reg_no']),
        'unique_id':clean(row['uniqueId']), 'department':clean(row['course']),
        'email':clean(row['email']), 'mobile':clean(row['mobile_no']),
        'parent_mobile':clean(row.get('father_mobile')) or clean(row.get('guardian_mobile')),
        'mother_mobile':clean(row.get('mother_mobile')),
        'gender':{'M':'Male','MALE':'Male','F':'Female','FEMALE':'Female','OTHER':'Other'}.get(gender,''),
        'joining_date':row['joining_date'],
        'residence':{'BOYS_HOSTEL':'boys_hostel','GIRLS_HOSTEL':'girls_hostel'}.get(row['residence_type'],'day_scholar'),
        'room_number':'',
        'linked_sims_id':row['SIMS_Id'], 'person_type':'student',
    }

def refresh_profile(c,user):
    """Return current student details for review; do not modify either database."""
    result=dict(user)
    result['source_refreshed']=False
    if user['person_type']!='student':
        return result
    columns='id,name,reg_no,uniqueId,course,email,mobile_no,father_mobile,guardian_mobile,mother_mobile,gender,joining_date,residence_type,SIMS_Id'
    if user.get('railway_student_id'):
        c.execute('SELECT '+columns+' FROM railway.students WHERE id=%s',(user['railway_student_id'],))
        source=c.fetchone()
        if not source:raise HTTPException(409,'The linked student record no longer exists. Review the source record before retrieving.')
    else:
        c.execute('SELECT '+columns+' FROM railway.students WHERE SIMS_Id=%s',(user.get('sims_id'),))
        source=c.fetchone()
        if not source and user.get('registration_number'):
            c.execute('SELECT '+columns+' FROM railway.students WHERE reg_no=%s LIMIT 2',(user['registration_number'],))
            matches=c.fetchall()
            if len(matches)>1:raise HTTPException(409,'More than one student has this registration number. Correct the source records before retrieving.')
            source=matches[0] if matches else None
            if source and clean(source['uniqueId'])!=clean(user.get('unique_id')):
                raise HTTPException(409,'Student unique ID does not match this biometric profile. Review the source link before retrieving.')
    if not source:
        result['source_message']='No linked college student record was found. Showing saved biometric details.'
        return result
    if clean(source['SIMS_Id']) and clean(source['SIMS_Id'])!=user.get('sims_id'):
        raise HTTPException(409,'This student record is linked to a different SIMS ID. Review the source link before retrieving.')
    c.execute('SELECT user_id FROM users WHERE railway_student_id=%s AND user_id<>%s',(source['id'],user['user_id']))
    if c.fetchone():raise HTTPException(409,'This source student already belongs to another biometric profile.')
    details=profile(source)
    # Residence/room and all biometric identifiers/access remain campus-managed.
    for key in ('railway_student_id','name','registration_number','roll_number','unique_id',
                'department','email','mobile','parent_mobile','mother_mobile','gender','joining_date'):
        result[key]=details[key]
    result['source_refreshed']=True
    result['source_message']='Latest student details loaded. Review the fields and save changes to update the biometric profile.'
    return result

def lookup(c,query):
    term=query.strip()
    if len(term)<3:
        raise HTTPException(400,'Enter at least 3 characters of the registration number, unique ID or name')
    c.execute('''SELECT id,name,reg_no,uniqueId,course,email,mobile_no,father_mobile,guardian_mobile,mother_mobile,gender,joining_date,residence_type,SIMS_Id
        FROM railway.students WHERE reg_no=%s OR uniqueId=%s OR SIMS_Id=%s OR name LIKE %s
        ORDER BY (reg_no=%s OR uniqueId=%s OR SIMS_Id=%s) DESC,id LIMIT 20''',(term,term,term,'%'+term+'%',term,term,term))
    items=[profile(row) for row in c.fetchall()]
    for item in items:
        c.execute('''SELECT user_id,sims_id,deleted_at FROM users WHERE railway_student_id=%s
          OR sims_id=%s OR (registration_number<>'' AND registration_number=%s) ORDER BY id LIMIT 1''',
          (item['railway_student_id'],item['linked_sims_id'],item['registration_number']))
        linked=c.fetchone()
        if linked:
            item.update(linked_user_id=linked['user_id'],linked_sims_id=linked['sims_id'],deleted=bool(linked['deleted_at']))
    return items

def staff_lookup(c,query,person_type):
    term=query.strip()
    if len(term)<3:
        raise HTTPException(400,'Enter at least 3 characters of the employee ID or name')
    c.execute('''SELECT staff_id,staff_name,staff_email,mobile_no FROM railway.staff
      WHERE staff_id=%s OR staff_name LIKE %s ORDER BY (staff_id=%s) DESC,staff_id LIMIT 20''',
      (term,'%'+term+'%',term))
    items=[]
    for row in c.fetchall():
        item={'roll_number':clean(row['staff_id']),'name':clean(row['staff_name']),
              'email':clean(row['staff_email']),'mobile':clean(row['mobile_no']),
              'department':'','person_type':person_type}
        c.execute("SELECT user_id,sims_id,deleted_at FROM users WHERE roll_number=%s AND person_type<>'student'",(item['roll_number'],))
        linked=c.fetchone()
        if linked:
            item.update(linked_user_id=linked['user_id'],linked_sims_id=linked['sims_id'],deleted=bool(linked['deleted_at']))
        items.append(item)
    return items

def link(c,source_id,sims_id,data):
    if source_id is None:
        return
    if data.person_type!='student':
        raise HTTPException(400,'Only student profiles can link to railway.students')
    c.execute('SELECT id,reg_no,uniqueId,SIMS_Id FROM railway.students WHERE id=%s FOR UPDATE',(source_id,))
    row=c.fetchone()
    if not row:
        raise HTTPException(404,'Selected source student no longer exists')
    if row['SIMS_Id'] and row['SIMS_Id']!=sims_id:
        raise HTTPException(409,'This student is already linked to another SIMS profile')
    if clean(row['reg_no'])!=data.registration_number or clean(row['uniqueId'])!=data.unique_id:
        raise HTTPException(409,'Source registration number or unique ID changed. Look up the student again.')
    c.execute('UPDATE railway.students SET SIMS_Id=%s WHERE id=%s',(sims_id,source_id))
