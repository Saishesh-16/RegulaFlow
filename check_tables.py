#!/usr/bin/env python
"""Check created tables."""
import psycopg


def main():
    try:
        conn = psycopg.connect(
            'host=127.0.0.1 dbname=regulaflow user=regulaflow_app password=changeme'
        )
        cur = conn.cursor()
        cur.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema='public' ORDER BY table_name"
        )
        tables = cur.fetchall()
        print('Tables created:', len(tables))
        for t in tables:
            print(' -', t[0])
        cur.close()
        conn.close()
    except Exception as e:
        print('Error:', e)


if __name__ == '__main__':
    main()