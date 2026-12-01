import re
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone

import mysql.connector


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 3306
    database: str = "computer_rental"
    user: str = "root"
    password: str = field(default="", repr=False)

    def __post_init__(self):
        if not re.fullmatch(r"computer_rental(?:_[a-z0-9_]{1,36})?", self.database):
            raise ValueError("电脑租赁数据库名称应使用 computer_rental 或其专用后缀")
        if not 0 < self.port < 65536:
            raise ValueError("MySQL 端口无效")

    def with_password(self, password):
        return replace(self, password=password)


def connect(settings, *, server_only=False):
    return mysql.connector.connect(
        host=settings.host, port=settings.port, user=settings.user, password=settings.password,
        database=None if server_only else settings.database, charset="utf8mb4", time_zone="+08:00",
        autocommit=False, connection_timeout=5, read_timeout=12, write_timeout=12, allow_local_infile=False,
    )


@contextmanager
def session(settings, *, write=False, server_only=False):
    with connect(settings, server_only=server_only) as connection:
        with connection.cursor(dictionary=True, buffered=True) as cursor:
            yield cursor
        if write:
            connection.commit()


def today():
    return datetime.now(timezone(timedelta(hours=8))).date()
