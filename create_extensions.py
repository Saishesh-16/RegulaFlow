#!/usr/bin/env python
"""Create PostgreSQL extensions for RegulaFlow."""

import psycopg


def main():
    try:
        conn = psycopg.connect(
            'host=127.0.0.1 dbname=regulaflow user=regulaflow_app password=changeme'
        )
        cur = conn.cursor()

        # Create the uuid extension
        cur.execute('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"')
        print('UUID extension created')

        cur.close()
        conn.close()
        print('Extensions created successfully.')
    except Exception as e:
        print(f'Error: {e}')


if __name__ == '__main__':
    main()