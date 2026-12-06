"""Durable FIFO for desktop extraction jobs, shared by open windows."""
from contextlib import closing, contextmanager
import ctypes
import os
import sqlite3


def process_alive(pid):
    if os.name == 'nt':
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x00100000, False, pid)
        if not handle:
            return ctypes.get_last_error() != 87  # ERROR_INVALID_PARAMETER: no such PID
        try:
            return kernel.WaitForSingleObject(ctypes.c_void_p(handle), 0) != 0
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


class TaskQueue:
    def __init__(self, path):
        self.path = path
        with self.connection() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY, link TEXT NOT NULL, model TEXT NOT NULL,
                state TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '', owner INTEGER, worker INTEGER)''')

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=0.2)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def add(self, link, model):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute("""SELECT id FROM jobs WHERE link=? AND model=?
                AND state IN ('waiting','running')""", (link, model)).fetchone()
            if existing:
                return existing['id']
            return db.execute("INSERT INTO jobs(link,model,state) VALUES(?,?,'waiting')",
                              (link, model)).lastrowid

    def take(self):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            active = db.execute("SELECT id,owner,worker FROM jobs WHERE state='running'").fetchone()
            if active:
                if process_alive(active['owner']) or (active['worker'] and process_alive(active['worker'])):
                    return None
                db.execute("UPDATE jobs SET state='interrupted',owner=NULL,worker=NULL,detail=? WHERE id=?",
                           ('上次运行中断，可选择重试。', active['id']))
            job = db.execute("SELECT * FROM jobs WHERE state='waiting' ORDER BY id LIMIT 1").fetchone()
            if job:
                db.execute("UPDATE jobs SET state='running',owner=? WHERE id=?", (os.getpid(), job['id']))
            return job

    def record_worker(self, job_id, pid):
        with self.connection() as db:
            db.execute("UPDATE jobs SET worker=? WHERE id=? AND state='running' AND owner=?",
                       (pid, job_id, os.getpid()))

    def finish(self, job_id, state, detail, title=''):
        with self.connection() as db:
            db.execute("""UPDATE jobs SET state=?,detail=?,title=?,owner=NULL,worker=NULL
                WHERE id=? AND owner=? AND state='running'""",
                       (state, detail, title, job_id, os.getpid()))

    def cancel_waiting(self, job_id):
        with self.connection() as db:
            db.execute("UPDATE jobs SET state='cancelled' WHERE id=? AND state='waiting'", (job_id,))

    def visible(self):
        with self.connection() as db:
            return db.execute("""SELECT * FROM jobs WHERE state IN ('waiting','running')
                OR id IN (SELECT id FROM jobs WHERE state NOT IN ('waiting','running')
                          ORDER BY id DESC LIMIT 30)
                ORDER BY CASE state WHEN 'running' THEN 0 WHEN 'waiting' THEN 1 ELSE 2 END,
                         CASE WHEN state='waiting' THEN id ELSE -id END""").fetchall()
