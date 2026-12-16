import errno
import unittest
from unittest.mock import patch, MagicMock
import deploy_receiver_remote as deploy


class ReceiverUpgradeTests(unittest.TestCase):
    def test_restart_probe_allows_reuse_before_bind(self):
        sock=MagicMock()
        with patch.object(deploy.socket,'socket',return_value=sock):
            deploy.check_port(8005,False,'')
        calls=sock.__enter__.return_value.method_calls
        self.assertEqual(calls[0][0],'setsockopt')
        self.assertEqual(calls[0].args,(deploy.socket.SOL_SOCKET,deploy.socket.SO_REUSEADDR,1))
        self.assertEqual(calls[1][0],'bind')

    def test_no_listener_is_not_misreported_as_foreign_process(self):
        sock=MagicMock()
        sock.__enter__.return_value.bind.side_effect=OSError(errno.EADDRINUSE,'busy')
        with patch.object(deploy.socket,'socket',return_value=sock), patch.object(deploy.subprocess,'run') as run:
            run.return_value.stdout=''
            with self.assertRaisesRegex(RuntimeError,'no TCP listener was found'):
                deploy.check_port(8005,False,'')

    def test_owned_listener(self):
        with patch.object(deploy.Path, 'read_text', return_value='0::/system.slice/biometric.service\n'):
            self.assertTrue(deploy.receiver_owns_listener('LISTEN users:(("python",pid=42,fd=3))', '/system.slice/biometric.service'))

    def test_foreign_or_missing_owner_rejected(self):
        with patch.object(deploy.Path, 'read_text', return_value='0::/system.slice/other.service\n'):
            self.assertFalse(deploy.receiver_owns_listener('LISTEN users:(("python",pid=42,fd=3))', '/system.slice/biometric.service'))
        self.assertFalse(deploy.receiver_owns_listener('LISTEN 0 128 0.0.0.0:8005', '/system.slice/biometric.service'))

    def test_mixed_owners_rejected(self):
        with patch.object(deploy.Path, 'read_text', side_effect=['0::/system.slice/biometric.service','0::/system.slice/other.service']):
            self.assertFalse(deploy.receiver_owns_listener('LISTEN pid=42\nLISTEN pid=43', '/system.slice/biometric.service'))

    def test_busy_port_requires_verified_managed_service(self):
        sock=MagicMock()
        sock.__enter__.return_value.bind.side_effect=OSError(errno.EADDRINUSE,'busy')
        with patch.object(deploy.socket,'socket',return_value=sock), patch.object(deploy.subprocess,'run') as run, patch.object(deploy,'receiver_owns_listener',return_value=True):
            run.return_value.stdout='LISTEN pid=42'
            deploy.check_port(8005,True,'/system.slice/biometric.service')
            with self.assertRaisesRegex(RuntimeError,'No process was stopped'):
                deploy.check_port(8005,False,'')
            self.assertFalse(any('stop' in call.args[0] for call in run.call_args_list))
