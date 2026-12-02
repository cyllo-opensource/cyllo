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

import time as time_module
from datetime import datetime, time, timedelta

import pytz
from lxml import etree


from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext
from odoo.tools.sql import SQL

CLOSED = ['1_done', '1_canceled']


class ProjectTask(models.Model):
    _inherit = 'project.task'

    reminder_datetime = fields.Datetime(
        string="Remind Me",
        help="Set a date and time to be reminded about this to-do.")
    reminder_notify_type = fields.Selection([
        ('notification', 'Notification'),
        ('email', 'Email'),
        ('both', 'Notification & Email'),
    ], string="Reminder By", default='both')
    reminder_sent = fields.Boolean(default=False, copy=False)

    # ---- My Day ----
    # My Day is the personal work queue of the current user: tasks due today,
    # overdue or upcoming, plus copies of their mail activities and meetings.
    # The copies are archived tasks (never shown elsewhere) whose source is
    # kept in my_day_type / my_day_source_id.
    my_day_type = fields.Selection([
        ('task', 'Task'),
        ('activity', 'Activity'),
        ('event', 'Meeting'),
    ], string="Type", default='task', required=True, index=True, copy=False)
    my_day_source_id = fields.Integer(string="Source ID", copy=False, index=True)
    my_day_activity_type = fields.Char(string="Activity Type", copy=False)
    my_day_document = fields.Char(string="Document", copy=False)
    my_day_res_model = fields.Char(copy=False)
    my_day_res_id = fields.Integer(copy=False)
    my_day_end = fields.Datetime(string="Meeting End", copy=False)
    my_day_stage_ids = fields.Many2many(
        'my.day.stage', 'my_day_task_stage_rel', 'task_id', 'stage_id', copy=False,
        string="My Day Stages",
        group_expand='_read_group_my_day_stage_ids',
        help="The My Day stage of each user; every user only sees their own.")
    my_day_stage_id = fields.Many2one(
        'my.day.stage', string="My Day Stage", compute='_compute_my_day_stage_id',
        inverse='_inverse_my_day_stage_id', search='_search_my_day_stage_id')
    my_day_stage = fields.Selection([
        ('upcoming', 'Upcoming'),
        ('todo', 'To Do'),
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
        ('custom', 'Custom'),
    ], string="My Day Status", compute='_compute_my_day_stage')
    my_day_related_document = fields.Char(
        string="Project / Document", compute='_compute_my_day_related_document')
    my_day_is_overdue = fields.Boolean(
        string="Overdue", compute='_compute_my_day_is_overdue', search='_search_my_day_is_overdue')
    my_day_in_upcoming_days = fields.Boolean(
        string="Due Soon", compute='_compute_my_day_in_upcoming_days',
        search='_search_my_day_in_upcoming_days')
    # seconds worked while In Progress, plus the start of the running timer
    my_day_time_spent = fields.Integer(string="Timer", compute='_compute_my_day_timer')
    my_day_timer_start = fields.Datetime(compute='_compute_my_day_timer')

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('cyllo_my_day') and not self.env.context.get('my_day_sync'):
            vals_list = self._my_day_prepare_create(vals_list)
        for vals in vals_list:
            if not vals.get('name') and not vals.get('project_id') and not vals.get('parent_id'):
                if vals.get('description'):
                    # Generating name from first line of the description
                    text = html2plaintext(vals['description'])
                    name = text.strip().replace('*', '').partition("\n")[0]
                    vals['name'] = (name[:97] + '...') if len(name) > 100 else name
                else:
                    vals['name'] = _('Untitled to-do')
        return super().create(vals_list)

    @api.model
    def name_create(self, name):
        # The to-do kanban quick-create form only has a "display_name" field,
        # so the web client calls name_create() instead of create(). The base
        # implementation would create the record via {'name': name}, skipping
        # display_name's inverse that parses #tags, @assignees and !priority.
        record = self.create({'display_name': name})
        return record.id, record.display_name

    def write(self, vals):
        # Whenever the reminder time is (re)set, allow it to fire again.
        if vals.get('reminder_datetime') and 'reminder_sent' not in vals:
            vals['reminder_sent'] = False
        copies = self.filtered(lambda t: t.my_day_type != 'task')
        if copies and not self.env.context.get('my_day_sync'):
            # editing a copy of an activity / meeting edits its source
            copies._my_day_write_source(vals)
            res = super(ProjectTask, copies.with_context(my_day_sync=True)).write(vals)
            if self - copies:
                res = super(ProjectTask, self - copies).write(vals)
            return res
        return super().write(vals)

    def action_convert_to_task(self):
        self.ensure_one()
        self.company_id = self.project_id.company_id
        return {
            'view_mode': 'form',
            'res_model': 'project.task',
            'res_id': self.id,
            'type': 'ir.actions.act_window',
        }

    @api.model
    def get_todo_views_id(self):
        """ Returns the ids of the main views used in the To-Do app.

        :return: a list of views id and views type
                 e.g. [(kanban_view_id, "kanban"), (list_view_id, "list"), ...]
        :rtype: list(tuple())
        """
        return [
            (self.env['ir.model.data']._xmlid_to_res_id("cyllo_project_todo.project_task_view_todo_kanban"), "kanban"),
            (self.env['ir.model.data']._xmlid_to_res_id("cyllo_project_todo.project_task_view_todo_tree"), "list"),
            (self.env['ir.model.data']._xmlid_to_res_id("cyllo_project_todo.project_task_view_todo_form"), "form"),
            (self.env['ir.model.data']._xmlid_to_res_id("cyllo_project_todo.project_task_view_todo_calendar"), "calendar"),
            (self.env['ir.model.data']._xmlid_to_res_id("cyllo_project_todo.project_task_view_todo_activity"), "activity"),
        ]

    @api.model
    def _cron_send_task_reminders(self):
        """ Called by a cron every few minutes: pushes the in-app notification
        and/or email for every to-do whose reminder time has come. """
        due_tasks = self.sudo().search([
            ('reminder_datetime', '!=', False),
            ('reminder_datetime', '<=', fields.Datetime.now()),
            ('reminder_sent', '=', False),
            ('state', 'not in', ['1_done', '1_canceled']),
        ])
        for task in due_tasks:
            task._send_reminder()
        due_tasks.write({'reminder_sent': True})

    def _send_reminder(self):
        self.ensure_one()
        partners = self.user_ids.partner_id
        if not partners:
            return

        if self.reminder_notify_type in ('notification', 'both'):
            self.message_post(
                body=_(
                    "⏰ Reminder: %(name)s%(deadline)s",
                    name=self.name,
                    deadline=self.date_deadline and _(" (due %s)", self.date_deadline) or "",
                ),
                subject=_("To-do reminder"),
                partner_ids=partners.ids,
                subtype_xmlid='mail.mt_comment',
            )

        if self.reminder_notify_type in ('email', 'both'):
            template = self.env.ref(
                'cyllo_project_todo.mail_template_todo_reminder', raise_if_not_found=False)
            if template:
                template.send_mail(
                    self.id,
                    force_send=True,
                    email_values={'recipient_ids': [(6, 0, partners.ids)]},
                )

    # ---- My Day: computed fields ----
    @api.model
    def _my_day_today(self):
        return fields.Datetime.context_timestamp(self, fields.Datetime.now()).date()

    @api.model
    def _my_day_get_completed_hours(self):
        value = self.env['ir.config_parameter'].sudo().get_param('cyllo_todo.completed_hours')
        return int(value) if value else 24

    @api.model
    def _my_day_get_upcoming_days(self):
        """ Number of days ahead shown in Upcoming; 0 means no limit. """
        value = self.env['ir.config_parameter'].sudo().get_param('cyllo_todo.upcoming_days')
        return int(value) if value and int(value) > 0 else 0

    def _my_day_status_map(self):
        """ {task id: my.day.status} of the current user. """
        ids = [i for i in self.ids if isinstance(i, int)]
        statuses = self.env['my.day.status'].sudo().search(
            [('user_id', '=', self.env.uid), ('task_id', 'in', ids)])
        return {status.task_id.id: status for status in statuses}

    def _my_day_deadline_date(self):
        self.ensure_one()
        if not self.date_deadline:
            return False
        if self.my_day_type == 'activity':
            # the deadline of an activity is a date, stored as midnight
            return self.date_deadline.date()
        return fields.Datetime.context_timestamp(self, self.date_deadline).date()

    def _my_day_kind(self, status, today):
        """ Built-in kind of column of the task for the current user. """
        self.ensure_one()
        if self.state == '1_done':
            return 'completed'
        if self.state == '1_canceled':
            return 'cancelled'
        stage = status.stage if status else 'todo'
        if stage not in ('todo', 'in_progress'):
            return 'todo'
        if stage == 'todo':
            deadline = self._my_day_deadline_date()
            if deadline and deadline > today:
                return 'upcoming'
        return stage

    @api.depends_context('uid')
    @api.depends('my_day_stage_ids')
    def _compute_my_day_stage_id(self):
        for task in self:
            task.my_day_stage_id = task.my_day_stage_ids.filtered(
                lambda stage: stage.user_id == self.env.user)[:1]

    def _inverse_my_day_stage_id(self):
        for task in self:
            if task.my_day_stage_id:
                task._my_day_set_stage_id(task.my_day_stage_id)

    def _search_my_day_stage_id(self, operator, value):
        return [('my_day_stage_ids', operator, value)]

    @api.depends_context('uid')
    @api.depends('state', 'date_deadline', 'my_day_type', 'my_day_stage_ids')
    def _compute_my_day_stage(self):
        statuses = self._my_day_status_map()
        today = self._my_day_today()
        for task in self:
            status = statuses.get(task.id)
            kind = task._my_day_kind(status, today)
            custom = status and status.stage_id.stage_type == 'custom'
            task.my_day_stage = 'custom' if custom and kind not in ('completed', 'cancelled') else kind

    @api.depends('project_id', 'my_day_document')
    def _compute_my_day_related_document(self):
        for task in self:
            task.my_day_related_document = task.project_id.name or task.my_day_document or False

    @api.depends_context('uid')
    @api.depends('state', 'date_deadline', 'my_day_type', 'my_day_end')
    def _compute_my_day_is_overdue(self):
        today = self._my_day_today()
        now = fields.Datetime.now()
        for task in self:
            if task.state in CLOSED or not task.date_deadline:
                task.my_day_is_overdue = False
            elif task.my_day_type == 'event':
                task.my_day_is_overdue = bool(task.my_day_end and task.my_day_end < now)
            elif task.my_day_type == 'activity':
                # the deadline of an activity is a date: overdue from the next day
                task.my_day_is_overdue = task._my_day_deadline_date() < today
            else:
                task.my_day_is_overdue = task.date_deadline < now

    def _search_my_day_is_overdue(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            raise UserError(_("Unsupported search on Overdue."))
        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        domain = [
            '&', ('state', 'not in', CLOSED),
            '|', '|',
            '&', ('my_day_type', '=', 'task'),
            ('date_deadline', '<', fields.Datetime.now()),
            '&', ('my_day_type', '=', 'activity'),
            ('date_deadline', '<', fields.Datetime.to_string(datetime.combine(now.date(), time.min))),
            '&', ('my_day_type', '=', 'event'),
            ('my_day_end', '<', fields.Datetime.now()),
        ]
        return domain if (operator == '=') == value else ['!'] + domain

    @api.model
    def _my_day_upcoming_limit(self):
        """ Latest deadline (UTC) the user's Upcoming Days Filter keeps, or False when it is off. """
        user = self.env.user
        days = user.my_day_upcoming_days or 0
        if not user.my_day_filter_upcoming or days <= 0:
            return False
        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        end = now.replace(hour=23, minute=59, second=59, microsecond=0) + timedelta(days=days)
        return end.astimezone(pytz.utc).replace(tzinfo=None)

    def _compute_my_day_in_upcoming_days(self):
        limit = self._my_day_upcoming_limit()
        for task in self:
            task.my_day_in_upcoming_days = bool(
                task.date_deadline and (not limit or task.date_deadline <= limit))

    def _search_my_day_in_upcoming_days(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            raise UserError(_("Unsupported search on Due Soon."))
        limit = self._my_day_upcoming_limit()
        domain = [('date_deadline', '<=', fields.Datetime.to_string(limit))] if limit else [(1, '=', 1)]
        return domain if (operator == '=') == value else ['!'] + domain

    @api.model
    def get_views(self, views, options=None):
        """ Name the My Day "due within" filter after the user's day count, or drop it when the filter is off. """
        res = super().get_views(views, options)
        search = res['views'].get('search')
        my_day_search = self.env.ref('cyllo_project_todo.cyllo_my_day_view_search', raise_if_not_found=False)
        if search and my_day_search and search.get('id') == my_day_search.id:
            arch = etree.fromstring(search['arch'])
            for node in arch.xpath("//filter[@name='upcoming_days']"):
                if self._my_day_upcoming_limit():
                    node.set('string', _("Due within %s days", self.env.user.my_day_upcoming_days))
                else:
                    node.getparent().remove(node)
            search['arch'] = etree.tostring(arch, encoding='unicode')
        return res

    def _order_field_to_sql(self, alias, field_name, direction, nulls, query):
        # overdue items first: a computed flag can only be sorted in SQL
        if field_name == 'my_day_is_overdue':
            now = fields.Datetime.now()
            today = datetime.combine(self._my_day_today(), time.min)
            col = lambda name: SQL.identifier(alias, name)
            return SQL(
                "CASE WHEN %(state)s NOT IN ('1_done', '1_canceled') AND ("
                "(%(type)s = 'task' AND %(deadline)s < %(now)s) OR "
                "(%(type)s = 'activity' AND %(deadline)s < %(today)s) OR "
                "(%(type)s = 'event' AND %(end)s < %(now)s)) THEN 1 ELSE 0 END %(direction)s",
                state=col('state'), type=col('my_day_type'), deadline=col('date_deadline'),
                end=col('my_day_end'), now=now, today=today, direction=direction)
        return super()._order_field_to_sql(alias, field_name, direction, nulls, query)

    @api.depends_context('uid')
    @api.depends('state', 'my_day_stage_ids')
    def _compute_my_day_timer(self):
        statuses = self._my_day_status_map()
        for task in self:
            status = statuses.get(task.id)
            spent = status.time_spent if status else 0
            timer_start = status.timer_start if status else False
            if timer_start and task.state in CLOSED:
                # a task finished from another app stops its timer too
                spent += max(0, int((task.write_date - timer_start).total_seconds()))
                timer_start = False
            task.my_day_time_spent = spent
            task.my_day_timer_start = timer_start

    # ---- My Day: stages ----
    @api.model
    def _read_group_my_day_stage_ids(self, stages, domain, order):
        """ Every column of the user shows, even the empty ones. """
        self.env['my.day.stage']._ensure_user_stages()
        return self.env['my.day.stage'].search([('user_id', '=', self.env.uid)])

    @api.model
    def _my_day_link_stages(self, links):
        """ Put the tasks of ``links`` ({task id: stage}) in the given stage of
        the current user, without touching the stages of other users. """
        if not links:
            return
        cr = self.env.cr
        cr.execute("""
            DELETE FROM my_day_task_stage_rel r
                  USING my_day_stage s
                  WHERE r.stage_id = s.id AND s.user_id = %s AND r.task_id IN %s
        """, (self.env.uid, tuple(links)))
        cr.executemany(
            "INSERT INTO my_day_task_stage_rel (task_id, stage_id) VALUES (%s, %s)",
            [(task_id, stage.id) for task_id, stage in links.items()])
        self.invalidate_model(['my_day_stage_ids', 'my_day_stage_id', 'my_day_stage'])

    def _my_day_set_stage_id(self, stage_rec):
        """ Drop the card in one of the user's stages: the built-in kind of
        the stage moves the source record, a custom stage only remembers the
        column for this user. """
        self.ensure_one()
        user = self.env.user
        if stage_rec.user_id != user:
            raise UserError(_("This stage belongs to another user."))
        target = 'todo' if stage_rec.stage_type == 'custom' else stage_rec.stage_type
        current = 'todo' if self.my_day_stage == 'custom' else self.my_day_stage
        if target != current:
            self._my_day_set_stage(target, current)
        elif stage_rec == self.my_day_stage_id:
            return
        self.env['my.day.status'].sudo()._set(
            user.id, self.id, 'todo' if target == 'upcoming' else target, stage_id=stage_rec.id)
        self._my_day_link_stages({self.id: stage_rec})

    def _my_day_write_state(self, state):
        """ Set the state of a task; a copy of an activity / meeting is changed
        quietly, it only lives in My Day. """
        self.ensure_one()
        if self.my_day_type == 'task':
            self.state = state
        else:
            self.sudo().with_context(
                my_day_sync=True, mail_notrack=True, tracking_disable=True).write({'state': state})

    def _my_day_set_stage(self, stage, current=None):
        self.ensure_one()
        current = current or self.my_day_stage
        if stage == 'upcoming':
            raise UserError(_("Items are moved to Upcoming automatically."))
        if current == 'upcoming' and stage == 'todo':
            raise UserError(_(
                "This item is due later. It moves to To Do on its due day, "
                "or start it now to move it to In Progress."))
        if stage == current:
            return
        Status = self.env['my.day.status'].sudo()
        uid = self.env.uid
        if stage == 'completed':
            if self.my_day_type == 'activity':
                activity = self.env['mail.activity'].browse(self.my_day_source_id)
                if not activity.exists():
                    raise UserError(_("A completed activity cannot be reopened."))
            self._my_day_write_state('1_done')
        elif stage == 'cancelled':
            self._my_day_write_state('1_canceled')
        elif self.state in CLOSED:
            if self.my_day_type == 'activity' and not self.env['mail.activity'].browse(
                    self.my_day_source_id).exists():
                raise UserError(_("A completed activity cannot be reopened."))
            self._my_day_write_state('01_in_progress')
        Status._set(uid, self.id, stage)
        if stage == 'completed':
            if self.my_day_type == 'activity':
                # the activity is really done in Odoo; the copy keeps the card
                # visible until the configured hours have passed
                self.env['mail.activity'].browse(self.my_day_source_id).action_feedback()
            elif self.my_day_type == 'event':
                # a meeting has no done state of its own: leave a note on it
                self.env['calendar.event'].sudo().browse(self.my_day_source_id).message_post(
                    body=_("Marked as done by %s from My Day.", self.env.user.name),
                    subtype_xmlid='mail.mt_note')

    # ---- My Day: create / edit ----
    @api.model
    def _my_day_prepare_create(self, vals_list):
        """ A new My Day item is a task assigned to the current user. """
        result = []
        for vals in vals_list:
            vals = dict(vals)
            if not vals.get('name'):
                raise UserError(_("Please enter a name."))
            stage_rec = self.env['my.day.stage'].browse(
                vals.get('my_day_stage_id') or self.env.context.get('default_my_day_stage_id'))
            if stage_rec:
                if stage_rec.user_id != self.env.user:
                    raise UserError(_("Items cannot be created in this stage."))
                vals['my_day_stage_id'] = stage_rec.id
            vals.setdefault('user_ids', [(6, 0, [self.env.uid])])
            if not vals.get('date_deadline'):
                vals['date_deadline'] = fields.Datetime.now() + (
                    timedelta(days=1) if stage_rec.stage_type == 'upcoming' else timedelta())
            result.append(vals)
        return result

    def _my_day_write_source(self, vals):
        """ Name, description and deadline of a copy are written to its source. """
        for task in self:
            if task.my_day_type == 'activity':
                activity = {}
                if 'name' in vals:
                    activity['summary'] = vals['name']
                if 'description' in vals:
                    activity['note'] = vals['description']
                if vals.get('date_deadline'):
                    deadline = fields.Datetime.context_timestamp(
                        self, fields.Datetime.to_datetime(vals['date_deadline']))
                    activity['date_deadline'] = deadline.date()
                source = self.env['mail.activity'].browse(task.my_day_source_id).exists()
                if source and activity:
                    source.write(activity)
            elif task.my_day_type == 'event':
                event = {key: vals[key] for key in ('name', 'description') if key in vals}
                source = self.env['calendar.event'].browse(task.my_day_source_id).exists()
                if source and event:
                    source.write(event)

    def action_my_day_open_source(self):
        self.ensure_one()
        if self.my_day_type == 'task':
            res_model, res_id = 'project.task', self.id
        elif self.my_day_type == 'event':
            res_model, res_id = 'calendar.event', self.my_day_source_id
        elif self.my_day_type == 'activity':
            return {
                'type': 'ir.actions.act_window',
                'res_model': 'mail.activity',
                'res_id': self.my_day_source_id,
                'view_mode': 'form',
                'views': [(self.env.ref('mail.mail_activity_view_form_popup').id, 'form')],
                'target': 'new',
            }
        else:
            res_model, res_id = self.my_day_res_model, self.my_day_res_id
        return {
            'type': 'ir.actions.act_window',
            'res_model': res_model,
            'res_id': res_id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
        }

    # ---- My Day: listing ----
    @api.model
    def _my_day_domain(self):
        user = self.env.user
        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        to_utc = lambda dt: fields.Datetime.to_string(dt.astimezone(pytz.utc))
        domain = [
            ('user_ids', 'in', [self.env.uid]),
            ('date_deadline', '!=', False),
            '|', ('active', '=', True), ('my_day_type', '!=', 'task'),
            '|', ('my_day_type', '!=', 'event'), ('date_deadline', '>=', to_utc(start)),
        ]
        if user.my_day_hide_completed:
            amount = user.my_day_completed_hours or 0
            if amount > 0:
                cutoff = fields.Datetime.now() - timedelta(**{user.my_day_completed_unit or 'hours': amount})
                domain.extend(['|', ('state', 'not in', CLOSED), ('write_date', '>', cutoff)])
            else:
                domain.append(('state', 'not in', CLOSED))
        return domain


    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, access_rights_uid=None):
        # looking records up by id (reading back a record just created or
        # saved, e.g. one due on another day) must not be filtered
        by_id = any(isinstance(leaf, (list, tuple)) and leaf[0] == 'id'
                    for leaf in domain or [])
        if self.env.context.get('cyllo_my_day') and not self.env.context.get('my_day_sync') \
                and not by_id:
            self.env.flush_all()
            domain = list(domain or []) + self._my_day_domain()
        return super()._search(domain, offset=offset, limit=limit, order=order,
                               access_rights_uid=access_rights_uid)

    @api.model
    def read_group(self, domain, fields, groupby, offset=0, limit=None, orderby=False, lazy=True):
        # my_day_stage_id is computed: group by the many2many it is read from
        if 'my_day_stage_id' in groupby and (not lazy or groupby[0] == 'my_day_stage_id'):
            groupby = ['my_day_stage_ids' if f == 'my_day_stage_id' else f for f in groupby]
            result = super().read_group(domain, fields, groupby, offset, limit, orderby, lazy)
            own = set(self.env['my.day.stage'].search([('user_id', '=', self.env.uid)]).ids)
            groups = []
            for group in result:
                stage = group.pop('my_day_stage_ids', False)
                count = group.pop('my_day_stage_ids_count', 0)
                if stage and stage[0] not in own:
                    continue
                group['my_day_stage_id'] = stage
                group['my_day_stage_id_count'] = count
                groups.append(group)
            return groups
        return super().read_group(domain, fields, groupby, offset, limit, orderby, lazy)

    @api.model
    def web_read_group(self, domain, fields, groupby, limit=None, offset=0,
                       orderby=False, lazy=True):
        if self.env.context.get('cyllo_my_day'):
            self._my_day_sync()
        result = super().web_read_group(
            domain, fields, groupby, limit=limit, offset=offset, orderby=orderby, lazy=lazy)
        if groupby and groupby[0] == 'my_day_stage_id':
            # Upcoming is always folded
            for group in result['groups']:
                stage = group.get('my_day_stage_id')
                if not stage:
                    continue
                stage_rec = self.env['my.day.stage'].browse(stage[0])
                group['__fold'] = stage_rec.stage_type == 'upcoming' or stage_rec.fold
        return result

    @api.model
    def web_search_read(self, domain, specification, offset=0, limit=None, order=None,
                        count_limit=None):
        if self.env.context.get('cyllo_my_day'):
            self._my_day_sync(throttle=3)
        return super().web_search_read(
            domain, specification, offset=offset, limit=limit, order=order,
            count_limit=count_limit)

    # ---- My Day: copies of activities / meetings and stage links ----
    @api.model
    def _my_day_sync(self, throttle=0):
        """ Bring My Day up to date for the current user: copy the due
        activities and meetings into archived tasks and put every item in the
        column that matches its state. """
        registry = self.env.registry
        key = (self.env.uid, self.env.cr.dbname)
        last = getattr(registry, '_my_day_last_sync', {})
        if throttle and time_module.monotonic() - last.get(key, -throttle) < throttle:
            return
        user = self.env.user
        self.env['my.day.stage']._ensure_user_stages()
        Task = self.sudo().with_context(
            active_test=False, cyllo_my_day=False, my_day_sync=True, mail_notrack=True,
            tracking_disable=True, mail_create_nosubscribe=True, mail_create_nolog=True,
            mail_auto_subscribe_no_notify=True)
        self._my_day_sync_activities(Task, user)
        self._my_day_sync_events(Task, user)
        self._my_day_sync_stages(user)
        self.env.flush_all()
        last[key] = time_module.monotonic()
        registry._my_day_last_sync = last

    @api.model
    def _my_day_sync_copies(self, Task, user, copy_type, sources):
        """ Create, update and remove the copies of one kind; ``sources`` is
        {source id: values}. A closed copy is kept as the snapshot of an
        activity / meeting that is done or cancelled. """
        existing = Task.search([('my_day_type', '=', copy_type), ('user_ids', 'in', [user.id])])
        by_source = {}
        for copy in existing:
            if copy.my_day_source_id in by_source:
                copy.unlink()
            else:
                by_source[copy.my_day_source_id] = copy
        for source_id, vals in sources.items():
            copy = by_source.get(source_id)
            if not copy:
                Task.create(dict(
                    vals, my_day_type=copy_type, my_day_source_id=source_id, active=False,
                    user_ids=[(6, 0, [user.id])]))
            elif copy.state not in CLOSED:
                changed = {key: value for key, value in vals.items()
                           if key != 'description' and copy[key] != value}
                if changed:
                    copy.write(dict(changed, description=vals.get('description')))
        for source_id, copy in by_source.items():
            if source_id not in sources and copy.state not in CLOSED:
                copy.unlink()

    @api.model
    def _my_day_sync_activities(self, Task, user):
        activities = self.env['mail.activity'].sudo().search(
            [('user_id', '=', user.id), ('date_deadline', '!=', False)])
        self._my_day_sync_copies(Task, user, 'activity', {
            activity.id: {
                'name': activity.summary or activity.activity_type_id.name or _("Activity"),
                'description': activity.note,
                'date_deadline': datetime.combine(activity.date_deadline, time.min),
                'my_day_activity_type': activity.activity_type_id.name,
                'my_day_document': activity.res_name,
                'my_day_res_model': activity.res_model,
                'my_day_res_id': activity.res_id,
            } for activity in activities})

    @api.model
    def _my_day_sync_events(self, Task, user):
        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        events = self.env['calendar.event'].sudo().search([
            ('attendee_ids', 'any', [('partner_id', '=', user.partner_id.id),
                                     ('state', '!=', 'declined')]),
            ('start', '>=', fields.Datetime.to_string(start.astimezone(pytz.utc))),
        ])
        self._my_day_sync_copies(Task, user, 'event', {
            event.id: {
                'name': event.name,
                'description': event.description,
                'date_deadline': event.start,
                'my_day_end': event.stop,
                'my_day_res_model': 'calendar.event',
                'my_day_res_id': event.id,
            } for event in events})

    @api.model
    def _my_day_sync_stages(self, user):
        """ Keep each item in the column of its computed kind, unless the user
        picked a personal column for it. """
        tasks = self.with_context(active_test=False, cyllo_my_day=False).search(
            self._my_day_domain())
        statuses = tasks._my_day_status_map()
        stages = self.env['my.day.stage'].search([('user_id', '=', user.id)])
        first_of_kind = {}
        for stage in stages:
            first_of_kind.setdefault(stage.stage_type, stage)
        today = self._my_day_today()
        links = {}
        for task in tasks:
            status = statuses.get(task.id)
            kind = task._my_day_kind(status, today)
            chosen = status.stage_id if status and status.stage_id.user_id == user else False
            if chosen and chosen.stage_type == 'custom' and kind not in ('completed', 'cancelled'):
                target = chosen
            elif chosen and chosen.stage_type == kind:
                target = chosen
            else:
                target = first_of_kind.get(kind)
            current = task.my_day_stage_ids.filtered(lambda stage: stage.user_id == user)
            if target and current != target:
                links[task.id] = target
        self._my_day_link_stages(links)
