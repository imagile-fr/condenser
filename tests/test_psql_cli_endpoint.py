import unittest
from unittest.mock import MagicMock, patch

from psql_database_creator import PsqlDatabaseCreator


def stub_connect():
    connect = MagicMock()
    connect.user = 'db_user'
    connect.password = 'secret'
    connect.db_name = 'source_db'
    connect.host = 'internal-db-host'
    connect.port = 5432
    connect.connection_host.return_value = '127.0.0.1'
    connect.connection_port.return_value = 54321
    return connect


class PsqlCliEndpointTests(unittest.TestCase):
    def _creator(self):
        creator = PsqlDatabaseCreator.__new__(PsqlDatabaseCreator)
        creator.source_dbc = stub_connect()
        creator.destination_dbc = stub_connect()
        creator.use_existing_dump = False
        return creator

    @patch('psql_database_creator.get_pg_bin_path', return_value='')
    @patch('psql_database_creator.subprocess.run')
    def test_pg_dump_pre_data_uses_tunnel_endpoint(self, run, _path):
        run.return_value = MagicMock(returncode=0, stdout=b'', stderr=b'')
        creator = self._creator()
        with patch.object(creator, 'run_psql'):
            creator.create()
        url = run.call_args[0][0][1]
        self.assertIn('@127.0.0.1:54321/', url)
        self.assertNotIn('internal-db-host', url)

    @patch('psql_database_creator.get_pg_bin_path', return_value='')
    @patch('psql_database_creator.subprocess.run')
    def test_pg_dump_post_data_uses_tunnel_endpoint(self, run, _path):
        run.return_value = MagicMock(returncode=0, stdout=b'', stderr=b'')
        creator = self._creator()
        with patch.object(creator, 'run_psql'):
            creator.add_constraints()
        url = run.call_args[0][0][1]
        self.assertIn('@127.0.0.1:54321/', url)
        self.assertNotIn('internal-db-host', url)

    @patch('psql_database_creator.get_pg_bin_path', return_value='')
    @patch('psql_database_creator.subprocess.run')
    def test_psql_restore_uses_tunnel_endpoint(self, run, _path):
        run.return_value = MagicMock(returncode=0, stdout=b'', stderr=b'')
        creator = self._creator()
        creator.run_psql('SELECT 1;')
        url = run.call_args[0][0][1]
        self.assertIn('@127.0.0.1:54321/', url)
        self.assertNotIn('internal-db-host', url)

    @patch('psql_database_creator.get_pg_bin_path', return_value='')
    @patch('psql_database_creator.subprocess.run')
    def test_destination_teardown_query_uses_tunnel_endpoint(self, run, _path):
        run.return_value = MagicMock(returncode=0, stdout=b'', stderr=b'')
        creator = self._creator()
        creator.run_query('SELECT 1')
        url = run.call_args[0][0][1]
        self.assertIn('@127.0.0.1:54321/', url)
        self.assertNotIn('internal-db-host', url)
