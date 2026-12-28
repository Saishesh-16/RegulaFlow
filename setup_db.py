#!/usr/bin/env python
"""Setup the PostgreSQL database for RegulaFlow."""

import psycopg
import sys


def main():
    try:
        # Connect as postgres superuser
        conn = psycopg.connect(
            'host=127.0.0.1 dbname=postgres user=postgres password=changeme'
        )
        conn.autocommit = True
        cur = conn.cursor()

        # Create the regulaflow database
        cur.execute('CREATE DATABASE regulaflow')
        print('Database created: regulaflow')

        # Create the regulaflow_app user
        cur.execute("CREATE USER regulaflow_app WITH PASSWORD 'changeme'")
        print('User created: regulaflow_app')

        # Grant privileges
        cur.execute('GRANT ALL PRIVILEGES ON DATABASE regulaflow TO regulaflow_app')
        cur.execute('GRANT ALL PRIVILEGES ON SCHEMA public TO regulaflow_app')
        conn.autocommit = False
        conn.commit()

        cur.close()
        conn.close()

        print('Database setup complete.')
    except Exception as e:
        print(f'Error: {e}')
        sys.exit(1)


if __name__ == '__main__':
    main()