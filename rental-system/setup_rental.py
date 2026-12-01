import argparse
from getpass import getpass

from mysql.connector import Error

from rental_db import Settings, session
from rental_migrations import lock_schema, upgrade_schema
from security import ROOT, save_settings


# Product specifications from the manufacturers. Prices are editable demonstration values in CNY.
MODELS = (
    ("L-T14G5", "ThinkPad T14 Gen 5", "联想", "笔记本", "Intel Core Ultra 5 125U", 16, 512, "14 英寸 WUXGA", 159, 800, 4),
    ("D-5450", "Latitude 5450", "戴尔", "笔记本", "Intel Core Ultra 5 125U", 16, 512, "14 英寸 FHD", 149, 800, 3),
    ("H-840G11", "EliteBook 840 G11", "惠普", "笔记本", "Intel Core Ultra 5 125U", 16, 512, "14 英寸 WUXGA", 169, 900, 3),
    ("L-M70Q5", "ThinkCentre M70q Gen 5", "联想", "微型台式机", "Intel Core i5-14500T", 16, 512, "外接显示器", 119, 600, 3),
    ("D-7020M", "OptiPlex Micro 7020", "戴尔", "微型台式机", "Intel Core i5-14500T", 16, 512, "外接显示器", 129, 700, 3),
    ("A-MBA13M4", "MacBook Air 13 英寸 (M4)", "Apple", "笔记本", "Apple M4", 16, 256, "13.6 英寸 Liquid Retina", 259, 1500, 2),
)
DEMO_CUSTOMERS = (
    ("栖木设计工作室", "company", "林知遥", "设计项目组"),
    ("晨屿数字服务公司", "company", "顾清禾", "运营项目组"),
    ("折页影像工作室", "company", "周景澄", "摄影项目组"),
    ("远帆展务服务公司", "company", "唐知安", "会务项目组"),
    ("陆意宁", "individual", "陆意宁", "个人演示档案"),
)


def initialize(settings, *, directory=None):
    with session(settings, server_only=True) as cursor:
        cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{settings.database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
    with session(settings, write=True) as cursor:
        lock_schema(cursor)
        cursor.execute((ROOT / "schema.sql").read_text(encoding="utf-8"))
        while cursor.nextset():
            if cursor.with_rows:
                cursor.fetchall()
        cursor.execute("SELECT schema_version FROM installation WHERE id = 1")
        if cursor.fetchone() is None:
            cursor.execute("INSERT INTO users (username,display_name,role,mysql_login) VALUES (%s,'系统管理员','admin',TRUE)", (settings.user,))
            for model in MODELS:
                cursor.execute("""
                    INSERT INTO asset_models (code,name,brand,form_factor,cpu,memory_gb,storage_gb,display_spec,monthly_rent,deposit)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """, model[:-1])
                model_id = cursor.lastrowid
                cursor.executemany("INSERT INTO assets (model_id,asset_code,sn,location,notes) VALUES (%s,%s,%s,%s,%s)", [
                    (model_id, f"PC-{model_id:02}{index:02}", f"DEMO-{model[0]}-{index:03}", "主仓库", "演示设备")
                    for index in range(1, model[-1] + 1)
                ])
            cursor.executemany("INSERT INTO customers (name,kind,contact,notes) VALUES (%s,%s,%s,%s)", DEMO_CUSTOMERS)
            cursor.execute("INSERT INTO installation (id,schema_version) VALUES (1,1)")
    upgrade_schema(settings)
    save_settings(settings, directory)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="初始化独立的电脑租赁数据库")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3306)
    parser.add_argument("--database", default="computer_rental")
    parser.add_argument("--user", default="root")
    args = parser.parse_args()
    try:
        initialize(Settings(args.host, args.port, args.database, args.user, getpass("请输入 MySQL 密码：")))
    except Error as error:
        raise SystemExit(f"MySQL 初始化失败，错误编号 {error.errno}。") from None
    print("电脑租赁数据库已就绪")
