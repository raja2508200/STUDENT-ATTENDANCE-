"""SQLite document storage for the classroom repository API.

Writes and unique constraints run inside SQLite transactions. No database server is needed.
"""
import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from uuid import uuid4


class DatabaseError(Exception):
    pass


class DuplicateKeyError(DatabaseError):
    pass


class UpdateOne:
    def __init__(self, query, update, upsert=False):
        self.query, self.update, self.upsert = query, update, upsert


def values(document, path):
    parts = path.split('.')
    current = [document]
    for part in parts:
        current = [item[part] for value in current
                   for item in (value if isinstance(value, list) else [value])
                   if isinstance(item, dict) and part in item]
    return current


def matches(document, query):
    for key, expected in query.items():
        if key == '$or':
            if not any(matches(document, branch) for branch in expected):
                return False
            continue
        found = values(document, key)
        if not isinstance(expected, dict):
            if expected not in found and not (expected is None and not found):
                return False
            continue
        for operator, operand in expected.items():
            if operator == '$exists':
                passed = bool(found) == operand
            elif operator == '$type':
                passed = operand == 'string' and any(isinstance(v, str) for v in found)
            elif operator == '$in':
                passed = any(v in operand for v in found)
            elif operator == '$regex':
                flags = re.I if 'i' in expected.get('$options', '') else 0
                passed = any(re.search(operand, str(v), flags) for v in found)
            elif operator == '$options':
                continue
            elif operator in ('$lt', '$lte', '$gt', '$gte'):
                def compare(v):
                    if v is None:
                        return False
                    if operator == '$lt': return v < operand
                    if operator == '$lte': return v <= operand
                    if operator == '$gt': return v > operand
                    return v >= operand
                passed = any(compare(v) for v in found)
            else:
                raise ValueError(f'Unsupported query operator: {operator}')
            if not passed:
                return False
    return True


class Cursor:
    def __init__(self, documents):
        self.documents = documents

    def __iter__(self):
        return iter(self.documents)

    def sort(self, field, direction=1):
        self.documents.sort(key=lambda d: (d.get(field) is not None, d.get(field)), reverse=direction < 0)
        return self

    def skip(self, count):
        self.documents = self.documents[count:]
        return self

    def limit(self, count):
        if count:
            self.documents = self.documents[:count]
        return self


class Database:
    def __init__(self, filename):
        if str(filename) != ':memory:':
            Path(filename).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(filename), check_same_thread=False, isolation_level=None, timeout=30)
        self.connection.execute('PRAGMA journal_mode=WAL')
        self.connection.execute('CREATE TABLE IF NOT EXISTS documents (collection TEXT NOT NULL, id TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(collection,id))')
        self.lock = threading.RLock()
        self.depth = 0
        self.collections = {}

    def __getitem__(self, name):
        if name not in self.collections:
            self.collections[name] = Collection(self, name)
        return self.collections[name]

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        return self[name]

    @contextmanager
    def transaction(self):
        with self.lock:
            outer = self.depth == 0
            if outer:
                self.connection.execute('BEGIN IMMEDIATE')
            self.depth += 1
            try:
                yield
                if outer:
                    self.connection.execute('COMMIT')
            except Exception:
                if outer:
                    self.connection.execute('ROLLBACK')
                raise
            finally:
                self.depth -= 1

    def command(self, name):
        if name != 'ping':
            raise ValueError(name)
        with self.lock:
            self.connection.execute('SELECT 1').fetchone()
        return {'ok': 1}

    def close(self):
        self.connection.close()


class Collection:
    def __init__(self, database, name):
        self.database, self.name = database, name

    def create_index(self, keys, unique=False, partialFilterExpression=None):
        if not unique:
            return
        fields = [key for key, _ in keys]
        # Field and collection names originate only from repository index definitions.
        if not all(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', field) for field in fields + [self.name]):
            raise ValueError('Invalid index identifier')
        expressions = ','.join("COALESCE(json_extract(body, '$.%s'), 'null')" % field for field in fields)
        condition = "collection = '%s'" % self.name
        if partialFilterExpression:
            for field, rule in partialFilterExpression.items():
                if rule != {'$type': 'string'} or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', field):
                    raise ValueError('Unsupported partial index')
                condition += " AND json_type(body, '$.%s') = 'text'" % field
        name = 'unique_' + self.name + '_' + '_'.join(fields)
        with self.database.lock:
            self.database.connection.execute(f'CREATE UNIQUE INDEX IF NOT EXISTS "{name}" ON documents ({expressions}) WHERE {condition}')

    def find(self, query=None):
        with self.database.lock:
            records = self.database.connection.execute('SELECT body FROM documents WHERE collection=?', (self.name,)).fetchall()
        return Cursor([doc for row in records if matches(doc := json.loads(row[0]), query or {})])

    def find_one(self, query=None):
        return next(iter(self.find(query)), None)

    def count_documents(self, query):
        return len(list(self.find(query)))

    def _write(self, doc):
        try:
            self.database.connection.execute('INSERT INTO documents(collection,id,body) VALUES(?,?,?) ON CONFLICT(collection,id) DO UPDATE SET body=excluded.body', (self.name, doc['_id'], json.dumps(doc)))
        except sqlite3.IntegrityError as exc:
            raise DuplicateKeyError(str(exc)) from exc

    def insert_one(self, document, **kwargs):
        doc = deepcopy(document)
        doc.setdefault('_id', uuid4().hex)
        with self.database.transaction():
            if self.find_one({'_id': doc['_id']}):
                raise DuplicateKeyError('Duplicate identity')
            self._write(doc)
        return doc['_id']

    def update_one(self, query, update, upsert=False, **kwargs):
        with self.database.transaction():
            old = self.find_one(query)
            if old is None and not upsert:
                return None
            doc = deepcopy(old) if old else {k: v for k, v in query.items() if not k.startswith('$') and not isinstance(v, dict)}
            doc.setdefault('_id', uuid4().hex)
            for op, changes in update.items():
                if op == '$set' or (op == '$setOnInsert' and old is None):
                    doc.update(deepcopy(changes))
                elif op == '$setOnInsert':
                    continue
                elif op == '$unset':
                    for key in changes: doc.pop(key, None)
                elif op == '$inc':
                    for key, amount in changes.items(): doc[key] = doc.get(key, 0) + amount
                elif op == '$pull':
                    for key, condition in changes.items():
                        doc[key] = [item for item in doc.get(key, []) if not matches(item, condition)]
                else:
                    raise ValueError(f'Unsupported update operator: {op}')
            self._write(doc)
            return old

    def find_one_and_update(self, query, update):
        return self.update_one(query, update)

    def delete_many(self, query):
        with self.database.transaction():
            for doc in self.find(query):
                self.database.connection.execute('DELETE FROM documents WHERE collection=? AND id=?', (self.name, doc['_id']))

    def bulk_write(self, operations, ordered=True, **kwargs):
        with self.database.transaction():
            for operation in operations:
                self.update_one(operation.query, operation.update, upsert=operation.upsert)
