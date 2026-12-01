from rental_db import session


SCHEMA_VERSION = 3
DEMO_EMPLOYEES = (
    ("DEMO-E001", "陈昱宁", "租赁运营专员", "on_duty"),
    ("DEMO-E002", "许嘉树", "仓库管理员", "on_duty"),
    ("DEMO-E003", "周明澈", "售后技术员", "on_duty"),
    ("DEMO-E004", "沈安悦", "财务专员", "on_leave"),
)


def lock_schema(cursor):
    cursor.execute("SELECT GET_LOCK(SHA2(CONCAT(DATABASE(), ':setup'), 256), 8) AS acquired")
    if cursor.fetchone()["acquired"] != 1:
        raise RuntimeError("电脑租赁数据库正在升级，请稍后重试")


def install_staff_schema(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS employees (
            id INT AUTO_INCREMENT PRIMARY KEY,
            employee_no VARCHAR(32) NOT NULL UNIQUE,
            name VARCHAR(64) NOT NULL,
            position VARCHAR(80) NOT NULL,
            status ENUM('on_duty','on_leave','departed') NOT NULL DEFAULT 'on_duty',
            user_id INT NULL UNIQUE,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            KEY idx_employee_status (status, employee_no),
            CONSTRAINT fk_employee_account FOREIGN KEY (user_id) REFERENCES users(id)
        ) ENGINE=InnoDB
        """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_profiles (
            user_id INT PRIMARY KEY,
            avatar_key VARCHAR(16) NOT NULL DEFAULT 'initial',
            avatar_png MEDIUMBLOB NULL,
            avatar_revision INT UNSIGNED NOT NULL DEFAULT 0,
            CONSTRAINT fk_profile_user FOREIGN KEY (user_id) REFERENCES users(id)
        ) ENGINE=InnoDB
        """)
    for table in ("orders", "tickets"):
        if not has_column(cursor, table, "employee_id"):
            cursor.execute(f"""
                ALTER TABLE {table} ADD COLUMN employee_id INT NULL,
                ADD CONSTRAINT fk_{table}_employee FOREIGN KEY (employee_id) REFERENCES employees(id)
                """)


def has_column(cursor, table, column):
    cursor.execute("""
        SELECT 1 FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s AND COLUMN_NAME=%s
        """, (table, column))
    return cursor.fetchone() is not None


def install_asset_intake_schema(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS asset_intake_batches (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT NOT NULL,
            request_key BINARY(16) NOT NULL,
            source_hash BINARY(32) NOT NULL,
            item_count SMALLINT UNSIGNED NOT NULL CHECK (item_count > 0),
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_asset_intake_request (user_id, request_key),
            CONSTRAINT fk_asset_intake_user FOREIGN KEY (user_id) REFERENCES users(id)
        ) ENGINE=InnoDB
        """)
    if not has_column(cursor, "assets", "intake_batch_id"):
        cursor.execute("""
            ALTER TABLE assets ADD COLUMN intake_batch_id INT NULL,
            ADD CONSTRAINT fk_assets_intake_batch FOREIGN KEY (intake_batch_id) REFERENCES asset_intake_batches(id)
            """)


def seed_employee_examples(cursor):
    cursor.execute("SELECT 1 FROM employees LIMIT 1")
    if cursor.fetchone() is None:
        cursor.executemany("INSERT INTO employees (employee_no,name,position,status) VALUES (%s,%s,%s,%s)", DEMO_EMPLOYEES)


def current_version(cursor, *, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    cursor.execute("SELECT schema_version FROM installation WHERE id=1" + suffix)
    row = cursor.fetchone()
    return row["schema_version"] if row else None


def upgrade_schema(settings):
    with session(settings, write=True) as cursor:
        if current_version(cursor) == SCHEMA_VERSION:
            return
        lock_schema(cursor)
        version = current_version(cursor, lock=True)
        if version == SCHEMA_VERSION:
            return
        if version not in {1, 2}:
            raise RuntimeError("电脑租赁数据库版本不受支持")
        if version == 1:
            install_staff_schema(cursor)
            seed_employee_examples(cursor)
        install_asset_intake_schema(cursor)
        cursor.execute("UPDATE installation SET schema_version=%s WHERE id=1", (SCHEMA_VERSION,))
