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
        cls.data={'user_id':cls.pin,'registration_number':'TEST-'+cls.pin,'roll_number':'ROLL-'+cls.pin,'unique_id':'UNIQUE-'+cls.pin,'name':'Integration Student','department':'Integration Department','residence':'girls_hostel','person_type':'student','device_sn':cls.sn}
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
        self.cursor.execute('''INSERT INTO railway.students(userId,name,reg_no,uniqueId,dept_code,gender,residence_type)
          SELECT userId,%s,%s,%s,'CSE','M','BOYS_HOSTEL' FROM railway.students LIMIT 1''',('Synthetic Registry '+token,token,token))
        self.assertEqual(self.cursor.rowcount,1)
        source_id=self.cursor.lastrowid
        lookup=c.get('/api/student-registry',params={'q':token})
        self.assertEqual(lookup.status_code,200)
        source=next(r for r in lookup.json()['items'] if r['railway_student_id']==source_id)
        self.assertEqual(source['gender'],'Male')
        self.assertEqual(source['residence'],'boys_hostel')
        self.assertNotIn('aadhar_no',source)
        payload={**source,'active':True,'sync_devices':[],'device_sn':'MISSING_'+token}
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
        self.cursor.execute('SELECT SIMS_Id FROM railway.students WHERE id=%s',(source_id,))
        self.assertEqual(self.cursor.fetchone()['SIMS_Id'],identity['sims_id'])
        saved=c.get('/api/users/'+identity['user_id']).json()
        self.assertEqual(saved['railway_student_id'],source_id)
        self.assertEqual(c.put('/api/users/'+identity['user_id'],json=saved).status_code,200)
        self.assertEqual(c.post('/api/users',json={**payload,'device_sn':None}).status_code,409)
        self.assertEqual(c.put('/api/users/'+identity['user_id'],json={**saved,'unique_id':'CHANGED123'}).status_code,409)

    def test_complete_registration_flow(self):
        c=self.client
        self.assertEqual(TestClient(main.app).get('/api/users').status_code,401)
        self.assertEqual(c.post('/api/users',json={**self.data,'user_id':'bad'}).status_code,422)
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
