"""Integration checks use one transaction and roll back all fixture data."""
import base64,hashlib,io,secrets,sys,unittest
from pathlib import Path
from contextlib import contextmanager
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from PIL import Image
import main
from database import database

class RegistrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.context=database()
        cls.conn,cls.cursor=cls.context.__enter__()
        cls.original=main.database
        cls.counter=0
        @contextmanager
        def transaction():
            cls.counter+=1
            name='test_save_'+str(cls.counter)
            c=cls.conn.cursor(dictionary=True)
            c.execute('SAVEPOINT '+name)
            try:
                yield cls.conn,c
            except Exception:
                c.execute('ROLLBACK TO SAVEPOINT '+name)
                raise
            finally:
                c.close()
        main.database=transaction
        cls.client=TestClient(main.app)
        cls.pin=str(800000000+secrets.randbelow(90000000))
        cls.sn='TEST_'+secrets.token_hex(6)
        cls.other='TEST_'+secrets.token_hex(6)
        cls.data={'user_id':cls.pin,'registration_number':cls.pin,'unique_id':'UNIQUE-'+cls.pin,'name':'Integration Student','department':'Integration Department','residence':'girls_hostel','room_number':'G-202','person_type':'student','device_sn':cls.sn}
        token=secrets.token_hex(20)
        cls.cursor.execute("INSERT INTO admin_sessions VALUES(%s,UTC_TIMESTAMP()+INTERVAL 1 HOUR)",(hashlib.sha256(token.encode()).hexdigest(),))
        cls.client.cookies.set('campus_session',token)
        cls.client.headers['X-Campus-Request']='1'
    @classmethod
    def tearDownClass(cls):
        main.database=cls.original
        cls.conn.rollback()
        cls.context.__exit__(None,None,None)
    def test_railway_registration_is_atomic(self):
        c=self.client
        self.assertEqual(TestClient(main.app).get('/api/student-registry',params={'q':'test'}).status_code,401)
        self.assertEqual(c.get('/api/student-registry',params={'q':'a'}).status_code,400)
        token='SRC'+secrets.token_hex(7)
        self.cursor.execute('''INSERT INTO railway.students(userId,name,reg_no,uniqueId,dept_code,course,gender,residence_type)
          SELECT userId,%s,%s,%s,'CSE','B.Tech - CSE (CYBER SECURITY)','M','BOYS_HOSTEL' FROM railway.students LIMIT 1''',('Synthetic Registry '+token,token,token))
        self.assertEqual(self.cursor.rowcount,1)
        source_id=self.cursor.lastrowid
        self.cursor.execute("UPDATE railway.students SET father_mobile='9000000001',guardian_mobile='9000000002',mother_mobile='9000000003' WHERE id=%s",(source_id,))
        lookup=c.get('/api/student-registry',params={'q':token})
        self.assertEqual(lookup.status_code,200)
        source=next(r for r in lookup.json()['items'] if r['railway_student_id']==source_id)
        self.assertEqual(source['gender'],'Male')
        self.assertEqual(source['residence'],'boys_hostel')
        self.assertEqual(source['department'],'B.Tech - CSE (CYBER SECURITY)')
        self.assertNotIn('aadhar_no',source)
        self.assertEqual(source['parent_mobile'],'9000000001')
        self.assertEqual(source['mother_mobile'],'9000000003')
        self.cursor.execute("UPDATE railway.students SET father_mobile=NULL WHERE id=%s",(source_id,))
        fallback=c.get('/api/student-registry',params={'q':token}).json()['items'][0]
        self.assertEqual(fallback['parent_mobile'],'9000000002')
        payload={**source,'room_number':'B-204','active':True,'sync_devices':[],'device_sn':'MISSING_'+token}
        # A failure after source linkage must roll back both schemas.
        failed=c.post('/api/users',json=payload)
        self.assertEqual(failed.status_code,400)
        self.cursor.execute('SELECT SIMS_Id FROM railway.students WHERE id=%s',(source_id,))
        self.assertIsNone(self.cursor.fetchone()['SIMS_Id'])
        self.cursor.execute('SELECT COUNT(*) n FROM users WHERE railway_student_id=%s',(source_id,))
        self.assertEqual(self.cursor.fetchone()['n'],0)
        created=c.post('/api/users',json={**payload,'device_sn':None})
        self.assertEqual(created.status_code,201,created.text)
        identity=created.json()
        self.assertEqual(identity['user_id'],token)
        self.cursor.execute('SELECT SIMS_Id FROM railway.students WHERE id=%s',(source_id,))
        self.assertEqual(self.cursor.fetchone()['SIMS_Id'],identity['sims_id'])
        saved=c.get('/api/users/'+identity['user_id']).json()
        linked=c.get('/api/student-registry',params={'q':token}).json()['items'][0]
        self.assertEqual(linked['linked_user_id'],identity['user_id'])
        self.assertEqual(linked['linked_sims_id'],identity['sims_id'])
        self.assertFalse(linked['deleted'])
        self.assertEqual(c.post('/api/users/'+identity['user_id']+'/retrieve').json()['sims_id'],identity['sims_id'])
        self.assertEqual(saved['railway_student_id'],source_id)
        self.assertEqual(saved['room_number'],'B-204')
        self.assertEqual(saved['parent_mobile'],'9000000001')
        self.assertEqual(saved['mother_mobile'],'9000000003')
        encoded=base64.b64encode(b'SYNTHETIC-ALPHANUMERIC-TEMPLATE').decode()
        uploaded=c.post('/iclock/cdata',params={'SN':self.sn,'table':'OPERLOG'},content=f'FP PIN={token}\tFID=0\tValid=1\tTMP={encoded}')
        self.assertEqual(uploaded.status_code,200)
        self.assertEqual(c.put('/api/users/'+identity['user_id'],json=saved).status_code,200)
        self.assertEqual(c.post('/api/users',json={**payload,'device_sn':None}).status_code,409)
        self.assertEqual(c.put('/api/users/'+identity['user_id'],json={**saved,'unique_id':'CHANGED123'}).status_code,409)
        # Retrieve must show current source details, not the earlier biometric copy.
        endpoint='/api/users/'+identity['user_id']
        updated_reg=token+'N'
        self.cursor.execute("UPDATE railway.students SET reg_no=%s,course='Updated course',father_mobile=NULL,guardian_mobile='9000000004',mother_mobile='9000000005' WHERE id=%s",(updated_reg,source_id))
        # Older linked profiles may have SIMS_Id but no explicit source-row ID.
        self.cursor.execute('UPDATE users SET railway_student_id=NULL WHERE user_id=%s',(identity['user_id'],))
        refreshed=c.get(endpoint,params={'refresh_source':'true'})
        self.assertEqual(refreshed.status_code,200,refreshed.text)
        fields=refreshed.json()
        self.assertTrue(fields['source_refreshed'])
        self.assertEqual(fields['registration_number'],updated_reg)
        self.assertEqual(fields['roll_number'],updated_reg)
        self.assertEqual(fields['parent_mobile'],'9000000004')
        self.assertEqual(fields['mother_mobile'],'9000000005')
        self.assertEqual(fields['department'],'Updated course')
        self.assertEqual(fields['room_number'],'B-204')
        self.assertEqual(fields['residence'],'boys_hostel')
        self.assertEqual(fields['user_id'],identity['user_id'])
        self.assertEqual(fields['sims_id'],identity['sims_id'])
        self.assertEqual(fields['railway_student_id'],source_id)
        self.assertEqual(c.get(endpoint).json()['parent_mobile'],'9000000001')
        self.assertEqual(c.get('/api/student-registry',params={'q':identity['sims_id']}).json()['items'][0]['registration_number'],updated_reg)
        self.assertEqual(c.put(endpoint,json=fields).status_code,200)
        self.assertEqual(c.get(endpoint).json()['parent_mobile'],'9000000004')
        self.assertEqual(c.get(endpoint).json()['registration_number'],updated_reg)
        self.cursor.execute("UPDATE railway.students SET SIMS_Id=%s WHERE id=%s",('OTHER'+token,source_id))
        self.assertEqual(c.get(endpoint,params={'refresh_source':'true'}).status_code,409)
        self.cursor.execute('UPDATE railway.students SET SIMS_Id=%s WHERE id=%s',(identity['sims_id'],source_id))

    def test_delete_profile_removes_devices_without_restoring_templates(self):
        c=self.client
        uid='DEL'+secrets.token_hex(6)
        source,destination,former,unrelated=['TEST_'+secrets.token_hex(6) for _ in range(4)]
        for serial in (source,destination,former,unrelated):
            self.assertEqual(c.get('/iclock/cdata',params={'SN':serial}).status_code,200)
        payload={**self.data,'user_id':uid,'registration_number':uid,'unique_id':uid,
                 'device_sn':source,'sync_devices':[destination]}
        self.assertEqual(c.post('/api/users',json=payload).status_code,201)
        # A previous destination must also lose access after its checkbox was removed.
        self.cursor.execute("INSERT INTO device_commands(user_id,device_sn,command,kind,state) VALUES(%s,%s,'encrypted-copy','template_sync','confirmed')",(uid,former))
        encoded=base64.b64encode(b'SYNTHETIC-DELETION-TEMPLATE').decode()
        template=f'FP PIN={uid}\tFID=0\tValid=1\tTMP={encoded}'
        self.assertEqual(c.post('/iclock/cdata',params={'SN':source,'table':'OPERLOG'},content=template).status_code,200)
        self.assertEqual(c.post('/iclock/cdata',params={'SN':source,'table':'ATTLOG'},content=f'{uid}\t2026-12-01 09:00:00\t0\t1').status_code,200)
        endpoint='/api/users/'+uid
        self.assertEqual(TestClient(main.app).delete(endpoint,headers={'X-Campus-Request':'1'}).status_code,401)
        self.assertEqual(c.delete(endpoint,headers={'X-Campus-Request':'0'}).status_code,403)
        removed=c.delete(endpoint)
        self.assertEqual(removed.status_code,202,removed.text)
        self.assertEqual({d['device_sn'] for d in removed.json()['devices']},{source,destination,former})
        self.assertFalse(removed.json()['complete'])
        self.assertEqual(c.post(endpoint+'/retrieve').status_code,409)
        self.assertEqual(len(c.delete(endpoint).json()['devices']),3)
        self.assertEqual(c.get(endpoint).status_code,404)
        self.assertEqual(c.put(endpoint,json=payload).status_code,404)
        self.assertEqual(c.post(endpoint+'/enrollment',json={'finger_id':1}).status_code,404)
        self.assertEqual(c.post(endpoint+'/enrollment/upload',json={'finger_id':0}).status_code,400)
        self.assertEqual(c.get('/api/users',params={'q':uid}).json()['total'],0)
        self.assertEqual(c.get('/api/users',params={'q':uid,'deleted':'true'}).json()['total'],1)
        self.cursor.execute('SELECT COUNT(*) n FROM attendance_logs WHERE user_id=%s',(uid,))
        self.assertEqual(self.cursor.fetchone()['n'],1)
        self.cursor.execute('SELECT COUNT(*) n FROM fingerprint_templates WHERE user_id=%s',(uid,))
        self.assertEqual(self.cursor.fetchone()['n'],0)
        self.cursor.execute("SELECT command FROM device_commands WHERE user_id=%s AND kind='template_sync'",(uid,))
        self.assertTrue(all(r['command']=='removed' for r in self.cursor.fetchall()))
        for serial in (source,destination,former):
            delivery=c.get('/iclock/getrequest',params={'SN':serial}).text
            self.assertEqual(len(delivery.splitlines()),1)
            self.assertTrue(delivery.endswith('DATA DELETE USERINFO PIN='+uid))
            command_id=delivery.split(':')[1]
            if serial==source:
                # Lost ACK: a later poll retries only this user's removal.
                self.cursor.execute('UPDATE device_commands SET sent_at=UTC_TIMESTAMP()-INTERVAL 2 MINUTE WHERE id=%s',(command_id,))
                self.assertEqual(c.get('/iclock/getrequest',params={'SN':serial}).text,delivery)
            result='-1002' if serial==destination else '0'
            self.assertEqual(c.post('/iclock/devicecmd',params={'SN':serial},content=f'ID={command_id}&Return={result}').status_code,200)
        self.assertEqual(c.get('/iclock/getrequest',params={'SN':unrelated}).text,'OK')
        status=c.get(endpoint+'/deletion').json()
        self.assertFalse(status['complete'])
        self.assertEqual(sum(d['state']=='failed' for d in status['devices']),1)
        self.assertEqual(c.post(endpoint+'/deletion/retry').status_code,200)
        retry=c.get('/iclock/getrequest',params={'SN':destination}).text
        c.post('/iclock/devicecmd',params={'SN':destination},content='ID='+retry.split(':')[1]+'&Return=0')
        self.assertTrue(c.get(endpoint+'/deletion').json()['complete'])
        # Stale uploads must not recreate the profile or biometric material.
        self.assertEqual(c.post('/iclock/cdata',params={'SN':source,'table':'OPERLOG'},content=template).status_code,200)
        self.assertEqual(c.post('/iclock/cdata',params={'SN':source,'table':'USERINFO'},content=f'USER PIN={uid}\tName=Restored').status_code,200)
        self.cursor.execute('SELECT COUNT(*) n FROM fingerprint_templates WHERE user_id=%s',(uid,))
        self.assertEqual(self.cursor.fetchone()['n'],0)
        self.assertFalse(c.get(endpoint+'/deletion').json()['complete'])
        self.assertEqual(c.get(endpoint).status_code,404)
        self.assertEqual(c.post('/api/users',json=payload).status_code,409)
        self.assertTrue(c.get('/iclock/getrequest',params={'SN':source}).text.endswith('DATA DELETE USERINFO PIN='+uid))
        self.assertEqual(c.post(endpoint+'/retrieve').status_code,409)
        self.cursor.execute("SELECT id FROM device_commands WHERE user_id=%s AND device_sn=%s AND kind='user_delete'",(uid,source))
        command_id=self.cursor.fetchone()['id']
        c.post('/iclock/devicecmd',params={'SN':source},content=f'ID={command_id}&Return=0')
        restored=c.post(endpoint+'/retrieve')
        self.assertEqual(restored.status_code,200,restored.text)
        profile=c.get(endpoint).json()
        self.assertEqual(profile['sims_id'],restored.json()['sims_id'])
        self.assertFalse(profile['active'])
        self.assertIsNone(profile['device_sn'])
        self.assertEqual(profile['sync_devices'],[])
        self.assertFalse(c.post(endpoint+'/retrieve').json()['restored'])
        self.cursor.execute('SELECT COUNT(*) n FROM fingerprint_templates WHERE user_id=%s',(uid,))
        self.assertEqual(self.cursor.fetchone()['n'],0)
        lookup=c.get('/api/profile-lookup',params={'q':uid,'person_type':'student'}).json()['items']
        self.assertEqual(lookup[0]['linked_user_id'],uid)
        self.assertFalse(lookup[0]['deleted'])

    def test_staff_lookup_and_device_names(self):
        c=self.client
        token='STAFF'+secrets.token_hex(5)
        self.cursor.execute('INSERT INTO railway.staff(staff_id,staff_name,staff_email,mobile_no,dept_code) VALUES(%s,%s,%s,%s,%s)',(token,'Synthetic Staff '+token,'test@example.com','9000000001','TEST'))
        for kind in ('teaching','non_teaching'):
            result=c.get('/api/staff-registry',params={'q':token,'person_type':kind})
            self.assertEqual(result.status_code,200,result.text)
            item=result.json()['items'][0]
            self.assertEqual(item['roll_number'],token)
            self.assertEqual(item['person_type'],kind)
            self.assertEqual(item['department'],'')
            self.assertEqual(item['mobile'],'9000000001')
        person={**item,'department':'Administration','designation':'Correspondent','unique_id':token}
        saved=c.post('/api/users',json=person)
        self.assertEqual(saved.status_code,201,saved.text)
        uid=saved.json()['user_id']
        linked=c.get('/api/staff-registry',params={'q':token,'person_type':'non_teaching'}).json()['items'][0]
        self.assertEqual(linked['linked_user_id'],uid)
        self.assertEqual(c.get('/api/profile-lookup',params={'q':token,'person_type':'non_teaching'}).json()['items'][0]['linked_user_id'],uid)
        c.delete('/api/users/'+uid)
        restored=c.post('/api/users/'+uid+'/retrieve')
        self.assertEqual(restored.status_code,200)
        self.assertEqual(restored.json()['sims_id'],saved.json()['sims_id'])
        sn='TEST_'+secrets.token_hex(6)
        self.assertEqual(c.get('/iclock/cdata',params={'SN':sn}).status_code,200)
        url='/api/devices/'+sn+'/name'
        self.assertEqual(TestClient(main.app).put(url,json={'nickname':'Gate'}).status_code,403)
        self.assertEqual(c.put(url,json={'nickname':' Main gate entrance '}).status_code,200)
        self.assertEqual(c.get('/iclock/cdata',params={'SN':sn}).status_code,200)
        devices=c.get('/api/overview').json()['devices']
        self.assertEqual(next(d for d in devices if d['serial']==sn)['nickname'],'Main gate entrance')
        self.assertEqual(c.put(url,json={'nickname':'Bad\nName'}).status_code,422)
        self.assertEqual(c.put('/api/devices/MISSING_'+token+'/name',json={'nickname':'Gate'}).status_code,404)
        self.assertEqual(c.post('/api/devices',json={'serial':sn,'nickname':'Hostel gate'}).status_code,201)
        self.assertEqual(c.post('/api/devices',json={'serial':sn}).status_code,201)
        self.cursor.execute('SELECT nickname FROM devices WHERE serial=%s',(sn,))
        self.assertEqual(self.cursor.fetchone()['nickname'],'Hostel gate')

    def test_registration_pin_migration_and_attendance_aliases(self):
        from unittest.mock import patch
        c=self.client
        old=str(700000000+secrets.randbelow(90000000))
        target='REG'+secrets.token_hex(5)
        source,destination=['TEST_'+secrets.token_hex(6) for _ in range(2)]
        for sn in (source,destination):
            c.get('/iclock/cdata',params={'SN':sn})
        c.put('/api/devices/'+destination+'/template-sync',json={'enabled':True})
        payload={**self.data,'user_id':old,'registration_number':old,'unique_id':'MIG'+old,'device_sn':source,'sync_devices':[destination]}
        created=c.post('/api/users',json=payload)
        self.assertEqual(created.status_code,201,created.text)
        # Represent an older profile whose registration number differs from its numeric PIN.
        self.cursor.execute('UPDATE users SET registration_number=%s,roll_number=%s WHERE user_id=%s',(target,target,old))
        template=base64.b64encode(b'SYNTHETIC-MIGRATION-TEMPLATE').decode()
        self.assertEqual(c.post('/iclock/cdata',params={'SN':source,'table':'OPERLOG'},content=f'FP PIN={old}\tFID=0\tValid=1\tTMP={template}').status_code,200)
        endpoint='/api/users/'+old+'/device-id'
        with patch.dict('os.environ',{'TEMPLATE_SYNC_USER_IDS':old}):
            migrated=c.post(endpoint)
            self.assertEqual(migrated.status_code,200,migrated.text)
            self.assertEqual(migrated.json()['device_pin'],target)
            self.assertEqual(len(migrated.json()['items']),6)
            self.assertTrue(all(row['state']=='held' for row in migrated.json()['items'] if row['kind'] in ('pin_template','pin_delete')))
            self.assertEqual(c.post('/api/users/'+old+'/enrollment',json={'finger_id':1}).status_code,409)
            self.assertEqual(c.put('/api/users/'+old,json={**payload,'registration_number':target}).status_code,409)
            self.assertEqual(c.post(endpoint).status_code,409)
            # Profile rejection never releases a fingerprint or an old-ID deletion.
            profile=c.get('/iclock/getrequest',params={'SN':source}).text
            self.assertTrue(profile.endswith('DATA UPDATE USERINFO PIN='+target+'\tName=Integration Student\tPri=0'))
            cid=profile.split(':')[1]
            c.post('/iclock/devicecmd',params={'SN':source},content=f'ID={cid}&Return=-10')
            self.assertEqual(c.get('/iclock/getrequest',params={'SN':source}).text,'OK')
            c.post(endpoint+'/retry')
            for sn in (source,destination):
                profile=c.get('/iclock/getrequest',params={'SN':sn}).text
                self.assertIn('DATA UPDATE USERINFO PIN='+target,profile)
                self.assertNotIn('DELETE',profile)
                c.post('/iclock/devicecmd',params={'SN':sn},content='ID='+profile.split(':')[1]+'&Return=0')
                delivery=c.get('/iclock/getrequest',params={'SN':sn}).text
                self.assertTrue(('DATA UPDATE FINGERTMP PIN='+target) in delivery,'Template must target registration number')
                self.assertTrue('DELETE' not in delivery,'Old user must remain until template acknowledgement')
                if sn==source:
                    self.cursor.execute('UPDATE device_commands SET sent_at=UTC_TIMESTAMP()-INTERVAL 3 MINUTE WHERE id=%s',(delivery.split(':')[1],))
                    self.assertEqual(c.post(endpoint+'/retry').status_code,200)
                    repeated=c.get('/iclock/getrequest',params={'SN':sn}).text
                    self.assertTrue(repeated==delivery,'Retry must repeat the same installation, never delete the old ID')
                c.post('/iclock/devicecmd',params={'SN':sn},content='ID='+delivery.split(':')[1]+'&Return=0')
                cleanup=c.get('/iclock/getrequest',params={'SN':sn}).text
                self.assertTrue(cleanup.endswith('DATA DELETE USERINFO PIN='+old))
                c.post('/iclock/devicecmd',params={'SN':sn},content='ID='+cleanup.split(':')[1]+'&Return=0')
            self.assertTrue(c.get(endpoint).json()['complete'])
            self.assertEqual(c.get('/iclock/getrequest',params={'SN':destination}).text,'OK')
            # Old buffered punches and new punches resolve to one attendance identity.
            for pin,minute in ((old,'00'),(target,'01')):
                self.assertEqual(c.post('/iclock/cdata',params={'SN':source,'table':'ATTLOG'},content=f'{pin}\t2026-12-01 10:{minute}:00\t0\t1').status_code,200)
            self.cursor.execute('SELECT COUNT(*) n FROM attendance_logs WHERE user_id=%s',(old,))
            self.assertEqual(self.cursor.fetchone()['n'],2)
            c.post('/iclock/cdata',params={'SN':source,'table':'USERINFO'},content=f'USER PIN={target}\tName=Device copy')
            self.cursor.execute('SELECT COUNT(*) n FROM users WHERE user_id=%s',(target,))
            self.assertEqual(self.cursor.fetchone()['n'],0)
            self.assertEqual(c.get('/api/users/'+old).json()['sims_id'],created.json()['sims_id'])
            self.assertEqual(c.post('/iclock/cdata',params={'SN':source,'table':'OPERLOG'},content=f'FP PIN={target}\tFID=1\tValid=1\tTMP={template}').status_code,200)
            self.cursor.execute('SELECT COUNT(*) n FROM fingerprint_templates WHERE user_id=%s AND finger_id=1',(old,))
            self.assertEqual(self.cursor.fetchone()['n'],1)
            self.assertEqual(c.post('/api/users',json={**payload,'registration_number':target,'unique_id':'COLLIDE'+old}).status_code,409)
            # Deletion must remove both device identities, even after migration.
            removed=c.delete('/api/users/'+old)
            self.assertEqual(removed.status_code,202)
            self.assertEqual(len(removed.json()['devices']),4)
            self.cursor.execute("SELECT command FROM device_commands WHERE user_id=%s AND kind='user_delete'",(old,))
            self.assertEqual({r['command'] for r in self.cursor.fetchall()},{'DATA DELETE USERINFO PIN='+old,'DATA DELETE USERINFO PIN='+target})

    def test_new_student_uses_registration_even_if_old_pin_is_supplied(self):
        token='NEW'+secrets.token_hex(5)
        payload={**self.data,'user_id':'100000004','registration_number':token,'unique_id':token,'device_sn':None}
        created=self.client.post('/api/users',json=payload)
        self.assertEqual(created.status_code,201,created.text)
        self.assertEqual(created.json()['user_id'],token)

    def test_complete_registration_flow(self):
        c=self.client
        self.assertEqual(TestClient(main.app).get('/api/users').status_code,401)
        self.assertEqual(c.post('/api/users',json={**self.data,'user_id':'bad ID'}).status_code,422)
        self.assertEqual(c.post('/api/users',json={**self.data,'email':'invalid'}).status_code,422)
        self.assertEqual(c.post('/api/users',json={**self.data,'name':'Bad\tName'}).status_code,422)
        self.assertEqual(c.get('/iclock/cdata',params={'SN':self.sn}).status_code,200)
        photo=io.BytesIO()
        Image.new('RGB',(20,20),'green').save(photo,format='PNG')
        payload={**self.data,'photo':'data:image/png;base64,'+base64.b64encode(photo.getvalue()).decode()}
        result=c.post('/api/users',json=payload)
        self.assertEqual(result.status_code,201,result.text)
        self.assertTrue(result.json()['unique_id'])
        self.assertEqual(c.post('/api/users',json=payload).status_code,409)
        self.assertEqual(c.post('/api/users',json={**payload,'user_id':str(int(self.pin)+1)}).status_code,409)
        result=c.get('/api/users',params={'q':self.pin,'residence':'girls_hostel'})
        self.assertEqual(result.json()['total'],1)
        profile=c.get('/api/users/'+self.pin).json()
        self.assertTrue(profile['photo'].startswith('data:image/jpeg'))
        immutable=c.put('/api/users/'+self.pin,json={**self.data,'user_id':str(int(self.pin)+1)})
        self.assertEqual(immutable.status_code,400)
        enroll_url='/api/users/'+self.pin+'/enrollment'
        requested=c.post(enroll_url,json={'finger_id':0})
        self.assertEqual(requested.status_code,202,requested.text)
        self.assertEqual(c.post(enroll_url,json={'finger_id':1}).status_code,409)
        state=c.get(enroll_url).json()
        self.assertIsNone(state['device']['last_poll_at'])
        self.assertEqual(state['registration']['state'],'pending')
        response=c.get('/iclock/getrequest',params={'SN':self.sn})
        self.assertIn('PIN='+self.pin,response.text)
        self.assertNotIn('ENROLL_FP',response.text)
        self.assertIsNotNone(c.get(enroll_url).json()['device']['last_poll_at'])
        self.assertEqual(c.get('/iclock/getrequest',params={'SN':self.sn}).text,'OK')
        command_id=response.text.split(':')[1]
        c.post('/iclock/devicecmd',params={'SN':self.other},content='ID='+command_id+'&Return=0')
        self.assertEqual(c.get('/api/users',params={'q':self.pin}).json()['items'][0]['sync_state'],'sent')
        c.post('/iclock/devicecmd',params={'SN':self.sn},content='ID='+command_id+'&Return=0')
        self.assertEqual(c.get('/api/users',params={'q':self.pin}).json()['items'][0]['sync_state'],'confirmed')
        c.post('/iclock/cdata',params={'SN':self.sn,'table':'USERINFO'},content='USER PIN='+self.pin+'\tName=Device Name\tPri=0')
        self.assertEqual(c.get('/api/users/'+self.pin).json()['name'],'Integration Student')
        punch=self.pin+'\t2026-12-15 08:30:00\t0\t1'
        for _ in range(2):
            self.assertEqual(c.post('/iclock/cdata',params={'SN':self.sn,'table':'ATTLOG'},content=punch).status_code,200)
        params={'start':'2026-12-15','end':'2026-12-15','user_id':self.pin}
        self.assertEqual(c.get('/api/attendance',params=params).json()['total'],1)
        self.assertEqual(c.put('/api/devices/'+self.sn+'/mode',json={'mode':'checkout'}).status_code,200)
        self.assertEqual(c.post('/iclock/cdata',params={'SN':self.sn,'table':'ATTLOG'},content=self.pin+'\t2026-12-15 23:50:00\t0\t1').status_code,200)
        self.assertEqual(c.put('/api/devices/'+self.sn+'/mode',json={'mode':'checkin'}).status_code,200)
        self.assertEqual(c.post('/iclock/cdata',params={'SN':self.sn,'table':'ATTLOG'},content=self.pin+'\t2026-12-16 00:10:00\t0\t1').status_code,200)
        records=c.get('/api/attendance',params=params).json()['items']
        self.assertEqual([row['event'] for row in records],['Check-out','Check-in'])
        summary=c.get('/api/presence',params=params).json()['items'][0]
        self.assertEqual(summary['outside_time'],'00:20')
        self.assertFalse(summary['unmatched_checkout'])
        self.assertTrue(c.get('/api/presence',params={**params,'format':'xlsx'}).content.startswith(b'PK'))
        self.assertIn('Check-in',c.get('/api/attendance',params={**params,'format':'csv'}).text)
        self.assertTrue(c.get('/api/attendance',params={**params,'format':'xlsx'}).content.startswith(b'PK'))
        self.assertEqual(c.get('/api/attendance',params={**params,'end':'2026-12-14'}).status_code,400)
        issued=c.get('/iclock/getrequest',params={'SN':self.sn})
        self.assertIn('ENROLL_FP',issued.text)
        eid=issued.text.split(':')[1]
        self.assertEqual(c.get('/iclock/getrequest',params={'SN':self.sn}).text,'OK')
        c.post('/iclock/devicecmd',params={'SN':self.sn},content='ID='+eid+'&Return=0')
        self.assertEqual(c.get(enroll_url).json()['request']['state'],'awaiting_template')
        query=c.get('/iclock/getrequest',params={'SN':self.sn})
        self.assertIn('DATA QUERY FINGERTMP',query.text)
        self.assertIn('FingerID=0',query.text)
        query_id=query.text.split(':')[1]
        c.post('/iclock/devicecmd',params={'SN':self.sn},content='ID='+query_id+'&Return=0')
        template=base64.b64encode(b'SYNTHETIC-TEST-TEMPLATE-ONLY').decode()
        payload='FP PIN='+self.pin+'\tFID=0\tSize='+str(len(template))+'\tValid=1\tTMP='+template
        result=c.post('/iclock/cdata',params={'SN':self.sn,'table':'OPERLOG'},content=payload)
        self.assertEqual(result.status_code,200,result.text)
        state=c.get(enroll_url).json()
        self.assertEqual(state['request']['state'],'template_saved')
        self.assertNotIn(template,str(state))
        self.cursor.execute('SELECT encrypted_template FROM fingerprint_templates WHERE user_id=%s',(self.pin,))
        encrypted=self.cursor.fetchone()['encrypted_template']
        self.assertNotIn(template.encode(),encrypted)
        from cryptography.fernet import Fernet
        import os
        self.assertIn(template.encode(),Fernet(os.environ['BIOMETRIC_ENCRYPTION_KEY'].encode()).decrypt(encrypted))
        self.assertEqual(c.post(enroll_url,json={'finger_id':0}).status_code,409)
        from unittest.mock import patch
        with patch.dict(os.environ,{'TEMPLATE_SYNC_DEVICE_SERIALS':self.other,'TEMPLATE_SYNC_USER_IDS':self.pin}):
            self.assertEqual(c.get('/iclock/getrequest',params={'SN':self.other}).text,'OK')
            self.assertEqual(c.get('/api/devices/'+self.other+'/template-sync').json()['eligible'],0)
            self.assertEqual(c.put('/api/users/'+self.pin,json={**self.data,'sync_devices':[self.other]}).status_code,200)
            self.assertEqual(c.get('/api/users/'+self.pin).json()['sync_devices'],[self.other])
            source_profile=c.get('/iclock/getrequest',params={'SN':self.sn})
            for line in source_profile.text.splitlines():
                if line.startswith('C:'):
                    c.post('/iclock/devicecmd',params={'SN':self.sn},content='ID='+line.split(':')[1]+'&Return=0')
            first=c.get('/iclock/getrequest',params={'SN':self.other})
            self.assertIn('DATA UPDATE USERINFO',first.text)
            self.assertNotIn('FINGERTMP',first.text)
            # Revoking a destination cancels pending templates; selecting it again restores delivery.
            self.assertEqual(c.put('/api/users/'+self.pin,json={**self.data,'sync_devices':[]}).status_code,200)
            self.assertEqual(c.get('/iclock/getrequest',params={'SN':self.other}).text,'OK')
            self.assertEqual(c.put('/api/users/'+self.pin,json={**self.data,'sync_devices':[self.other]}).status_code,200)
            source_profile=c.get('/iclock/getrequest',params={'SN':self.sn})
            for line in source_profile.text.splitlines():
                if line.startswith('C:'):
                    c.post('/iclock/devicecmd',params={'SN':self.sn},content='ID='+line.split(':')[1]+'&Return=0')
            profile_command=first.text.split(':')[1]
            c.post('/iclock/devicecmd',params={'SN':self.other},content='ID='+profile_command+'&Return=0')
            second=c.get('/iclock/getrequest',params={'SN':self.other})
            self.assertIn('DATA UPDATE FINGERTMP',second.text)
            self.assertTrue('TMP='+template in second.text,'Synthetic template missing from delivery')
            self.assertEqual(c.get('/iclock/getrequest',params={'SN':self.other}).text,'OK')
            summary=c.get('/api/devices/'+self.other+'/template-sync').json()
            self.assertEqual(summary['counts']['sent'],1)
            self.assertEqual(c.put('/api/devices/'+self.other+'/template-sync',json={'enabled':False}).status_code,409)
        with patch.dict(os.environ,{'TEMPLATE_SYNC_DEVICE_SERIALS':'','TEMPLATE_SYNC_USER_IDS':self.pin}):
            settings='/api/devices/'+self.other+'/template-sync'
            self.assertFalse(c.get(settings).json()['enabled'])
            self.assertEqual(c.put(settings,json={'enabled':True}).status_code,200)
            self.assertTrue(c.get(settings).json()['enabled'])
            self.assertEqual(c.get('/iclock/getrequest',params={'SN':self.other}).text,'OK')
            self.assertEqual(c.put(settings,json={'enabled':False}).status_code,200)
            template_command=second.text.split(':')[1]
            self.cursor.execute('SELECT command FROM device_commands WHERE id=%s',(template_command,))
            self.assertNotIn(template,self.cursor.fetchone()['command'])
            c.post('/iclock/devicecmd',params={'SN':self.other},content='ID='+template_command+'&Return=0')
            delivery=c.get('/api/users/'+self.pin+'/template-sync').json()['items'][0]
            self.assertEqual(delivery['state'],'confirmed')
            self.assertEqual(c.get('/iclock/getrequest',params={'SN':self.other}).text,'OK')
        upload=c.post(enroll_url+'/upload',json={'finger_id':0})
        self.assertEqual(upload.status_code,202,upload.text)
        query=c.get('/iclock/getrequest',params={'SN':self.sn})
        self.assertIn('DATA QUERY FINGERTMP',query.text)
        query_id=query.text.split(':')[1]
        c.post('/iclock/devicecmd',params={'SN':self.sn},content='ID='+query_id+'&Return=0')
        self.assertEqual(c.post(enroll_url,json={'finger_id':1}).status_code,202)
        issued=c.get('/iclock/getrequest',params={'SN':self.sn})
        eid=issued.text.split(':')[1]
        c.post('/iclock/devicecmd',params={'SN':self.sn},content='ID='+eid+'&Return=-1002')
        state=c.get(enroll_url).json()
        self.assertEqual(state['request']['state'],'failed')
        self.assertIn('not supported',state['request']['message'])
        self.assertEqual(c.post(enroll_url,json={'finger_id':2}).status_code,202)
        self.cursor.execute("UPDATE device_commands SET expires_at=UTC_TIMESTAMP()-INTERVAL 1 SECOND WHERE id=%s",(c.get(enroll_url).json()['request']['id'],))
        self.assertEqual(c.get('/iclock/getrequest',params={'SN':self.sn}).text,'OK')
        self.assertEqual(c.get(enroll_url).json()['request']['state'],'expired')
        replacement=c.post(enroll_url,json={'finger_id':0,'replace':True})
        self.assertEqual(replacement.status_code,202,replacement.text)
        issued=c.get('/iclock/getrequest',params={'SN':self.sn})
        self.assertIn('OVERWRITE=1',issued.text)
        eid=issued.text.split(':')[1]
        c.post('/iclock/devicecmd',params={'SN':self.sn},content='ID='+eid+'&Return=0')
        self.assertEqual(c.get(enroll_url).json()['request']['state'],'awaiting_template')
        self.cursor.execute('SELECT encrypted_template FROM fingerprint_templates WHERE user_id=%s',(self.pin,))
        self.assertEqual(self.cursor.fetchone()['encrypted_template'],encrypted)
        new_template=base64.b64encode(b'SYNTHETIC-REPLACEMENT-TEMPLATE').decode()
        replaced='FP PIN='+self.pin+'\tFID=0\tValid=1\tTMP='+new_template
        self.assertEqual(c.post('/iclock/cdata',params={'SN':self.sn,'table':'OPERLOG'},content=replaced).status_code,200)
        self.assertEqual(c.get(enroll_url).json()['request']['state'],'template_saved')
        self.cursor.execute('SELECT encrypted_template FROM fingerprint_templates WHERE user_id=%s',(self.pin,))
        self.assertIn(new_template.encode(),Fernet(os.environ['BIOMETRIC_ENCRYPTION_KEY'].encode()).decrypt(self.cursor.fetchone()['encrypted_template']))
        with patch.dict(os.environ,{'TEMPLATE_SYNC_DEVICE_SERIALS':self.other,'TEMPLATE_SYNC_USER_IDS':self.pin}):
            updated=c.get('/iclock/getrequest',params={'SN':self.other})
            self.assertTrue('TMP='+new_template in updated.text,'Replacement was not delivered')
            command_id=updated.text.split(':')[1]
            c.post('/iclock/devicecmd',params={'SN':self.other},content='ID='+command_id+'&Return=-1002')
            self.assertEqual(c.get('/iclock/getrequest',params={'SN':self.other}).text,'OK')
            settings='/api/devices/'+self.other+'/template-sync'
            self.assertEqual(c.get(settings).json()['counts']['failed'],1)
            self.assertEqual(c.post(settings+'/retry').status_code,200)
            retried=c.get('/iclock/getrequest',params={'SN':self.other})
            self.assertTrue('TMP='+new_template in retried.text,'Failed template not retried')
            command_id=retried.text.split(':')[1]
            c.post('/iclock/devicecmd',params={'SN':self.other},content='ID='+command_id+'&Return=0')
            self.assertEqual(c.get(settings).json()['counts']['confirmed'],1)
        self.assertEqual(c.put('/api/users/'+self.pin,json={**self.data,'active':False}).status_code,200)
        self.assertEqual(c.get('/api/users/'+self.pin).json()['active'],0)
        self.assertEqual(c.post('/api/users',json=self.data,headers={'X-Campus-Request':'0'}).status_code,403)
        staff={
            'name':'Integration Professor','person_type':'teaching',
            'roll_number':'EMP-'+self.pin,'unique_id':'FAC-'+self.pin,
            'department':'B.Tech - CSE (CYBER SECURITY)',
            'designation':'Assistant Professor','active':True
        }
        created=c.post('/api/users',json=staff)
        self.assertEqual(created.status_code,201,created.text)
        self.assertTrue(created.json()['sims_id'].startswith('SIMS'))
        self.assertTrue(created.json()['user_id'].isdigit())
        self.assertEqual(len(created.json()['user_id']),9)
        saved=c.get('/api/users/'+created.json()['user_id']).json()
        self.assertIsNone(saved['registration_number'])
        self.assertEqual(saved['designation'],'Assistant Professor')
        self.assertEqual(c.put('/api/users/'+created.json()['user_id'],json=saved).status_code,200)

if __name__=='__main__':
    unittest.main(verbosity=2)
