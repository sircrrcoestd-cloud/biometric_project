import base64
import os
import unittest
from unittest.mock import patch
from cryptography.fernet import Fernet
import template_sync


class TemplateWireTests(unittest.TestCase):
    def test_registration_id_supported_and_command_injection_rejected(self):
        self.assertIn('PIN=23B81A4626',template_sync.wire_command('23B81A4626',0,'FP',{'tmp':'YQ=='}))
        with self.assertRaises(ValueError):
            template_sync.wire_command('123\tPri=14',0,'FP',{'tmp':'YQ=='})
    def test_progress_distinguishes_old_receiver_from_delivery(self):
        counts={'pending':0,'sent':0,'confirmed':0,'failed':0}
        self.assertEqual(template_sync.progress(True,12,counts,5,None)[0],'receiver_update_required')
        self.assertEqual(template_sync.progress(True,12,counts,120,None)[0],'offline')
        self.assertEqual(template_sync.progress(True,0,counts,5,5)[0],'no_templates')
        self.assertEqual(template_sync.progress(True,12,{**counts,'pending':12},5,5)[0],'pending')
        self.assertEqual(template_sync.progress(True,12,{**counts,'sent':12},5,5)[0],'awaiting_acknowledgment')
        self.assertEqual(template_sync.progress(True,12,{**counts,'confirmed':12},5,5)[0],'acknowledged')
        self.assertEqual(template_sync.progress(True,12,{**counts,'failed':1},5,5)[0],'failed')

    def test_encrypted_queue_and_wire_payload(self):
        encoded=base64.b64encode(b'SYNTHETIC-TEMPLATE').decode()
        command=template_sync.wire_command('123',4,'FP',{'tmp':encoded})
        self.assertIn('FID=4',command)
        self.assertIn('Size='+str(len(encoded)),command)
        key=Fernet.generate_key()
        with patch.dict(os.environ,{'BIOMETRIC_ENCRYPTION_KEY':key.decode()}):
            row={'kind':'template_sync','command':'digest:'+Fernet(key).encrypt(command.encode()).decode()}
            self.assertNotIn(encoded,row['command'])
            self.assertEqual(template_sync.deliver(row),command)

    def test_reject_unsupported_template_format(self):
        with self.assertRaises(ValueError):
            template_sync.wire_command('123',0,'BIODATA',{'tmp':'YQ=='})

    def test_empty_or_invalid_template_is_rejected(self):
        for value in ('', 'not base64!'):
            with self.assertRaises(ValueError):
                template_sync.wire_command('123',0,'FP',{'tmp':value})

    def test_database_authorization(self):
        from unittest.mock import Mock
        cursor=Mock()
        with patch.dict(os.environ,{'TEMPLATE_SYNC_DEVICE_SERIALS':''}):
            cursor.fetchone.return_value={'template_sync_enabled':True}
            self.assertTrue(template_sync.authorized(cursor,'APPROVED'))
            cursor.fetchone.return_value=None
            self.assertFalse(template_sync.authorized(cursor,'UNKNOWN'))

    def test_unreadable_template_is_reported_without_exposing_payload(self):
        from unittest.mock import Mock
        cursor=Mock()
        cursor.fetchone.side_effect=[{'serial':'APPROVED'}, None]
        cursor.fetchall.return_value=[{'user_id':'123','finger_id':0,'format_name':'FP','encrypted_template':b'corrupt','name':'Synthetic'}]
        with patch.dict(os.environ,{'TEMPLATE_SYNC_DEVICE_SERIALS':'APPROVED','TEMPLATE_SYNC_USER_IDS':'','BIOMETRIC_ENCRYPTION_KEY':Fernet.generate_key().decode()}):
            template_sync.prepare(cursor,'APPROVED')
        final=cursor.execute.call_args
        self.assertIn('invalid_or_unreadable_template',final.args[0])
        self.assertNotIn('corrupt',str(final.args))

    def test_unapproved_device_never_queries_templates(self):
        from unittest.mock import Mock
        cursor=Mock()
        cursor.fetchone.return_value={'template_sync_enabled':False}
        with patch.dict(os.environ,{'TEMPLATE_SYNC_DEVICE_SERIALS':'APPROVED'}):
            template_sync.prepare(cursor,'UNKNOWN')
        self.assertEqual(cursor.execute.call_count,1)
        self.assertNotIn('fingerprint_templates',cursor.execute.call_args.args[0])
