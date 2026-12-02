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
{
    'name': 'Cyllo To Do',
    'version': '1.0.1',
    'category': 'Productivity/To-Do',
    'summary': 'Organize your work with memos and to-do lists',
    'sequence': 260,
    'depends': [
        'project',
        'web_editor',
        'project_todo',
        'calendar',
        'mail',
        'cyllo_base',
    ],
    'demo': [
        'data/my_day_demo.xml',
    ],
    'auto_install': False,
    'data': [
        'security/ir.model.access.csv',
        'security/project_todo_security.xml',
        'security/my_day_security.xml',
        'data/todo_template.xml',
        'data/mail_template_todo_reminder.xml',
        'data/ir_cron_todo_reminder.xml',
        'data/my_day_data.xml',
        'views/project_task_views.xml',
        'views/project_todo_menus.xml',
        'views/my_day_views.xml',
        'wizard/mail_activity_todo_create.xml',
    ],
    'installable': True,
    'application': True,
    'pre_init_hook': '_my_day_pre_init',
    'post_init_hook': '_todo_post_init',
    'icon': '/cyllo_project_todo/static/description/cyllo_project_todo.svg',
    'assets': {
        'web.assets_backend': [
            'cyllo_project_todo/static/src/components/**/*',
            'cyllo_project_todo/static/src/scss/todo.scss',
            'cyllo_project_todo/static/src/views/**/*',
            'cyllo_project_todo/static/src/my_day/**/*',
            'cyllo_project_todo/static/src/web/**/*',
        ],
        'web.assets_tests': [
            'cyllo_project_todo/static/tests/tours/**/*',
        ],
        'web.assets_unit_tests': [
            'cyllo_project_todo/static/tests/**/*',
        ],
    },
    'author': 'Odoo S.A.',
    'license': 'LGPL-3',
}
