# -*- coding: utf-8 -*-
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
"""pgvector is a hard requirement of this module.

pgvector is a PostgreSQL server extension, not a Python package or a binary,
so it cannot be listed in the manifest's ``external_dependencies``. It is
checked here instead, before install and again on every upgrade.
"""
import os

import psycopg2

from odoo.exceptions import UserError
from odoo.tools import config

PGVECTOR_HELP = (
    "Cyllo AI Helpdesk needs the PostgreSQL extension pgvector for semantic "
    "ticket search, so it was not installed.\n\n"
    "To install pgvector and this module, run this on the server and answer y:\n\n"
    "bash %(script)s -c %(conf)s -d %(db)s\n\n"
    "Answering N keeps the module uninstalled: it cannot work without pgvector.\n\n"
    "Manual alternative: sudo apt install postgresql-<version>-pgvector, then as a "
    "PostgreSQL superuser: CREATE EXTENSION vector;\n\n"
    "Details: %(details)s"
)


def _pgvector_help(cr, details):
    """Build the install-refused message with the exact script command for this server."""
    return PGVECTOR_HELP % {
        'script': os.path.join(os.path.dirname(os.path.abspath(__file__)), 'scripts', 'install_pgvector.sh'),
        'conf': config.rcfile or '<odoo.conf>',
        'db': getattr(cr, 'dbname', None) or '<database>',
        'details': details,
    }


def ensure_pgvector(cr):
    """Enable pgvector in the current database, or stop with clear steps."""
    cr.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
    if cr.fetchone():
        return
    cr.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'")
    if not cr.fetchone():
        raise UserError(_pgvector_help(cr, "pgvector is not installed on this PostgreSQL server."))
    try:
        with cr.savepoint():
            cr.execute("CREATE EXTENSION IF NOT EXISTS vector")
    except psycopg2.Error as error:
        raise UserError(_pgvector_help(cr, (
            "the Odoo database user could not enable it (%s)." % error.pgerror))) from error


def pre_init_hook(env):
    """Refuse to install without pgvector."""
    ensure_pgvector(env.cr)
