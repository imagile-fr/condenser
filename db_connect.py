import config_reader
import psycopg2, mysql.connector
import os, pathlib, re, urllib, subprocess, os.path, json, getpass, time, sys, datetime

class DbConnect:

    def __init__(self, db_type, connection_info):
        requiredKeys = [
            'user_name',
            'host',
            'db_name',
            'port'
        ]

        for r in requiredKeys:
            if r not in connection_info.keys():
                raise Exception('Missing required key in database connection info: ' + r)

        self.ssh_tunnel = None
        self.ssh_config = connection_info.get('ssh_tunnel', None)
        if self.ssh_config is not None:
            if not isinstance(self.ssh_config, dict):
                raise Exception('ssh_tunnel must be a JSON object')
            if 'ssh_host' not in self.ssh_config:
                raise Exception('Missing required key in ssh_tunnel config: ssh_host')
            if 'ssh_username' not in self.ssh_config:
                raise Exception('Missing required key in ssh_tunnel config: ssh_username')
            if ('ssh_password' not in self.ssh_config and
                'ssh_private_key' not in self.ssh_config and
                not self.ssh_config.get('use_ssh_agent', False)):
                self.ssh_config['ssh_password'] = getpass.getpass('Enter SSH password for {0}@{1}: '.format(
                    self.ssh_config['ssh_username'], self.ssh_config['ssh_host']))

        if 'password' not in connection_info.keys():
            connection_info['password'] = getpass.getpass('Enter password for {0} on host {1}: '.format(connection_info['user_name'], connection_info['host']))

        self.user = connection_info['user_name']
        self.password = connection_info['password']
        self.host = connection_info['host']
        self.port = connection_info['port']
        self.db_name = connection_info['db_name']
        self.ssl_mode = connection_info['ssl_mode'] if 'ssl_mode' in connection_info else None
        self.__db_type = db_type.lower()
        self._connect_host = self.host
        self._connect_port = self.port

    def connection_host(self):
        self._ensure_tunnel()
        return self._connect_host

    def connection_port(self):
        self._ensure_tunnel()
        return self._connect_port

    def close_tunnel(self):
        if self.ssh_tunnel is not None:
            self.ssh_tunnel.close()
            self.ssh_tunnel = None
            print('SSH tunnel closed')

    def _ensure_tunnel(self):
        if self.ssh_config is None or self.ssh_tunnel is not None:
            return

        remote_host = self.ssh_config.get('remote_host', self.host)
        remote_port = self.ssh_config.get('remote_port', self.port)
        tunnel_kwargs = {
            'ssh_address_or_host': (self.ssh_config['ssh_host'], self.ssh_config.get('ssh_port', 22)),
            'ssh_username': self.ssh_config['ssh_username'],
            'remote_bind_address': (remote_host, remote_port),
            'local_bind_address': ('127.0.0.1', self.ssh_config.get('local_port', 0)),
        }

        using_ssh_agent = self.ssh_config.get('use_ssh_agent', False)
        if using_ssh_agent:
            tunnel_kwargs['allow_agent'] = True
            tunnel_kwargs['use_ssh_agent'] = True
        elif 'ssh_password' in self.ssh_config:
            tunnel_kwargs['ssh_password'] = self.ssh_config['ssh_password']
            tunnel_kwargs['allow_agent'] = False
            tunnel_kwargs['host_pkey_directories'] = []
        elif 'ssh_private_key' in self.ssh_config:
            tunnel_kwargs['ssh_pkey'] = self.ssh_config['ssh_private_key']
            if 'ssh_private_key_password' in self.ssh_config:
                tunnel_kwargs['ssh_private_key_password'] = self.ssh_config['ssh_private_key_password']
            tunnel_kwargs['allow_agent'] = False
            tunnel_kwargs['host_pkey_directories'] = []

        try:
            self.ssh_tunnel = _start_ssh_tunnel(**tunnel_kwargs)
            self._connect_host = '127.0.0.1'
            self._connect_port = self.ssh_tunnel.local_bind_port
            print('SSH tunnel established: {0}:{1} -> {2}:{3}'.format(
                self._connect_host, self._connect_port, remote_host, remote_port))
        except Exception as e:
            print('Error establishing SSH tunnel: {0}'.format(e))
            raise

    def get_db_connection(self, read_repeatable=False):
        self._ensure_tunnel()

        if self.__db_type == 'postgres':
            return PsqlConnection(self, read_repeatable)
        elif self.__db_type == 'mysql':
            return MySqlConnection(self, read_repeatable)
        else:
            raise ValueError('unknown db_type ' + self.__db_type)


def _known_hosts_path():
    return os.path.expanduser('~/.ssh/known_hosts')


def _gateway_host_key(ssh_host, ssh_port):
    import paramiko

    path = _known_hosts_path()
    host_keys = paramiko.HostKeys()
    if os.path.exists(path):
        host_keys.load(path)
    lookup = ssh_host if int(ssh_port) == 22 else '[{0}]:{1}'.format(ssh_host, ssh_port)
    entry = host_keys.lookup(lookup)
    if not entry:
        raise Exception('SSH host key for {0} not found in {1} (known_hosts). Connect once with ssh to record it.'.format(lookup, path))
    return list(entry.values())[0]


def _start_ssh_tunnel(**kwargs):
    import sshtunnel

    ssh_host, ssh_port = kwargs['ssh_address_or_host']
    kwargs['ssh_host_key'] = _gateway_host_key(ssh_host, ssh_port)

    use_ssh_agent = kwargs.pop('use_ssh_agent', False)
    if use_ssh_agent:
        import paramiko
        kwargs['allow_agent'] = True
        keys = paramiko.agent.Agent().get_keys()
        if keys:
            kwargs['ssh_pkey'] = keys[0]
            kwargs['host_pkey_directories'] = []
            print('Using SSH agent key for authentication to {0}'.format(ssh_host))
        else:
            print('Warning: No keys found in SSH agent. Falling back to other authentication methods.')

    tunnel = sshtunnel.SSHTunnelForwarder(**kwargs)
    tunnel.start()
    return tunnel

class DbConnection:
    def __init__(self, connection):
        self.connection = connection

    def commit(self):
        self.connection.commit()

    def close(self):
        self.connection.close()


class LoggingCursor:
    def __init__(self, cursor):
        self.inner_cursor = cursor

    def execute(self, query):
        start_time = time.time()
        if config_reader.verbose_logging():
            print('Beginning query @ {}:\n\t{}'.format(str(datetime.datetime.now()), query))
            sys.stdout.flush()
        retval = self.inner_cursor.execute(query)
        if config_reader.verbose_logging():
            print('\tQuery completed in {}s'.format(time.time() - start_time))
            sys.stdout.flush()
        return retval

    def __getattr__(self, name):
        return self.inner_cursor.__getattribute__(name)

    def __exit__(self, a, b, c):
        return self.inner_cursor.__exit__(a, b, c)

    def __enter__(self):
        return LoggingCursor(self.inner_cursor.__enter__())

# small wrapper to the connection class that gives us a common interface to the cursor()
# method across MySQL and Postgres. This one is for Postgres
class PsqlConnection(DbConnection):
    def __init__(self,  connect, read_repeatable):
        connection_string = 'dbname=\'{0}\' user=\'{1}\' password=\'{2}\' host={3} port={4}'.format(connect.db_name, connect.user, connect.password, connect.connection_host(), connect.connection_port())

        if connect.ssl_mode :
            connection_string = connection_string + ' sslmode={0}'.format(connect.ssl_mode)

        DbConnection.__init__(self, psycopg2.connect(connection_string))
        if read_repeatable:
            self.connection.isolation_level = psycopg2.extensions.ISOLATION_LEVEL_REPEATABLE_READ

    def cursor(self, name=None, withhold=False):
        return LoggingCursor(self.connection.cursor(name=name, withhold=withhold))


# small wrapper to the connection class that gives us a common interface to the cursor()
# method across MySQL and Postgres. This one is for MySQL
class MySqlConnection(DbConnection):
    def __init__(self,  connect, read_repeatable):
        DbConnection.__init__(self, mysql.connector.connect(host=connect.connection_host(), port=connect.connection_port(), user=connect.user, password=connect.password, database=connect.db_name))

        self.db_name = connect.db_name

        if read_repeatable:
            self.connection.start_transaction(isolation_level='REPEATABLE READ')

    def cursor(self, name=None, withhold=False):
        return LoggingCursor(self.connection.cursor())
