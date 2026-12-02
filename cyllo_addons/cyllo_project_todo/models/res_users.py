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

import json

from odoo import _, api, fields, models, modules, SUPERUSER_ID


class ResUsers(models.Model):
    _inherit = 'res.users'

    my_day_hide_completed = fields.Boolean(
        string='Hide Completed After',
        default=True,
        help="When enabled, completed and cancelled items stay in My Day for the specified time, then disappear."
    )
    my_day_completed_hours = fields.Integer(
        string='Hide Completed After (time)',
        default=24,
        help="Completed and cancelled items stay in My Day for this long. Use 0 to hide them immediately."
    )
    my_day_completed_unit = fields.Selection(
        [('days', 'Days'), ('hours', 'Hours'), ('minutes', 'Minutes')],
        string='Hide Completed After (unit)',
        default='hours', required=True,
    )
    my_day_filter_upcoming = fields.Boolean(
        string='Upcoming Days Filter',
        default=False,
        help="When enabled, only show upcoming items that are due within the specified days."
    )
    my_day_upcoming_days = fields.Integer(
        string='Upcoming Days Filter (days)',
        default=7,
        help="Only show Upcoming items that are due within this many days from today."
    )

    @api.model
    def _get_activity_groups(self):
        """ Split To-do and Project activities in systray by removing
            the single project.task activity represented and doing a
            new query to split them between private/non-private tasks.
        """
        activity_groups = super()._get_activity_groups()
        # 1. removing project.task activity group
        to_remove = next((g for g in activity_groups if g.get('model') == 'project.task'), None)
        if to_remove:
            activity_groups.remove(to_remove)

        # 2. Splitting tasks in 'regular-task' (is_task=TRUE) and 'to-do' (is_task=False)
        #    Counting max 1 activity per task
        query = """
            WITH task_states AS (
                SELECT BOOL(t.project_id) AS is_task, act.res_id,
                    CASE
                        WHEN %(date)s - MIN(act.date_deadline)::date = 0 THEN 'today'
                        WHEN %(date)s - MIN(act.date_deadline)::date > 0 THEN 'overdue'
                        WHEN %(date)s - MIN(act.date_deadline)::date < 0 THEN 'planned'
                    END AS states
                FROM mail_activity AS act
                JOIN project_task AS t ON act.res_id = t.id
                WHERE act.res_model = 'project.task' AND act.user_id = %(user_id)s AND act.active in (TRUE, %(active)s)
                GROUP BY is_task, act.res_id
            )
            SELECT is_task, states, array_agg(res_id) AS res_ids, COUNT(res_id) AS count
            FROM task_states
            GROUP BY is_task, states
        """

        self.env.cr.execute(query, {
            'date': str(fields.Date.context_today(self)),
            'user_id': self.env.uid,
            'active': self.env.context.get('active_test', True),
        })
        activity_data = self.env.cr.dictfetchall()
        view_type = self.env['project.task']._systray_view

        user_activities = {}
        for activity in activity_data:
            is_task = activity['is_task']
            if is_task not in user_activities:
                if not is_task:
                    module_name = 'cyllo_project_todo'
                    name = _('To-Do')
                else:
                    module_name = 'project'
                    name = _('Task')
                icon = modules.Manifest.for_addon(module_name).icon
                user_activities[is_task] = {
                    'id': self.env['ir.model']._get('project.task').id,
                    'name': name,
                    'is_todo': not is_task,
                    'model': 'project.task',
                    'type': 'activity',
                    'icon': icon,
                    'domain': [('active', 'in', [True, False])],
                    'total_count': 0, 'today_count': 0, 'overdue_count': 0, 'planned_count': 0,
                    'res_ids': set(),
                    'view_type': view_type,
                }
            user_activities[is_task]['res_ids'].update(activity['res_ids'])
            user_activities[is_task][f"{activity['states']}_count"] += activity['count']
            if activity['states'] in ('today', 'overdue'):
                user_activities[is_task]['total_count'] += activity['count']

        for group in user_activities.values():
            group.update({
                'domain': json.dumps([
                    ['active', 'in', [True, False]],
                    ['activity_ids.res_id', 'in', list(group['res_ids'])]
                ])
            })
        activity_groups.extend(list(user_activities.values()))

        return activity_groups

    def _onboard_users_into_project(self, users):
        res = super()._onboard_users_into_project(users)
        if res:
            res._generate_onboarding_todo()

    def _generate_onboarding_todo(self):
        create_vals = []
        for user in self:
            title = _("Welcome %s!", user.name)
            existing = self.env["project.task"].sudo().with_context(active_test=False).search([
                ('user_ids', 'in', user.ids),
                ('project_id', '=', False),
                '|',
                ('name', 'ilike', f"Welcome {user.name}%"),
                ('name', '=', title),
            ], limit=1)
            if existing:
                continue

            self_lang = self.with_context(lang=user.lang or self.env.user.lang)
            body = self_lang.env["ir.qweb"]._render(
                "project_todo.todo_user_onboarding",
                {"object": user},
                minimal_qcontext=True,
                raise_if_not_found=False
            )
            if not body:
                continue
            create_vals.append({
                "user_ids": user.ids,
                "description": body,
                "name": title,
            })
        if create_vals:
            self.env["project.task"].with_user(SUPERUSER_ID).with_context({'mail_auto_subscribe_no_notify': True}).create(create_vals)


    @api.model_create_multi
    def create(self, vals_list):
        users = super().create(vals_list)
        internal_users = users.filtered(lambda u: not u.share)
        if internal_users:
            internal_users._generate_onboarding_todo()
        return users
