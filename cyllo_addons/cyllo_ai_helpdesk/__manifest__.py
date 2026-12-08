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
{
    "name": "Cyllo AI Helpdesk",
    "summary": "Suggested replies from previously solved tickets.",
    "description": "On a helpdesk ticket, finds the most similar solved "
                   "tickets the agent can read (semantic search with "
                   "pgvector), shows how they were solved and drafts a reply "
                   "with the configured LLM, in the Cyllo AI chat. Requires "
                   "the PostgreSQL extension pgvector.",
    'version': "1.0",
    'author': "Cyllo",
    'company': "Cyllo",
    'maintainer': "Cyllo",
    'website': "https://www.cyllo.com",
    "category": "Extra Tools",
    "depends": ["cyllo_ai", "cyllo_helpdesk"],
    "pre_init_hook": "pre_init_hook",
    "data": [
        "security/ir.model.access.csv",
        "security/cyllo_ai_helpdesk_security.xml",
        "data/ir_cron_data.xml",
        "views/helpdesk_ticket_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "cyllo_ai_helpdesk/static/src/suggested_reply/suggested_reply.js",
            "cyllo_ai_helpdesk/static/src/suggested_reply/suggested_reply.xml",
            "cyllo_ai_helpdesk/static/src/suggested_reply/suggested_reply.css",
        ],
        "web.assets_tests": [
            "cyllo_ai_helpdesk/static/tests/tours/suggested_reply_tour.js",
        ],
    },
    'license': 'LGPL-3',
    "installable": True,
    "application": False,
    "auto_install": True,
}
