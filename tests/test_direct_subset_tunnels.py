import unittest
from unittest.mock import MagicMock, patch

import direct_subset


class DirectSubsetTunnelCleanupTests(unittest.TestCase):
    @patch('direct_subset.result_tabulator')
    @patch('direct_subset.Subset')
    @patch('direct_subset.database_helper')
    @patch('direct_subset.db_creator')
    @patch('direct_subset.DbConnect')
    @patch('direct_subset.config_reader')
    def test_closes_both_tunnels_when_subset_fails(
        self, config_reader, db_connect_cls, db_creator, database_helper, subset_cls, _tabulator
    ):
        config_reader.get_db_type.return_value = 'postgres'
        config_reader.get_source_db_connection_info.return_value = {}
        config_reader.get_destination_db_connection_info.return_value = {}
        config_reader.get_excluded_tables.return_value = []
        source = MagicMock()
        dest = MagicMock()
        db_connect_cls.side_effect = [source, dest]
        database_helper.get_specific_helper.return_value.list_all_tables.return_value = []
        subset_cls.return_value.run_middle_out.side_effect = RuntimeError('boom')

        with self.assertRaises(RuntimeError):
            direct_subset.run_subset()

        source.close_tunnel.assert_called_once()
        dest.close_tunnel.assert_called_once()
