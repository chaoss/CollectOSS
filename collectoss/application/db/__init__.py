from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker
from contextlib import contextmanager

from collectoss.application.db.engine import create_database_engine, get_database_string

engine = None
session_factory: sessionmaker | None = None

def get_engine():
    global engine, session_factory

    if engine is None:
        url = get_database_string()
        engine = create_database_engine(url=url, poolclass=StaticPool, connect_args={"application_name": f"collectoss"})  
        session_factory = sessionmaker(bind=engine)
    
    return engine


def dispose_database_engine():
    global engine
    if engine:
        engine.dispose()
        engine = None


@contextmanager
def get_session():
    global session_factory
    if session_factory is None:
        # if the session is not initialized then call get_engine to initialize it
        get_engine()

    if session_factory is None:
        raise RuntimeError("Session factory failed to properly initialize")
    
    session = session_factory()
    try:
        yield session
    finally:
        session.close()

@contextmanager
def temporary_database_engine():

    url = get_database_string()
    temporary_database_engine = create_database_engine(url=url, poolclass=StaticPool, connect_args={"application_name": f"collectoss temporary/testing"})  

    try:
        yield temporary_database_engine
    finally:
        temporary_database_engine.dispose()
