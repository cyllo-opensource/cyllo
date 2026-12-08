#!/usr/bin/env bash
#############################################################################
#
#    Cyllo Pvt. Ltd.
#
#    Copyright (C) 2026-TODAY Cyllo(<https://www.cyllo.com>)
#    Author: Cyllo(<https://www.cyllo.com>)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
#############################################################################
set -uo pipefail

MODULE=cyllo_ai_helpdesk

usage() {
    echo "Usage: $0 -c <odoo.conf> -d <database> [-o \"<odoo command>\"]"
    echo
    echo "Asks for approval, installs pgvector, enables it in the database"
    echo "and then installs Cyllo AI Helpdesk."
    echo
    echo "  -c  Odoo configuration file used by the server"
    echo "  -d  database to install Cyllo AI Helpdesk in"
    echo "  -o  command that starts Odoo, e.g. \"/opt/venv/bin/python3 /opt/odoo/odoo-bin\""
    echo "      (default: odoo-bin or cyllo-bin next to the configuration file)"
    exit 1
}

conf_value() {
    sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" "$CONF" | tail -n 1 | sed 's/[[:space:]]*$//'
}

run_sql() {
    PGPASSWORD="$DB_PASSWORD" psql -X -q -At -v ON_ERROR_STOP=1 "${PSQL_ARGS[@]}" -d "$DB" -c "$1"
}

refuse() {
    echo
    echo "Cyllo AI Helpdesk cannot work without pgvector, so it was not installed."
    [ -n "${1:-}" ] && echo "$1"
    exit 1
}

CONF=""
DB=""
ODOO_CMD=""
while getopts "c:d:o:h" opt; do
    case "$opt" in
        c) CONF="$OPTARG" ;;
        d) DB="$OPTARG" ;;
        o) ODOO_CMD="$OPTARG" ;;
        *) usage ;;
    esac
done
[ -n "$CONF" ] && [ -n "$DB" ] || usage
[ -f "$CONF" ] || { echo "Configuration file not found: $CONF"; exit 1; }
command -v psql >/dev/null || { echo "psql is required. Install it with: sudo apt install postgresql-client"; exit 1; }

DB_HOST=$(conf_value db_host)
DB_PORT=$(conf_value db_port)
DB_USER=$(conf_value db_user)
DB_PASSWORD=$(conf_value db_password)
PSQL_ARGS=()
[ -n "$DB_HOST" ] && [ "$DB_HOST" != "False" ] && PSQL_ARGS+=(-h "$DB_HOST")
[ -n "$DB_PORT" ] && [ "$DB_PORT" != "False" ] && PSQL_ARGS+=(-p "$DB_PORT")
[ -n "$DB_USER" ] && [ "$DB_USER" != "False" ] && PSQL_ARGS+=(-U "$DB_USER")
[ "$DB_PASSWORD" = "False" ] && DB_PASSWORD=""

if [ -z "$ODOO_CMD" ]; then
    CONF_DIR=$(cd "$(dirname "$CONF")" && pwd)
    PYTHON=python3
    for venv in "$CONF_DIR/venv" "$CONF_DIR/.venv" "$CONF_DIR/../venv" "$CONF_DIR/../.venv"; do
        [ -x "$venv/bin/python3" ] && PYTHON="$venv/bin/python3" && break
    done
    [ -n "${VIRTUAL_ENV:-}" ] && PYTHON="$VIRTUAL_ENV/bin/python3"
    for candidate in "$CONF_DIR/odoo-bin" "$CONF_DIR/cyllo-bin"; do
        [ -f "$candidate" ] && ODOO_CMD="$PYTHON $candidate" && break
    done
    [ -z "$ODOO_CMD" ] && command -v odoo-bin >/dev/null && ODOO_CMD="odoo-bin"
    [ -z "$ODOO_CMD" ] && command -v odoo >/dev/null && ODOO_CMD="odoo"
    [ -n "$ODOO_CMD" ] || { echo "Could not find Odoo. Pass the command that starts it with -o."; exit 1; }
fi

VERSION_NUM=$(run_sql "SHOW server_version_num") || { echo "Could not connect to database '$DB' with the settings in $CONF."; exit 1; }
PG_MAJOR=$((VERSION_NUM / 10000))
ENABLED=$(run_sql "SELECT 1 FROM pg_extension WHERE extname = 'vector'")
AVAILABLE=$(run_sql "SELECT 1 FROM pg_available_extensions WHERE name = 'vector'")

echo "Cyllo AI Helpdesk needs the PostgreSQL extension pgvector for semantic ticket search."
echo
echo "  Database:   $DB (PostgreSQL $PG_MAJOR on ${DB_HOST:-local socket})"
if [ "$ENABLED" = "1" ]; then
    echo "  pgvector:   already enabled in this database"
elif [ "$AVAILABLE" = "1" ]; then
    echo "  pgvector:   installed on the server, will be enabled in this database"
else
    echo "  pgvector:   not installed, will install the package postgresql-$PG_MAJOR-pgvector"
fi
echo "  Then:       install the module $MODULE in this database"
echo
read -r -p "Install pgvector and Cyllo AI Helpdesk now? [y/N] " ANSWER
case "$ANSWER" in
    y|Y|yes|YES|Yes) ;;
    *) refuse "Run this script again and answer y to install it." ;;
esac

if [ "$ENABLED" != "1" ] && [ "$AVAILABLE" != "1" ]; then
    case "${DB_HOST:-localhost}" in
        localhost|127.0.0.1|::1|False) ;;
        *) refuse "PostgreSQL runs on $DB_HOST: install postgresql-$PG_MAJOR-pgvector on that machine (or enable pgvector in your database provider's console) and run this script again." ;;
    esac
    command -v apt-get >/dev/null || refuse "This script installs packages with apt (Ubuntu/Debian). Install pgvector for PostgreSQL $PG_MAJOR with your system's package manager and run this script again."
    echo
    echo "Installing postgresql-$PG_MAJOR-pgvector (your sudo password may be asked)..."
    sudo apt-get update -q || refuse "apt-get update failed."
    if ! apt-cache show "postgresql-$PG_MAJOR-pgvector" >/dev/null 2>&1; then
        echo "Adding the PostgreSQL apt repository, which provides pgvector..."
        sudo apt-get install -y -q postgresql-common || refuse "Could not install postgresql-common."
        sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y || refuse "Could not add the PostgreSQL apt repository."
    fi
    sudo apt-get install -y -q "postgresql-$PG_MAJOR-pgvector" || refuse "Could not install postgresql-$PG_MAJOR-pgvector."
fi

if [ "$ENABLED" != "1" ]; then
    echo
    echo "Enabling pgvector in database $DB..."
    if ! run_sql "CREATE EXTENSION IF NOT EXISTS vector" 2>/dev/null; then
        echo "The Odoo database user cannot enable extensions; enabling it as the postgres superuser..."
        sudo -u postgres psql -X -q -d "$DB" -c "CREATE EXTENSION IF NOT EXISTS vector" \
            || refuse "Could not enable pgvector. Run as a PostgreSQL superuser: CREATE EXTENSION vector;"
    fi
fi

echo
echo "Installing $MODULE in database $DB..."
$ODOO_CMD -c "$CONF" -d "$DB" -i "$MODULE" --stop-after-init --no-http \
    || { echo "pgvector is ready, but installing $MODULE failed. See the Odoo log above."; exit 1; }
echo
echo "Done: pgvector is enabled and Cyllo AI Helpdesk is installed. Reload Odoo in your browser."
