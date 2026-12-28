#!/bin/sh
set -eu
# Run only by the PostgreSQL image during first initialization.
psql --username postgres --dbname postgres -v ON_ERROR_STOP=1 <<'SQL'
\getenv db_password APP_DB_PASSWORD
CREATE ROLE app LOGIN PASSWORD :'db_password' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE DATABASE app OWNER app;
REVOKE ALL ON DATABASE app FROM PUBLIC;
SQL
