# PyBulk 🚀
[简体中文](README_CN.md) | English

PyBulk is a Python module that uses SQLAlchemy with PyMySQL to provide simple and fast bulk data writes. With PyBulk, you can insert or update thousands of records in just a few lines of code.

PyBulk uses SQLAlchemy's connection pool to reuse connections and minimize latency. It handles the low-level details of batched INSERT and UPDATE statements while protecting your database from overload.

Some of the main features of PyBulk include:
* **Simple API**: Insert bulk data with just a few function calls. No complicated setup required.
* **Speed**: Leverages SQLAlchemy's connection pool and batched updates to write thousands of records quickly.
* **Reliability**: Includes error handling and recovery mechanisms to handle transient database errors. Retries failed queries automatically.
* **Support for REPLACE INTO**: Upsert support allows you to replace existing records in a table or insert new ones.
* **Compatibility**: Works with MySQL, MariaDB and AWS RDS. Compatible with Python 2 and 3.

PyBulk allows you to focus on your application's logic rather than spending time building infrastructure to handle database load. It is a robust but lightweight solution ideal for batch data processing applications. 
## 💾 Installation

```
pip install pybulk
```

## 🔧 Usage:
```
import pybulk

cfg = {
'host': 'localhost',
'port':  3306,
'user':  'root',
'password': 'root',
'db': 'info',
'charset': 'utf8',
# Optional settings and their defaults
'max_retries': 5,
'interval': 1,
'connect_timeout': 20,
}

db = pybulk.client(cfg)

my_data = [
{'name': 'Peter', 'age': 21,},
{'name': 'Harry', 'age': 35,},
{'name': 'Mark', 'age': 40,},
]

db.push_data('student', my_data, size=2000)

updates = [
{'name': 'Peter Updated', 'id': 1},
{'name': 'Harry Updated', 'id': 2},
]
db.update_data('student', updates, key='id', size=1000)

# Connections are closed automatically when the program exits or the client
# is garbage collected. To release the connection pool immediately, call:

db.close()

# Or use a with statement to close automatically:

with pybulk.client(cfg) as db:
    db.push_data('student', my_data, size=2000)

# You can also run sql in pybulk like:

data = db.excute_sql('select * from school')
```

MySQL bulk updates select a strategy automatically. Parameterized multi-row CASE UPDATE is used for a database integer key when every supplied key is a unique integer. String keys, duplicate keys, and batches that cannot be split safely use row-by-row UPDATE statements in input order within the same SQLAlchemy transaction, preserving per-row trigger and automatic timestamp behavior. Wide updates automatically reduce the rows per CASE batch. Batches are also split using both `max_allowed_packet` and estimated byte sizes rather than row count alone. Missing IDs are not inserted. Omitted columns are not assigned by CASE, preserving ordinary values and database behavior such as ON UPDATE CURRENT_TIMESTAMP. The default client shares one SQLAlchemy connection pool for queries and updates, with PyMySQL as the underlying driver. `alchemy=False` retains the legacy direct-connection mode.

MySQL connections use `pool_pre_ping` by default. On disconnection, the failed connection is closed and a fresh connection is used for retry. `max_retries` excludes the initial attempt, and delays increase as `interval * 2^n`. `timeout` sets the default connection timeout, and `connect_timeout` overrides it. Read and write timeouts are not set, so slow queries are not interrupted by client-side timeouts. When connection retries are exhausted, pybulk raises `pybulk.DatabaseConnectionError`. Catch it separately and use `logger.error(str(e))` for a one-line log; do not use `logger.exception`, which would print a stack trace:

```
except pybulk.DatabaseConnectionError as e:
    logger.error(str(e))
```