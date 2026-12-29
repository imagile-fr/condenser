import sys
import unittest
from unittest.mock import MagicMock, PropertyMock, patch

from db_connect import DbConnect


BASE = {
    'user_name': 'db_user',
    'host': 'internal-db-host',
    'db_name': 'source_db',
    'port': 5432,
    'password': 'secret',
}


class DirectConnectionTests(unittest.TestCase):
    def test_without_ssh_tunnel_uses_original_host_and_port(self):
        connect = DbConnect('postgres', dict(BASE))
        self.assertEqual(connect.connection_host(), 'internal-db-host')
        self.assertEqual(connect.connection_port(), 5432)

    def test_without_ssh_tunnel_does_not_import_sshtunnel(self):
        sys.modules.pop('sshtunnel', None)
        DbConnect('postgres', dict(BASE)).connection_host()
        self.assertNotIn('sshtunnel', sys.modules)


class SshTunnelConfigTests(unittest.TestCase):
    def test_missing_ssh_host_raises(self):
        info = dict(BASE)
        info['ssh_tunnel'] = {'ssh_username': 'ssh_user', 'ssh_password': 'x'}
        with self.assertRaises(Exception) as ctx:
            DbConnect('postgres', info)
        self.assertIn('ssh_host', str(ctx.exception))

    def test_missing_ssh_username_raises(self):
        info = dict(BASE)
        info['ssh_tunnel'] = {'ssh_host': 'gateway.example.com', 'ssh_password': 'x'}
        with self.assertRaises(Exception) as ctx:
            DbConnect('postgres', info)
        self.assertIn('ssh_username', str(ctx.exception))

    def test_empty_ssh_tunnel_block_raises(self):
        info = dict(BASE)
        info['ssh_tunnel'] = {}
        with self.assertRaises(Exception) as ctx:
            DbConnect('postgres', info)
        self.assertIn('ssh_host', str(ctx.exception))


class SshTunnelStartTests(unittest.TestCase):
    def _info(self, **tunnel):
        info = dict(BASE)
        defaults = {
            'ssh_host': 'gateway.example.com',
            'ssh_username': 'ssh_user',
            'ssh_password': 'ssh-secret',
        }
        defaults.update(tunnel)
        info['ssh_tunnel'] = defaults
        return info

    @patch('db_connect._start_ssh_tunnel')
    def test_connection_endpoint_is_local_bind(self, start_tunnel):
        tunnel = MagicMock()
        tunnel.local_bind_port = 54321
        start_tunnel.return_value = tunnel
        connect = DbConnect('postgres', self._info())
        self.assertEqual(connect.connection_host(), '127.0.0.1')
        self.assertEqual(connect.connection_port(), 54321)
        start_tunnel.assert_called_once()

    @patch('db_connect._start_ssh_tunnel')
    def test_remote_host_and_port_default_to_connection_host_and_port(self, start_tunnel):
        tunnel = MagicMock()
        tunnel.local_bind_port = 54321
        start_tunnel.return_value = tunnel
        DbConnect('postgres', self._info()).connection_host()
        kwargs = start_tunnel.call_args.kwargs
        self.assertEqual(kwargs['remote_bind_address'], ('internal-db-host', 5432))
        self.assertEqual(kwargs['local_bind_address'], ('127.0.0.1', 0))
        self.assertEqual(kwargs['ssh_address_or_host'], ('gateway.example.com', 22))

    @patch('db_connect._start_ssh_tunnel')
    def test_explicit_remote_and_local_ports_are_used(self, start_tunnel):
        tunnel = MagicMock()
        tunnel.local_bind_port = 5436
        start_tunnel.return_value = tunnel
        info = self._info(remote_host='localhost', remote_port=5432, local_port=5436, ssh_port=2222)
        DbConnect('postgres', info).connection_port()
        kwargs = start_tunnel.call_args.kwargs
        self.assertEqual(kwargs['remote_bind_address'], ('localhost', 5432))
        self.assertEqual(kwargs['local_bind_address'], ('127.0.0.1', 5436))
        self.assertEqual(kwargs['ssh_address_or_host'], ('gateway.example.com', 2222))

    @patch('db_connect._start_ssh_tunnel', side_effect=Exception('auth failed'))
    def test_tunnel_start_failure_raises(self, start_tunnel):
        connect = DbConnect('postgres', self._info())
        with self.assertRaises(Exception) as ctx:
            connect.connection_host()
        self.assertIn('auth failed', str(ctx.exception))

    @patch('db_connect._start_ssh_tunnel')
    def test_close_tunnel_stops_forwarder(self, start_tunnel):
        tunnel = MagicMock()
        tunnel.local_bind_port = 54321
        start_tunnel.return_value = tunnel
        connect = DbConnect('postgres', self._info())
        connect.connection_host()
        connect.close_tunnel()
        tunnel.close.assert_called_once()

    def test_close_tunnel_without_start_is_noop(self):
        DbConnect('postgres', dict(BASE)).close_tunnel()

    @patch('db_connect._start_ssh_tunnel')
    def test_source_and_destination_tunnels_are_independent(self, start_tunnel):
        source_tunnel = MagicMock()
        source_tunnel.local_bind_port = 1111
        dest_tunnel = MagicMock()
        dest_tunnel.local_bind_port = 2222
        start_tunnel.side_effect = [source_tunnel, dest_tunnel]
        source = DbConnect('postgres', self._info())
        dest = DbConnect('postgres', self._info())
        self.assertEqual(source.connection_port(), 1111)
        self.assertEqual(dest.connection_port(), 2222)
        source.close_tunnel()
        source_tunnel.close.assert_called_once()
        dest_tunnel.close.assert_not_called()
        self.assertEqual(dest.connection_port(), 2222)


class RealSshTunnelConstructorTests(unittest.TestCase):
    def _info(self, **tunnel):
        info = dict(BASE)
        defaults = {
            'ssh_host': 'gateway.example.com',
            'ssh_username': 'ssh_user',
            'ssh_password': 'ssh-secret',
        }
        defaults.update(tunnel)
        info['ssh_tunnel'] = defaults
        return info

    def _known_hosts_with_gateway(self):
        import tempfile
        from paramiko import RSAKey
        key = RSAKey.generate(2048)
        handle = tempfile.NamedTemporaryFile('w', delete=False)
        handle.write('gateway.example.com {0} {1}\n'.format(key.get_name(), key.get_base64()))
        handle.close()
        return handle.name, key

    def test_password_auth_is_accepted_by_sshtunnel(self):
        path, _key = self._known_hosts_with_gateway()

        with patch('db_connect._known_hosts_path', return_value=path), \
             patch('sshtunnel.SSHTunnelForwarder.start'), \
             patch('sshtunnel.SSHTunnelForwarder.local_bind_port', new_callable=PropertyMock, return_value=54321):
            connect = DbConnect('postgres', self._info())
            self.assertEqual(connect.connection_host(), '127.0.0.1')
            self.assertEqual(connect.connection_port(), 54321)
            self.assertIsNotNone(connect.ssh_tunnel.ssh_host_key)

    @patch('paramiko.agent.Agent.get_keys', return_value=[])
    def test_empty_ssh_agent_fallback_is_accepted_by_sshtunnel(self, _keys):
        path, _key = self._known_hosts_with_gateway()

        info = dict(BASE)
        info['ssh_tunnel'] = {
            'ssh_host': 'gateway.example.com',
            'ssh_username': 'ssh_user',
            'use_ssh_agent': True,
        }
        with patch('db_connect._known_hosts_path', return_value=path), \
             patch('sshtunnel.SSHTunnelForwarder.start'), \
             patch('sshtunnel.SSHTunnelForwarder.local_bind_port', new_callable=PropertyMock, return_value=54321):
            connect = DbConnect('postgres', info)
            self.assertEqual(connect.connection_host(), '127.0.0.1')

    def test_unknown_gateway_host_key_raises(self):
        import tempfile
        empty = tempfile.NamedTemporaryFile('w', delete=False)
        empty.close()
        with patch('db_connect._known_hosts_path', return_value=empty.name):
            connect = DbConnect('postgres', self._info())
            with self.assertRaises(Exception) as ctx:
                connect.connection_host()
            self.assertIn('known_hosts', str(ctx.exception))
