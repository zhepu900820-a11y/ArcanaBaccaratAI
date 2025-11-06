# -*- coding: utf-8 -*-
import sqlite3, os
DB_PATH = os.environ.get("DB_FILE") or os.path.join(os.path.dirname(__file__), "app.db")

def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_conn(); c = conn.cursor()
    c.execute("""
    CREATE TABLE IF NOT EXISTS users(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      username TEXT UNIQUE NOT NULL,
      password_hash TEXT NOT NULL,
      level TEXT DEFAULT 'free',
      expire_at TEXT DEFAULT '2099-12-31',
      created_at TEXT DEFAULT (datetime('now','localtime'))
    );
    """)
    # 內建 admin/1234
    c.execute("SELECT id FROM users WHERE username=?;", ("admin",))
    if not c.fetchone():
        from werkzeug.security import generate_password_hash
        c.execute("INSERT INTO users(username,password_hash,level,expire_at) VALUES(?,?,?,?);",
                  ("admin", generate_password_hash("1234"), "vip", "2099-12-31"))
    conn.commit(); conn.close()

def get_user_by_username(username:str):
    conn = get_conn(); c = conn.cursor()
    c.execute("SELECT * FROM users WHERE username=?;", (username,))
    row = c.fetchone(); conn.close()
    return row

def create_user(username:str, password:str):
    from werkzeug.security import generate_password_hash
    conn = get_conn(); c = conn.cursor()
    c.execute("INSERT INTO users(username,password_hash) VALUES(?,?);",
              (username, generate_password_hash(password)))
    conn.commit(); conn.close()

def verify_password(username:str, password:str):
    from werkzeug.security import check_password_hash
    row = get_user_by_username(username)
    if not row: return False
    return check_password_hash(row["password_hash"], password)

def change_password(username:str, new_password:str):
    from werkzeug.security import generate_password_hash
    conn = get_conn(); c = conn.cursor()
    c.execute("UPDATE users SET password_hash=? WHERE username=?;",
              (generate_password_hash(new_password), username))
    conn.commit(); conn.close()

def set_subscription(username:str, level:str, months:int):
    """模擬付款成功後：升級等級與到期日（月份累加）。"""
    conn = get_conn(); c = conn.cursor()
    c.execute("""
      UPDATE users
      SET level=?,
          expire_at = date(
            CASE
              WHEN expire_at IS NULL OR expire_at='' THEN date('now')
              ELSE expire_at
            END,
            printf('+%d months', ?)
          )
      WHERE username=?;
    """, (level, months, months, username))
    conn.commit(); conn.close()

def list_users():
    conn = get_conn(); c = conn.cursor()
    c.execute("SELECT username, level, expire_at, created_at FROM users ORDER BY id;")
    rows = c.fetchall(); conn.close()
    return rows
