"""Student lookup and atomic SIMS linkage on the existing MySQL connection."""
from fastapi import HTTPException

DEPARTMENTS = {
    'CSE':'B.Tech - COMPUTER SCIENCE AND ENGINEERING',
    'CIVL':'B.Tech - CIVIL ENGINEERING', 'CIVIL':'B.Tech - CIVIL ENGINEERING',
    'MECH':'B.Tech - MECHANICAL ENGINEERING',
    'EEE':'B.Tech - ELECTRICAL AND ELECTRONICS ENGINEERING',
    'ECE':'B.Tech - ELECTRONICS AND COMMUNICATION ENGINEERING',
    'IT':'B.Tech - INFORMATION TECHNOLOGY', 'MBA':'PG-MBA',
    'CSC':'B.Tech - CSE (CYBER SECURITY)',
}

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
    dept=clean(row['dept_code'])
    return {
        'railway_student_id':row['id'], 'name':clean(row['name']),
        'registration_number':clean(row['reg_no']), 'roll_number':clean(row['reg_no']),
        'unique_id':clean(row['uniqueId']), 'department':DEPARTMENTS.get(dept.upper(),dept),
        'email':clean(row['email']), 'mobile':clean(row['mobile_no']),
        'gender':{'M':'Male','MALE':'Male','F':'Female','FEMALE':'Female','OTHER':'Other'}.get(gender,''),
        'joining_date':row['joining_date'],
        'residence':{'BOYS_HOSTEL':'boys_hostel','GIRLS_HOSTEL':'girls_hostel'}.get(row['residence_type'],'day_scholar'),
        'linked_sims_id':row['SIMS_Id'], 'person_type':'student',
    }

def lookup(c,query):
    term=query.strip()
    if len(term)<3:
        raise HTTPException(400,'Enter at least 3 characters of the registration number, unique ID or name')
    c.execute('''SELECT id,name,reg_no,uniqueId,dept_code,email,mobile_no,gender,joining_date,residence_type,SIMS_Id
        FROM railway.students WHERE reg_no=%s OR uniqueId=%s OR name LIKE %s
        ORDER BY (reg_no=%s OR uniqueId=%s) DESC,id LIMIT 20''',(term,term,'%'+term+'%',term,term))
    return [profile(row) for row in c.fetchall()]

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
