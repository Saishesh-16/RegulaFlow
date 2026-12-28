#!/usr/bin/env python
"""Create database tables."""
import os
import sys

sys.path.insert(0, 'D:/RegulaFlow/RegulaFlow-Project/backend')
os.environ['DATABASE_URL'] = 'postgresql+psycopg://regulaflow_app:changeme@127.0.0.1:5432/regulaflow'

from app.models import Base
from sqlalchemy import create_engine

engine = create_engine(os.environ['DATABASE_URL'])
Base.metadata.create_all(engine)
print('Tables created successfully')

# Verify tables
import psycopg
conn = psycopg.connect(os.environ['DATABASE_URL'])
cur = conn.cursor()
cur.execute(
    "SELECT table_name FROM information_schema.tables "
    "WHERE table_schema='public' ORDER BY table_name"
)
tables = cur.fetchall()
print('Tables in database:')
for t in tables:
    print(' -', t[0])
cur.close()
conn.close()