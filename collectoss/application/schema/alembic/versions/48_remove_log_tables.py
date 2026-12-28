"""Remove the log tables that are no longer written to

Revision ID: 48
Revises: 47
Create Date: 2026-12-17 15:00:00.000000

"""
from alembic import op
from sqlalchemy import text


# revision identifiers, used by Alembic.
revision = '48'
down_revision = '47'
branch_labels = None
depends_on = None

# Facade progress now goes to the logger instead of these tables (#630, #632),
# and nothing else reads them, so they can be dropped.
# utility_log_id_seq1 is the sequence behind utility_log.id. utility_log_id_seq
# was never used by any table. Neither is owned by the table, so neither is
# removed by DROP TABLE.


def upgrade():
    conn = op.get_bind()
    conn.execute(text("""
        DROP TABLE IF EXISTS data.analysis_log;
        DROP TABLE IF EXISTS data.repos_fetch_log;
        DROP TABLE IF EXISTS data.utility_log;
        DROP TABLE IF EXISTS operations.repos_fetch_log;
        DROP SEQUENCE IF EXISTS data.utility_log_id_seq1;
        DROP SEQUENCE IF EXISTS data.utility_log_id_seq;
    """))


def downgrade():
    conn = op.get_bind()
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS data.analysis_log (
            repos_id integer NOT NULL,
            status character varying NOT NULL,
            date_attempted timestamp(0) without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
        );
        CREATE INDEX IF NOT EXISTS repos_id ON data.analysis_log USING btree (repos_id);

        CREATE TABLE IF NOT EXISTS data.repos_fetch_log (
            repos_id integer NOT NULL,
            status character varying(128) NOT NULL,
            date timestamp(0) without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
        );
        CREATE INDEX IF NOT EXISTS "repos_id,status" ON data.repos_fetch_log USING btree (repos_id, status);
        CREATE INDEX IF NOT EXISTS "repos_id,statusops" ON data.repos_fetch_log USING btree (repos_id, status);

        CREATE SEQUENCE IF NOT EXISTS data.utility_log_id_seq1
            START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
        CREATE SEQUENCE IF NOT EXISTS data.utility_log_id_seq
            START WITH 1 INCREMENT BY 1 NO MINVALUE NO MAXVALUE CACHE 1;
        CREATE TABLE IF NOT EXISTS data.utility_log (
            id bigint DEFAULT nextval('data.utility_log_id_seq1'::regclass) NOT NULL,
            level character varying(8) NOT NULL,
            status character varying NOT NULL,
            attempted timestamp(0) without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
            CONSTRAINT utility_log_pkey PRIMARY KEY (id)
        );

        CREATE TABLE IF NOT EXISTS operations.repos_fetch_log (
            repos_id integer NOT NULL,
            status character varying(128) NOT NULL,
            date timestamp(0) without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
        );
        CREATE INDEX IF NOT EXISTS "repos_id,statusops" ON operations.repos_fetch_log USING btree (repos_id, status);
        COMMENT ON TABLE operations.repos_fetch_log IS 'For future use when we move all working tables to the operations schema. ';
    """))