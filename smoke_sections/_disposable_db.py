"""TEST-ONLY: run a smoke section against its own disposable database (EOB build Stage 1; Rob 2026-11-27: "I prefer
separate disposable test databases ... I want the database immutability principle to remain uncompromised, including
in our testing architecture").

A section that adds rows to a kept-never-edited table (core/database.IMMUTABLE_HEALTH_TABLES) cannot take them away
again: the triggers refuse every DELETE, in tests as everywhere else. So such a section runs inside
`disposable_database(ctx.TMP)`:

  1. the gate's database is copied, with SQLite's own backup API, into a new folder under the gate's throwaway TMP
     folder - a consistent copy that carries every table, row and trigger, so the section sees exactly the state it
     always saw and the protected tables stay protected;
  2. the app's one engine and session factory (core/database.engine, DB_PATH, _SessionFactory) point at the copy, so
     the test client, the routes and the section's own sessions all use it;
  3. on the way out the app is pointed back at the gate's database, and the copy's folder is removed whole.

Nothing is ever updated or deleted in a protected table: the section's rows go with the file. This module never
writes to the gate's database (it only reads it, to copy it), never touches a trigger, and refuses to run unless the
gate's test isolation (GROUNDWORK_DATA_DIR, set by smoke_test.py and one_section.py before any import) is in force, so
it can never operate on a person's own data folder. s329 checks that nothing in the app imports it.
"""
import os
import shutil
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def disposable_database(tmp_dir, empty=False):
    """`empty=True` (EOB build Stage 2): instead of a copy, a new database holding only the models' schema and its
    triggers (create_all, whose after_create events install them) and no rows at all - for a section that exercises a
    migration step over every stored row, which a copy can't give it once every database carries a kept row (the
    §7A migration's audit record)."""
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool
    from core import database as db
    isolated = os.environ.get('GROUNDWORK_DATA_DIR')
    if not isolated or Path(db.DB_PATH).resolve().parent != Path(isolated).resolve():
        raise RuntimeError('disposable_database runs only under the gate\'s test isolation (GROUNDWORK_DATA_DIR)')
    folder = Path(tempfile.mkdtemp(prefix='gw_disposable_', dir=str(tmp_dir)))
    path = folder / 'groundwork.db'
    old_engine, old_path = db.engine, db.DB_PATH
    db.db_session.remove()
    if not empty:
        src, dst = sqlite3.connect(str(old_path), timeout=15), sqlite3.connect(str(path))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    eng = create_engine(f'sqlite:///{path}', connect_args={'check_same_thread': False, 'timeout': 15}, poolclass=NullPool)
    if empty:
        db.Base.metadata.create_all(eng)
    db.engine, db.DB_PATH = eng, path
    db._SessionFactory.configure(bind=eng)
    # migrate.py holds its own reference to the engine (from core.database import engine): it points at the copy too,
    # so a migration step a section runs works on the copy, never the gate's database
    import sys
    mig = sys.modules.get('migrate')
    mig_engine = getattr(mig, 'engine', None)
    if mig is not None:
        mig.engine = eng
    try:
        yield path
    finally:
        db.db_session.remove()
        if mig is not None:
            mig.engine = mig_engine
        db._SessionFactory.configure(bind=old_engine)
        db.engine, db.DB_PATH = old_engine, old_path
        eng.dispose()
        shutil.rmtree(folder, ignore_errors=True)
