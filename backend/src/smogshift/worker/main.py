"""Isolated B06 worker with durable claims, bounded child process and crash recovery."""
import multiprocessing
import os
import time
from smogshift.database import create_sqlite_engine, create_session_factory
from smogshift.api.jobs import claim, finish
from smogshift.api.security import ApiError
from .api_runner import child_main


def run_once(database_url, *, timeout_seconds=90):
    engine=create_sqlite_engine(database_url)
    factory=create_session_factory(engine)
    try:
        with factory() as session:
            claimed=claim(session)
        if claimed is None: return False
        job_id,token=claimed
        process=multiprocessing.get_context("spawn").Process(target=child_main,args=(database_url,job_id,token))
        process.start()
        process.join(timeout_seconds)
        if process.is_alive():
            process.terminate();process.join(5)
            if process.is_alive(): process.kill();process.join(5)
            with factory() as session:
                try: finish(session,job_id,token,status="failed",error="worker_timeout")
                except ApiError: session.rollback()
        elif process.exitcode:
            with factory() as session:
                try: finish(session,job_id,token,status="failed",error="worker_crash")
                except ApiError: session.rollback()
        return True
    finally:
        engine.dispose()


def main():
    database_url=os.environ.get("SMOGSHIFT_DATABASE_URL","sqlite:///smogshift.db")
    while True:
        if not run_once(database_url): time.sleep(1)


if __name__=="__main__":
    main()
