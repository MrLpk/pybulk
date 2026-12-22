# PyBulk 🚀

PyBulk是一个Python模块，通过SQLAlchemy和PyMySQL实现了简单且快速的批量数据写入功能。使用PyBulk，你可以使用几行代码将数千条记录插入或更新到数据库表中。

PyBulk默认使用SQLAlchemy连接池高效地复用连接和最小化延迟。它处理批量INSERT和UPDATE的底层细节，同时保护数据库不受过载。

PyBulk的一些主要特点包括：

* **简单API**：只需使用几个函数调用即可插入批量数据，无需复杂的设置。
* **速度**：利用SQLAlchemy连接池和批量UPDATE快速写入数千条记录。
* **可靠性**：包括错误处理和重试机制，可以处理瞬时数据库错误。自动重试失败的查询。
* **支持REPLACE INTO**：支持更新已存在的记录或插入新记录。
* **兼容性**：可与MySQL、SQLite等使用SQL语句的数据库。

PyBulk让你可以专注于程序的逻辑本身，而不必花费时间构建处理数据库负载的基础设施。它是一个强大但轻量级的解决方案，非常适合批量写入大量数据的场景，比如爬虫、大数据开发等，相当好用。

## 💾 安装

PyBulk需要在Python3及以上版本中使用。可以通过以下命令安装：

```
pip install pybulk
```

## 🔧 使用示例:

连接数据库
在使用PyBulk之前，需要先连接到目标数据库。PyBulk支持MySQL和SQLite数据库。

```
import pybulk

cfg = {
'host': 'localhost',
'port':  3306,
'user':  'root',
'password': 'root',
'db': 'info',
'charset': 'utf8',
# 以下为可选参数，默认值如下
'max_retries': 5,
'interval': 1,
'connect_timeout': 20,
}

# 创建db
db = pybulk.client(cfg)

# 创建SQLlite db
db = pybulk.client(sqllite_path="db_path")

```

MySQL 连接默认启用 `pool_pre_ping`。断连后会关闭失效连接并换新连接重试，`max_retries` 是不包含首次执行的最大重试次数，等待时间按 `interval * 2^n` 递增。`timeout` 设置默认连接超时，`connect_timeout` 可覆盖该值。不设置读取和写入超时，慢 SQL 不会被客户端读/写超时中断。连接重试次数耗尽后会抛出 `pybulk.DatabaseConnectionError`。调用方应单独捕获并使用 `logger.error(str(e))` 记录一行日志；不要使用 `logger.exception`，否则仍会输出堆栈：

```
except pybulk.DatabaseConnectionError as e:
    logger.error(str(e))
```

写入数据
```
my_data = [
{'name': 'Peter', 'age': 21,},
{'name': 'Harry', 'age': 35,},
{'name': 'Mark', 'age': 40,},
]

db.push_data('student', my_data, size=2000)
```

更新数据
```
update=[{'name': 'name1', 'id':1}, {'name': 'name2', 'id':2}]
db.update_data('student', update, key='id', size=1000)
```

MySQL批量更新会自动选择策略：数据库整数键且输入为唯一整数时，使用参数绑定的多行CASE UPDATE；字符串键、重复键或无法安全分批的数据，则在同一个SQLAlchemy事务内按输入顺序逐条UPDATE，以保留触发器和自动时间戳的逐行语义。宽表会自动减少每个CASE批次的行数；批次还会结合`max_allowed_packet`和估算字节大小拆分，避免只按行数分批导致大字段失败。不存在的ID不会被插入；未提供的字段不会由CASE赋值，普通字段保持原值，`ON UPDATE CURRENT_TIMESTAMP`等数据库自动更新行为保持不变。默认客户端的查询和更新共用SQLAlchemy连接池，PyMySQL仅作为底层驱动；`alchemy=False`仍保留原来的直连模式。

REPLACE INTO
```
db.replace_data('student', my_data, size=2000)
```

清除数据

```
db.clean_table('student')
# 相当于TRUNCATE student
```

当然，你也可以自己写SQL进行执行
```
data = db.excute_sql('select * from school')
```

断开连接

程序退出或对象被回收时会自动断开与数据库的连接（销毁连接池中的所有连接），无需手动处理。

如需在使用完毕后立即释放连接，也可以显式调用 `close()`：

```
db.close()
```

或使用 `with` 语句，退出时自动断开：

```
with pybulk.client(cfg) as db:
    db.push_data('student', my_data, size=2000)
```

调用 `close()` 后对象仍可继续使用，连接池会在下次使用时自动重建。
