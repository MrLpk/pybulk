import time
import decimal
import re
import os
from collections import OrderedDict

os.environ.setdefault('SQLALCHEMY_SILENCE_UBER_WARNING', '1')

import pymysql
from sqlalchemy import create_engine, text


class DatabaseConnectionError(ConnectionError):
    def __init__(self, retries, error):
        self.retries = retries
        self.original_error = error
        message = str(error).replace('\r', ' ').replace('\n', ' ')
        super().__init__(f'数据库连接失败，重试次数已耗尽（{retries} 次）：{message}')


def str_quote(s):
    if s is None or isinstance(s, int) or isinstance(s, float):
        return s
    if isinstance(s, decimal.Decimal):
        return str(s)
    try:
        s = s.replace("\\'", "'")
        s = s.replace("'", "''")
        s = s.replace("\\", "\\\\")
    except Exception as e:
        print(s)
        raise e
    return s


class Database(object):
    is_sqllite = False
    def __init__(self, user=None, password=None, db=None, host='localhost', port=3306,
            charset='utf8', sqllite_path=None, recycle=300, size=50, timeout=20, interval=1,
            max_retries=5, connect_timeout=None):
        self.user = user
        self.pwd = password
        self.db = db
        self.host = host
        self.port = port
        self.charset = charset
        self.sqllite_path = sqllite_path
        self.recycle = recycle
        self.size = size
        self.timeout = timeout
        self.interval = interval
        self.max_retries = max_retries
        self.connect_timeout = timeout if connect_timeout is None else connect_timeout
        if self.max_retries < 0:
            raise ValueError('max_retries must be greater than or equal to 0')

    @staticmethod
    def is_disconnect_error(error):
        message = str(error).lower()
        return any(text in message for text in (
            'lost connection to',
            'mysql server has gone away',
            "can't connect to mysql server",
            'timed out',
        ))

    def retry_delay(self, retry):
        return self.interval * (2 ** retry)

    def connect(self):
        connection = pymysql.connect(
                            host=self.host,
                            port=self.port,
                            user=self.user,
                            password=self.pwd,
                            db=self.db,
                            charset=self.charset,
                            cursorclass=pymysql.cursors.DictCursor,
                            connect_timeout=self.connect_timeout)
        return connection

    def execute_sql_once(self, connection, sql):
        with connection.cursor() as cursor:
            cursor.execute(sql)
            result = cursor.fetchall()
            connection.commit()
            return result

    def execute_sql(self, sql):
        for attempt in range(self.max_retries + 1):
            connection = None
            try:
                connection = self.connect()
                return self.execute_sql_once(connection, sql)
            except Exception as e:
                if connection is not None:
                    try:
                        connection.close()
                    except Exception:
                        pass
                    connection = None
                if not self.is_disconnect_error(e):
                    raise
                if attempt >= self.max_retries:
                    raise DatabaseConnectionError(self.max_retries, e) from None
                delay = self.retry_delay(attempt)
                print(f'与数据库失去连接，{delay} 秒后进行第 {attempt + 1}/{self.max_retries} 次重试...')
                time.sleep(delay)
            finally:
                if connection is not None:
                    connection.close()

    def get_sql(self, parameters):
        if 'update' in parameters:
            sections = ['update']
            sections.append(parameters['update'])
            sections.append('set')
            s_sections = []
            k, v = '', ''
            if 'where' in parameters:
                k, _, v  = parameters['where'][0]
            for column, value in parameters['set'].items():
                # 此处似乎有bug 存在value = v的情况
                if column != k and value != v:
                    value = str_quote(value)
                    if value is None:
                        s_sections.append(f"`{column}`=null")
                    else:
                        s_sections.append(f"`{column}`='{value}'")
            if len(s_sections) > 1:
                s_sections = ', '.join(s_sections)
            else:
                s_sections = ''.join(s_sections)
            sections.append(s_sections)
        else:
            sections = ['select']
            if 'select' not in parameters:
                sections.append('*')
            else:
                sections.append(', '.join(parameters['select']))
            sections.append('from')
            sections.append(', '.join(parameters['from']))
        if 'join' in parameters:
            sections.append('t1 JOIN ( select id from')
            sections.append(', '.join(parameters['from']))
        if 'where' in parameters:
            sub_sections = []
            for item in parameters['where']:
                i = 0
                w_sections = []
                while i < len(item):
                    column, operator, value = item[i:i+3]
                    i += 3
                    if value == "":
                        break
                    if operator == 'equals':
                        if isinstance(value, str):
                            if not value.startswith(('t1.', 't2')):
                                value = "'".join(('', value, ''))
                        w_sections.append('='.join((column, value)))
                    elif operator == 'gte':
                        if isinstance(value, str):
                            value = "'".join(('', value, ''))
                        else:
                            value = str(value)
                        _s = ' >= '.join((column, value))
                        w_sections.append(_s)
                    elif operator == 'like':
                        _s = ' like '.join((column, '%'.join(("'", value, "'"))))
                        w_sections.append(_s)
                    elif operator == 'between':
                        if value[0] == "" or value[1] == "":
                            break
                        v1 = "'".join(('', value[0], ''))
                        v2 = "'".join(('', value[1], ''))
                        _s = ' between '.join((column, ' and '.join((v1, v2))))
                        w_sections.append(_s)
                    if i == 3:
                        w_sections[-1] = '(' + w_sections[-1]
                    if i == len(item):
                        w_sections[-1] = w_sections[-1] + ')'
                if len(w_sections) > 0:
                    sub_sections.append(' or '.join(w_sections))
            if len(sub_sections) > 0:
                sections.append('where')
                sections.append(' and '.join(sub_sections))
        if 'group_by' in parameters:
            sections.append('group by')
            sections.append(', '.join(parameters['group_by']))
        if 'order_by' in parameters:
            sections.append('order by')
            sen = ', '.join([' '.join(_o) for _o in parameters['order_by']])
            sections.append(sen)
        if 'limit' in parameters:
            sections.append('limit')
            sections.append(', '.join(parameters['limit']))
        if 'join' in parameters:
            sections.append(') t2 on t1.id=t2.id')
        sections.append(';')
        sql = ' '.join(sections)
        return sql

    def get_insert_sql(self, param, keys):
        sections = []
        if 'operator' not in param or param['operator'] == 'insert':
            sections.append('insert into')
        elif param['operator'] == 'ignore':
            sections.append('insert ignore into')
        elif param['operator'] == 'replace':
            sections.append('replace into')
        sections.append(param['table'])
        values = []
        datas = param['values']
        if not isinstance(datas, list):
            datas = [datas]
        for data in datas:
            vals = []
            for key in keys:
                try:
                    val = str_quote(data[key])
                except Exception as e:
                    print(data)
                    raise e
                if val is None:
                    vals.append("null")
                else:
                    vals.append("'{}'".format(val))
            values.append(','.join(vals).join(('(', ')')))
        sections.append('`, `'.join(keys).join(('(`', '`)')))
        sections.append('values')
        sections.append(','.join(values))
        sql = ' '.join(sections)
        return sql
    
    def not_warn(self):
        from warnings import filterwarnings
        filterwarnings('ignore',category=pymysql.Warning)

    def close(self):
        '''
        释放数据库资源
        直连模式下连接在每次执行完毕后即关闭，无需额外处理
        '''
        pass


class Dbalchemy(Database):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._engine = None
        self._update_key_types = {}
        self._max_allowed_packet = None

    @property
    def engine(self):
        if self._engine is None:
            if self.sqllite_path is not None:
                uri = 'sqlite+pysqlite:///%s' %self.sqllite_path
                self._engine = create_engine(uri)
                self.is_sqllite = True
            else:
                parma = 'mysql+pymysql://{}:{}@{}:{}/{}?charset={}'
                uri = parma.format(
                    self.user,
                    self.pwd,
                    self.host,
                    self.port,
                    self.db,
                    self.charset)
                self._engine = create_engine(
                    uri,
                    pool_size=self.size,
                    pool_recycle=self.recycle,
                    pool_pre_ping=True,
                    connect_args={
                        'connect_timeout': self.connect_timeout,
                    })
        return self._engine

    def connect(self):
        return self.engine.connect()

    def _identifier_parts(self, identifier):
        parts = re.findall(r'`(?:``|[^`])*`|[^.]+', identifier)
        parsed = []
        for part in parts:
            part = part.strip()
            if len(part) >= 2 and part.startswith('`') and part.endswith('`'):
                part = part[1:-1].replace('``', '`')
            parsed.append(part)
        return parsed

    def _quote_identifier(self, identifier):
        preparer = self.engine.dialect.identifier_preparer
        return '.'.join(
            preparer.quote_identifier(part)
            for part in self._identifier_parts(identifier)
        )

    def get_update_key_type(self, storage_type, key):
        table_parts = self._identifier_parts(storage_type)
        key_parts = self._identifier_parts(key)
        if len(table_parts) not in (1, 2) or len(key_parts) != 1:
            return None
        schema = self.db if len(table_parts) == 1 else table_parts[0]
        table = table_parts[-1]
        column = key_parts[0]
        cache_key = (schema, table, column)
        if cache_key in self._update_key_types:
            return self._update_key_types[cache_key]

        try:
            with self.engine.begin() as conn:
                row = conn.execute(text(
                    'SELECT data_type FROM information_schema.columns '
                    'WHERE table_schema=:schema AND table_name=:table AND column_name=:column'
                ), {'schema': schema, 'table': table, 'column': column}).fetchone()
        except Exception:
            return None
        result = row[0] if row is not None else None
        self._update_key_types[cache_key] = result
        return result

    def is_update_key_safe_for_case(self, storage_type, datas, key):
        if self.engine.dialect.name != 'mysql':
            return False
        key_values = []
        for data in datas:
            value = data[key]
            if type(value) is not int:
                return False
            key_values.append(value)
        if len(set(key_values)) != len(key_values):
            return False
        return self.get_update_key_type(storage_type, key) in (
            'tinyint', 'smallint', 'mediumint', 'int', 'bigint',
        )

    def get_max_allowed_packet(self):
        if self._max_allowed_packet is None:
            try:
                with self.engine.begin() as conn:
                    self._max_allowed_packet = conn.execute(
                        text('SELECT @@max_allowed_packet')
                    ).scalar()
            except Exception:
                return None
        return self._max_allowed_packet

    @staticmethod
    def _estimate_param_size(value):
        if value is None:
            return 4
        if isinstance(value, bytes):
            return 4 * len(value) + 2
        if isinstance(value, str):
            encoded = value.encode('utf-8')
        else:
            encoded = str(value).encode('utf-8')
        return 2 * len(encoded) + 2

    def estimate_update_row_size(self, data, key):
        columns = [column for column in data if column != key]
        size = 64 * (len(columns) + 1)
        size += (len(columns) + 1) * self._estimate_param_size(data[key])
        for column in columns:
            size += self._estimate_param_size(data[column])
        return size

    def get_batch_update_sql(self, storage_type, datas, key='id'):
        merged = OrderedDict()
        for data in datas:
            key_value = data[key]
            if key_value not in merged:
                merged[key_value] = OrderedDict()
            merged[key_value].update(data)

        rows = list(merged.values())
        columns = OrderedDict()
        for data in rows:
            for column in data:
                if column != key:
                    columns[column] = None
        if not columns:
            return None, None

        key_sql = self._quote_identifier(key)
        params = {}
        key_names = []
        for index, data in enumerate(rows):
            name = 'key_%d' % index
            key_names.append(name)
            params[name] = data[key]

        assignments = []
        for column_index, column in enumerate(columns):
            column_sql = self._quote_identifier(column)
            whens = []
            for row_index, data in enumerate(rows):
                if column not in data:
                    continue
                value_name = 'value_%d_%d' % (column_index, row_index)
                params[value_name] = data[column]
                whens.append('WHEN :%s THEN :%s' % (key_names[row_index], value_name))
            assignments.append('%s = CASE %s %s ELSE %s END' % (
                column_sql,
                key_sql,
                ' '.join(whens),
                column_sql,
            ))

        sql = 'UPDATE %s SET %s WHERE %s IN (%s)' % (
            self._quote_identifier(storage_type),
            ', '.join(assignments),
            key_sql,
            ', '.join(':%s' % name for name in key_names),
        )
        return text(sql), params

    def get_batch_update_statements(self, storage_type, datas, key='id'):
        merged = OrderedDict()
        for data in datas:
            key_value = data[key]
            if key_value not in merged:
                merged[key_value] = OrderedDict()
            merged[key_value].update(data)

        groups = OrderedDict()
        for data in merged.values():
            columns = tuple(sorted(column for column in data if column != key))
            if not columns:
                continue
            if columns not in groups:
                groups[columns] = []
            groups[columns].append(data)

        statements = []
        for rows in groups.values():
            statements.append(self.get_batch_update_sql(storage_type, rows, key))
        return statements

    def execute_sql_once(self, connection, sql):
        with connection.begin():
            result = connection.exec_driver_sql(
                sql, execution_options={'no_parameters': True}
            )
            if result.returns_rows:
                return result.fetchall()
            return None

    def close(self):
        '''
        断开与数据库的连接，销毁连接池中的所有连接
        调用后对象仍可继续使用，连接池会在下次使用时自动重建
        '''
        if self._engine is not None:
            self._engine.dispose()
            self._engine = None
            self._max_allowed_packet = None

