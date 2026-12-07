import json
import sqlite3
from contextlib import contextmanager


class SQLiteConnection:
    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(self.database_path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute("PRAGMA journal_mode=WAL")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()


@contextmanager
def postgres_write(postgres, connection=None):
    if connection is not None:
        with connection.transaction():
            yield connection
        return
    with postgres.connection_factory() as connection:
        with connection.transaction():
            yield connection


def decode_json(value):
    return json.loads(value) if isinstance(value, str) else value


def decode_model(model, value):
    return model.model_validate_json(value) if isinstance(value, str) else model.model_validate(value)
