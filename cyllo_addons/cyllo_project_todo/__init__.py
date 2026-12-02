# -*- coding: utf-8 -*-
#############################################################################
#
#    Cyllo Pvt. Ltd.
#
#    Copyright (C) 2025-TODAY Cyllo(<https://www.cyllo.com>)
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
from . import models
from . import wizard


def _todo_post_init(env):
    env["res.users"].search([("share", "=", False)])._generate_onboarding_todo()


def _my_day_pre_init(env):
    """ My Day used to live in the cyllo_todo module: hand its data over to
    this module so installed databases keep their records. """
    cr = env.cr
    cr.execute("SELECT id FROM ir_module_module WHERE name = 'cyllo_todo'")
    if not cr.fetchone():
        return
    cr.execute("""
        UPDATE ir_model_data old
           SET module = 'cyllo_project_todo'
         WHERE old.module = 'cyllo_todo'
           AND NOT EXISTS (SELECT 1 FROM ir_model_data new
                            WHERE new.module = 'cyllo_project_todo'
                              AND new.name = old.name)
    """)
    cr.execute("DELETE FROM ir_model_data WHERE module = 'cyllo_todo'")
    cr.execute("UPDATE ir_module_module SET state = 'uninstalled', latest_version = NULL "
               "WHERE name = 'cyllo_todo'")
