import base64
import os
import unittest
from unittest.mock import patch
from cryptography.fernet import Fernet
import template_sync


class TemplateWireTests(unittest.TestCase):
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

    def test_unapproved_device_never_queries_templates(self):
        from unittest.mock import Mock
        cursor=Mock()
        with patch.dict(os.environ,{'TEMPLATE_SYNC_DEVICE_SERIALS':'APPROVED'}):
            template_sync.prepare(cursor,'UNKNOWN')
        cursor.execute.assert_not_called()
