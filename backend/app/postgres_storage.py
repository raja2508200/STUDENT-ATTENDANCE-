"""PostgreSQL storage preserving the document repository contract."""
import json
import re
import threading
from contextlib import contextmanager
import psycopg
from .storage import Collection, Cursor, DatabaseError, DuplicateKeyError, matches


class PostgresDatabase:
    def __init__(self, url):
        self.url = url
        self.local = threading.local()
        self.lock = threading.RLock()
        self.collections = {}
        with self.transaction():
            self.connection.execute('CREATE TABLE IF NOT EXISTS documents (collection TEXT NOT NULL, id TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(collection,id))')

    @property
    def connection(self):
        connection = getattr(self.local, 'connection', None)
        if connection is None or connection.closed:
            self.local.connection = psycopg.connect(self.url, autocommit=True, connect_timeout=15)
        return self.local.connection

    def __getitem__(self, name):
        with self.lock:
            if name not in self.collections:
                self.collections[name] = PostgresCollection(self, name)
            return self.collections[name]

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        return self[name]

    @contextmanager
    def transaction(self):
        try:
            outer = not getattr(self.local, 'depth', 0)
            with self.connection.transaction():
                if outer:
                    # Preserve SQLite's serialized read/modify/write operations
                    # across all serverless instances; nested scopes use savepoints.
                    self.connection.execute('SELECT pg_advisory_xact_lock(741320826)')
                self.local.depth = getattr(self.local, 'depth', 0) + 1
                try:
                    yield
                finally:
                    self.local.depth -= 1
        except psycopg.IntegrityError as exc:
            raise DuplicateKeyError('Duplicate record') from exc
        except psycopg.Error as exc:
            raise DatabaseError('PostgreSQL operation failed') from exc

    def command(self, name):
        if name != 'ping':
            raise ValueError(name)
        self.connection.execute('SELECT 1').fetchone()
        return {'ok': 1}

    def close(self):
        connection = getattr(self.local, 'connection', None)
        if connection is not None:
            connection.close()
            self.local.connection = None


class PostgresCollection(Collection):
    def create_index(self, keys, unique=False, partialFilterExpression=None):
        if not unique:
            return
        fields = [key for key, _ in keys]
        if not all(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', field) for field in fields + [self.name]):
            raise ValueError('Invalid index identifier')
        expressions = ','.join("(COALESCE(body::jsonb ->> '%s', 'null'))" % field for field in fields)
        condition = "collection = '%s'" % self.name
        for field, rule in (partialFilterExpression or {}).items():
            if rule != {'$type': 'string'} or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', field):
                raise ValueError('Unsupported partial index')
            condition += " AND jsonb_typeof(body::jsonb -> '%s') = 'string'" % field
        name = 'unique_' + self.name + '_' + '_'.join(fields)
        with self.database.transaction():
            self.database.connection.execute(f'CREATE UNIQUE INDEX IF NOT EXISTS "{name}" ON documents ({expressions}) WHERE {condition}')

    def find(self, query=None):
        records = self.database.connection.execute('SELECT body FROM documents WHERE collection=%s', (self.name,)).fetchall()
        return Cursor([doc for row in records if matches(doc := json.loads(row[0]), query or {})])

    def _write(self, doc):
        self.database.connection.execute('INSERT INTO documents(collection,id,body) VALUES(%s,%s,%s) ON CONFLICT(collection,id) DO UPDATE SET body=excluded.body', (self.name, doc['_id'], json.dumps(doc)))

    def delete_many(self, query):
        with self.database.transaction():
            for doc in self.find(query):
                self.database.connection.execute('DELETE FROM documents WHERE collection=%s AND id=%s', (self.name, doc['_id']))
