import time
import math
import weakref

from sqlalchemy import text

from . import base_db


class DBInterface(object):

    def __init__(self, db_setting=None, alchemy=True):
        self.deadlock_retry = 5
        self.deadlock_sleep = 2.5
        if alchemy:
            self.db = base_db.Dbalchemy(**db_setting)
        else:
            self.db = base_db.Database(**db_setting)
        # 程序退出或对象被回收时自动断开连接，使用方无需显式调用 close()
        # 注意 finalizer 不能持有 self 的引用，否则对象永远无法被回收
        self._finalizer = weakref.finalize(self, self.db.close)
            
    def push_data(self, storage_type, datas, size=200, keys=None):
        '''
        往指定表添加数据，遇到重复数据时忽略 
        param：storage_type，表名 
        param：datas，数据 
        '''  
        if len(datas) == 0:
            return
        if keys is None:
            keys = datas[0].keys()
        self.insert(storage_type, datas, operator='ignore', size=size, keys=keys) 
 
    def replace_data(self, storage_type, datas, size=200, keys=None): 
        ''' 
        往指定表添加数据，遇到重复数据时，删除原有数据后再插入 
        param：storage_type，表名 
        param：datas，数据 
        '''  
        if len(datas) == 0:
            return
        if keys is None:
            keys = datas[0].keys()
        self.insert(storage_type, datas, operator='replace', size=size, keys=keys) 
 
    def insert(self, storage_type, datas, operator, size, keys):
        '''
        往指定表添加数据
        param：storage_type，表名
        param：datas，数据
        param：operator, 操作
        '''
        total = len(datas)
        if total % size == 0:
            max_pg = total // size
        else:
            max_pg = (total // size) + 1
        for pg in range(max_pg):
            start = pg * size
            end = (pg + 1) * size
            params = {
                'operator': operator,
                'table': storage_type,
                'values': datas[start:end],
            }
            if self.db.is_sqllite:
                params['operator'] = 'insert'
            sql = self.db.get_insert_sql(params, keys=keys)
            for _ in range(self.deadlock_retry):
                try:
                    self.db.execute_sql(sql)
                    break
                except base_db.DatabaseConnectionError:
                    raise
                except Exception as e:
                    if 'Deadlock found when trying to get lock;' in str(e):
                            if _ == self.deadlock_retry - 1:
                                print(sql[:2500])
                                raise
                            else:
                                time.sleep(self.deadlock_sleep)
                                continue
                    else:
                        print(sql[:2500])
                        raise

    def update_same_val(self, table, vals, ids, key='id', size=1000):
        '''
        更新数据，当所有要更新的值都相同时才可以使用
        '''
        if len(ids) == 0:
            return
        sql = [f'update {table} set']
        _vals = []
        for k, v in vals.items():
            if type(v) is str:
                _v = v.replace('"', '""').replace("\\", "\\\\")
                _vals.append(f'''{k}="{_v}"''')
            elif type(v) in (int, float):
                _vals.append(f'{k}={v}')
            elif v is None:
                _vals.append(f'{k}=null')
            else:
                raise Exception(f'update_same_val val type error:{type(v)}')
        sql.append(','.join(_vals))
        for pg in range(math.ceil(len(ids)/size)):
            start, end = pg*size, (pg+1)*size
            if type(ids[0]) is str:
                _ids = []
                for x in ids[start:end]:
                    x = x.replace('"', '""').replace("\\", "\\\\")
                    _ids.append(f'"{x}"')
                ids_txt = ','.join(_ids)
                where_sql = f'where {key} in ({ids_txt})'
            elif type(ids[0]) in (int, float):
                ids_txt = ','.join((str(x)for x in ids[start:end]))
                where_sql = f'where {key} in ({ids_txt})'
            else:
                raise Exception(f'update_same_val id type error:{ids[0]}')
            for _ in range(self.deadlock_retry):
                try:
                    self.db.execute_sql(' '.join(sql + [where_sql]))
                    break
                except base_db.DatabaseConnectionError:
                    raise
                except Exception as e:
                    if 'Deadlock found when trying to get lock;' in str(e):
                        if _ == self.deadlock_retry - 1:
                            print(sql)
                            raise
                        else:
                            time.sleep(self.deadlock_sleep)
                            continue
                    else:
                        print(sql[:2500])
                        raise

    def _update_data(self, storage_type, datas, key='id'):
        '''
        非事务方式更新数据，不适合大批量数据更新
        
        param：storage_type，表名
        param：datas，数据
        param：key，主键
        '''
        if len(datas) == 0:
            return
        for _data in datas:
            params = {
                'update': storage_type,
                'set': _data,
                'where':[
                    (key, 'equals', str(_data[key])),
                ],
            }
            sql = self.db.get_sql(params)
            try:
                self.db.execute_sql(sql)
            except base_db.DatabaseConnectionError:
                raise
            except Exception:
                print(_data)
                print(sql)
                raise
            
    def update_data(self, storage_type, datas, key='id', size=1000):
        '''
        批量更新数据，采用事务方式

        param：storage_type，表名
        param：datas，数据
        param：key，主键
        '''
        return self.batch_update(storage_type, datas, key, size=size)

    def batch_update(self, storage_type, datas, key='id', size=1000):
        '''
        批量更新数据，采用事务方式

        param：storage_type，表名
        param：datas，数据
        param：key，主键
        '''
        if len(datas) == 0:
            return
        for pg in range(0, len(datas), size):
            _datas = datas[pg:pg + size]
            if self.db.is_sqllite:
                self._update_data(storage_type, _datas, key)
            else:
                self._batch_update(storage_type, _datas, key)

    def _batch_update(self, storage_type, datas, key='id'):
        '''
        批量更新数据，采用事务方式

        param：storage_type，表名
        param：datas，数据
        param：key，主键
        '''
        if len(datas) == 0:
            return
        if not isinstance(self.db, base_db.Dbalchemy):
            return self._batch_update_pymysql(storage_type, datas, key)

        if not self.db.is_update_key_safe_for_case(storage_type, datas, key):
            statements = self._get_row_update_statements(storage_type, datas, key)
        else:
            statements = self._get_case_update_statements(storage_type, datas, key)
            if statements is None:
                statements = self._get_row_update_statements(storage_type, datas, key)
        return self._execute_update_statements(statements)

    def _get_row_update_statements(self, storage_type, datas, key):
        table_sql = self.db._quote_identifier(storage_type)
        key_sql = self.db._quote_identifier(key)
        statements = []
        for data in datas:
            columns = [column for column in data if column != key]
            if not columns:
                continue
            params = {'key': data[key]}
            assignments = []
            for index, column in enumerate(columns):
                name = 'value_%d' % index
                params[name] = data[column]
                assignments.append('%s=:%s' % (
                    self.db._quote_identifier(column),
                    name,
                ))
            sql = 'UPDATE %s SET %s WHERE %s=:key' % (
                table_sql,
                ', '.join(assignments),
                key_sql,
            )
            statements.append((text(sql), params))
        return statements

    def _get_case_update_statements(self, storage_type, datas, key):
        max_packet = self.db.get_max_allowed_packet()
        if not isinstance(max_packet, int) or max_packet < 2:
            return None
        limit = max_packet // 2
        columns = {
            column
            for data in datas
            for column in data
            if column != key
        }
        row_limit = max(25, min(1000, 2000 // max(1, len(columns))))
        statements = []
        batch = []
        batch_size = 0
        for data in datas:
            row_size = self.db.estimate_update_row_size(data, key)
            if row_size > limit:
                return None
            if batch and (len(batch) >= row_limit or batch_size + row_size > limit):
                statements.extend(self.db.get_batch_update_statements(
                    storage_type, batch, key,
                ))
                batch = []
                batch_size = 0
            batch.append(data)
            batch_size += row_size
        if batch:
            statements.extend(self.db.get_batch_update_statements(
                storage_type, batch, key,
            ))
        return statements

    def _execute_update_statements(self, statements):
        if not statements:
            return

        deadlock_attempt = 0
        reconnect_attempt = 0
        while True:
            statement = None
            try:
                with self.db.engine.begin() as conn:
                    for statement, params in statements:
                        conn.execute(statement, params)
                return
            except Exception as e:
                message = str(e)
                if ('Deadlock found when trying to get lock;' in message
                        and deadlock_attempt + 1 < self.deadlock_retry):
                    deadlock_attempt += 1
                    time.sleep(self.deadlock_sleep)
                    continue
                if self.db.is_disconnect_error(e):
                    if reconnect_attempt >= self.db.max_retries:
                        raise base_db.DatabaseConnectionError(self.db.max_retries, e) from None
                    delay = self.db.retry_delay(reconnect_attempt)
                    reconnect_attempt += 1
                    print(f'与数据库失去连接，{delay} 秒后进行第 {reconnect_attempt}/{self.db.max_retries} 次重试...')
                    time.sleep(delay)
                    continue
                if statement is not None:
                    print(str(statement)[:2500])
                raise

    def _batch_update_pymysql(self, storage_type, datas, key='id'):
        for attempt in range(self.db.max_retries + 1):
            conn = None
            sql = None
            try:
                conn = self.db.connect()
                with conn.cursor() as cursor:
                    for _data in datas:
                        params = {
                            'update': storage_type,
                            'set': _data,
                            'where':[
                                (key, 'equals', str(_data[key])),
                            ],
                        }
                        sql = self.db.get_sql(params)
                        for _ in range(self.deadlock_retry):
                            try:
                                cursor.execute(sql)
                                break
                            except Exception as e:
                                if 'Deadlock found when trying to get lock;' in str(e):
                                    if _ == self.deadlock_retry - 1:
                                        raise
                                    else:
                                        time.sleep(self.deadlock_sleep)
                                        continue
                                else:
                                    raise
                conn.commit()
                return
            except Exception as e:
                if conn is not None:
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                if not self.db.is_disconnect_error(e):
                    if sql is not None:
                        print(sql[:2500])
                    raise
                if attempt >= self.db.max_retries:
                    raise base_db.DatabaseConnectionError(self.db.max_retries, e) from None
                if conn is not None:
                    conn.close()
                    conn = None
                delay = self.db.retry_delay(attempt)
                print(f'与数据库失去连接，{delay} 秒后进行第 {attempt + 1}/{self.db.max_retries} 次重试...')
                time.sleep(delay)
            finally:
                if conn is not None:
                    conn.close()

    def execute_sql(self, sql):
        '''
        执行一次SQL
        param:sql,SQL语句
        '''
        return self.db.execute_sql(sql)

    def sign_length(self, storage_type, sign='sign'):
        '''
        获取指定表sign字段的数量
        param：storage_type，表名
        '''
        params = {
            'select': ['count(%s)' %sign],
            'from': [storage_type],
        }
        sql = self.db.get_sql(params)
        data = self.db.execute_sql(sql)
        return data[0][0]

    def get_signs_in_set(self, storage_type, sign='sign'):
        '''
        获取指定表所有sign字段内容
        param：storage_type，表名
        '''
        result = set()
        limit = 100000
        for pg in range(99999):
            sql = ' '.join((
                'select %s' %sign,
                'from %s' %storage_type,
                'order by id',
                'limit %d, %d' %(pg * limit, limit),
            ))
            datas = self.db.execute_sql(sql)
            if len(datas) == 0:
                break
            for data in datas:
                result.add(data[sign])
        return result

    def clean_table(self, table_name):
        self.execute_sql('TRUNCATE %s' %table_name)

    def rename(self, old_name, new_name):
        '''
        重命名
        '''
        sql = '\n'.join((
            'ALTER TABLE `%s`' %old_name,
            'RENAME TO `%s`;' %new_name,
        ))
        self.execute_sql(sql)

    def exist_table(self, table_name):
        '''
        检查表是否存在
        '''
        sql = f'show tables like "{table_name}"'
        return True if len(self.execute_sql(sql)) > 0 else False

    def get_column_names(self, table_name):
        '''
        获取数据表的所有字段名称
        '''
        sql = ' '.join((
            'select column_name from information_schema.columns',
            f'where table_name="{table_name}"',
        ))
        res = self.execute_sql(sql)
        try:
            return [x['column_name']for x in res]
        except Exception as e:
            return [x['COLUMN_NAME']for x in res]

    def get_same_keys(self, keys, table):
        '''
        将两份字段列表进行对比，找出相同的字段名称
        params:
            keys(list) 第一份字段名列表
            table(str) 数据表名称，用来确定目标表
        '''
        db_keys = self.get_column_names(table)
        return set(keys) & set(db_keys)

    def not_warn(self):
        '''
        pymysql不要进行警告
        '''
        self.db.not_warn()
        
    def all_tb_name(self, db_name):
        sql = ' '.join((
            'select table_name',
            'from information_schema.tables',
            f'where table_schema="{db_name}"'
        ))
        res = self.execute_sql(sql)
        return [x['table_name']for x in res]
    
    def close(self):
        '''
        断开与数据库的连接，释放连接池中的所有连接
        程序退出或对象被回收时会自动调用，一般无需手动执行
        调用后对象仍可继续使用，连接池会在下次使用时自动重建
        '''
        db = getattr(self, 'db', None)
        if db is not None:
            db.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

CLS_NAME = DBInterface
