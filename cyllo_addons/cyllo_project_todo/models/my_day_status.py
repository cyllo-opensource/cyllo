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
from datetime import timedelta

from odoo import api, fields, models


class CylloMyDayStatus(models.Model):
    """ Per-user working state of a task in My Day: the personal kanban stage
    chosen on the card and the timer. """
    _name = 'my.day.status'
    _description = 'My Day Status'

    user_id = fields.Many2one('res.users', required=True, ondelete='cascade', index=True)
    task_id = fields.Many2one('project.task', required=True, ondelete='cascade', index=True)
    stage_id = fields.Many2one('my.day.stage', ondelete='set null')
    stage = fields.Selection([
        ('todo', 'To Do'),
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ], required=True, default='todo')
    stage_date = fields.Datetime(default=fields.Datetime.now)
    # timer: runs while the item is In Progress, stops on any other stage
    time_spent = fields.Integer(string='Time Spent (seconds)')
    timer_start = fields.Datetime()

    _sql_constraints = [
        ('unique_item', 'unique(user_id, task_id)', 'One status per task and user.'),
    ]

    @api.model
    def _set(self, user_id, task_id, stage, **vals):
        rec = self.search([('user_id', '=', user_id), ('task_id', '=', task_id)])
        now = fields.Datetime.now()
        vals = dict(vals, stage=stage, stage_date=now)
        vals.setdefault('stage_id', False)
        if rec:
            if rec.timer_start and stage != 'in_progress':
                vals['time_spent'] = rec.time_spent + max(
                    0, int((now - rec.timer_start).total_seconds()))
                vals['timer_start'] = False
            elif stage == 'in_progress' and not rec.timer_start:
                vals['timer_start'] = now
            rec.write(vals)
        else:
            if stage == 'in_progress':
                vals['timer_start'] = now
            self.create(dict(vals, user_id=user_id, task_id=task_id))
        self.env['project.task'].invalidate_model(
            ['my_day_stage', 'my_day_stage_id', 'my_day_time_spent', 'my_day_timer_start'])

    @api.model
    def _cron_clean_closed(self):
        """ Drop the expired My Day helper rows. Tasks themselves are never
        touched; a copy of an activity / meeting is removed only when its
        source is gone (or the meeting is in the past). """
        Task = self.env['project.task'].with_context(active_test=False, cyllo_my_day=False)
        hours = Task._my_day_get_completed_hours()
        cutoff = fields.Datetime.now() - timedelta(hours=hours)
        old_day = fields.Datetime.now() - timedelta(days=1)
        closed = [('state', 'in', ['1_done', '1_canceled']), ('write_date', '<', cutoff)]
        self.search([('task_id.my_day_type', '=', 'task'),
                     ('task_id.state', 'in', ['1_done', '1_canceled']),
                     ('task_id.write_date', '<', cutoff)]).unlink()
        shadows = Task.sudo().search(closed + [('my_day_type', '!=', 'task')])
        activities = self.env['mail.activity'].sudo().browse(
            shadows.filtered(lambda r: r.my_day_type == 'activity').mapped('my_day_source_id')).exists()
        events = self.env['calendar.event'].sudo().with_context(active_test=False).browse(
            shadows.filtered(lambda r: r.my_day_type == 'event').mapped('my_day_source_id')).exists()
        past_events = events.filtered(lambda e: e.start < old_day)
        shadows.filtered(lambda r: (
            (r.my_day_type == 'activity' and r.my_day_source_id not in activities.ids)
            or (r.my_day_type == 'event' and (r.my_day_source_id not in events.ids
                                              or r.my_day_source_id in past_events.ids))
        )).unlink()
