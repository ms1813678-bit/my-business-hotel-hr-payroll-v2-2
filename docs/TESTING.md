> Current verification and source identity: [CURRENT_SOURCE_STATUS.md](CURRENT_SOURCE_STATUS.md). This procedure does not certify a Windows release or hotel-device acceptance. Check current source and actual completed test outcomes before applying it.

# Running the test suite

The suite must run against a database built with the project's real migration
chain, not with simplified `create_all` tables.

## Why

The install relies on database objects that SQLAlchemy's
`Base.metadata.create_all` never creates, for example the audit-log
immutability trigger added by migration 0009. A `create_all`-built database
silently lacks those objects, so tests can pass there while the real install
behaves differently (this actually happened during review: a cleanup query
that the trigger rejects on a migrated database passed on a `create_all`
database).

## How

1. Create a dedicated test database, separate from any demo or production
   database:

   ```sql
   CREATE DATABASE hotel_test;
   ```

2. Initialize it with the real migrations:

   ```bash
   DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1/hotel_test' \
     python -m scripts.initialize_database
   ```

   or `alembic upgrade head` with the same `DATABASE_URL`.

3. Run the suite against it:

   ```bash
   DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1/hotel_test' \
   SESSION_SECRET='test-secret-0123456789abcdef0123456789' \
     python3 -m pytest -q
   ```

## A full run you can trust

A full run against a database that has been used before does not give a verdict. The suite shares one database
between every file, so rows left by an earlier file are still there for the next one, and a migration guard can then
refuse for a reason that has nothing to do with the test being run: the same file passes on its own and fails in the
full run. Use the runner, which creates a fresh database, migrates it to the head, runs the suite and drops it:

```bash
PYTHON=/path/to/venv/bin/python scripts/run_full_suite.sh            # whole suite
PYTHON=/path/to/venv/bin/python scripts/run_full_suite.sh tests/test_x.py
KEEP=1 PYTHON=/path/to/venv/bin/python scripts/run_full_suite.sh     # keep the database to inspect
```

It needs `psql` on the path and the usual `PGHOST`/`PGPORT`/`PGUSER`. The database is named `test_full_...` so the
guards that only accept a disposable database accept it.

What this does not fix yet: files still share one database within a run, so an order-dependent pair can still
interfere, and CI plus this fresh-database runner are the reliable verdicts until each file gets its own schema.

Two things are open on this list, both seen on 7 Dec 2026 and neither diagnosed:

- Per-file isolation: files share one database within a run, so an order-dependent pair can still interfere.
- A hang: on a fresh database the full run reached 14 percent and then made no progress for ten minutes, with no
  output, no database activity and an idle process. It was killed rather than left holding the database. The files
  the collected order pointed at run in seconds together, so the culprit is not known and must not be guessed. The
  suite is about 11,700 tests and takes over two hours here; CI runs the same tests faster and is the arbiter.

`tests/conftest.py` fails the whole run immediately when the configured
database is not at the alembic head, with the found and expected revision in
the message. After pulling changes that add a migration, re-run step 2 before
the suite.

## Arabic summary / ملخص عربي

الاختبارات لازم تشتغل على قاعدة بيانات متجهزة بترقيات المشروع الفعلية
(`scripts.initialize_database` أو `alembic upgrade head`)، مش جداول مبسطة من
`create_all`، لأن الجداول المبسطة ناقصها حمايات حقيقية زي حماية سجل المراجعة
من التعديل والحذف. ملف `tests/conftest.py` بيوقف التشغيل فورًا لو القاعدة مش
على آخر ترقية. بعد أي تعديل فيه ترقية جديدة، جهّز قاعدة الاختبار تاني قبل
تشغيل الاختبارات.
