import unittest
from unittest.mock import MagicMock

from mysql_database_creator import connection_args


class MysqlCliEndpointTests(unittest.TestCase):
    def test_connection_args_use_tunnel_endpoint(self):
        connect = MagicMock()
        connect.user = 'db_user'
        connect.password = 'secret'
        connect.host = 'internal-db-host'
        connect.port = 3306
        connect.connection_host.return_value = '127.0.0.1'
        connect.connection_port.return_value = 33061
        args = connection_args(connect)
        self.assertIn('--host=127.0.0.1', args)
        self.assertIn('--port=33061', args)
        self.assertNotIn('--host=internal-db-host', args)
        self.assertNotIn('--port=3306', args)
