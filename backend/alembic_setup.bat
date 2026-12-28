@echo off
cd /d D:\RegulaFlow\RegulaFlow-Project\backend
set DATABASE_URL=postgresql+psycopg://regulaflow_app:changeme@127.0.0.1:5432/regulaflow
call .venv\Scripts\activate
python -m alembic revision --autogenerate -m "initial schema"