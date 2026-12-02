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
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

COMPLETED_HOURS_PARAM = 'cyllo_todo.completed_hours'
DEFAULT_COMPLETED_HOURS = 24


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    my_day_hide_completed = fields.Boolean(
        string='Hide Completed After',
        help="When enabled, completed and cancelled items stay in My Day for the specified time, then disappear."
    )

    my_day_completed_hours = fields.Integer(
        string='Hide Completed After (time)', default=DEFAULT_COMPLETED_HOURS,
        help="Completed and cancelled items stay in My Day for this long, "
             "then disappear. Use 0 to hide them immediately.")

    my_day_completed_unit = fields.Selection(
        [('days', 'Days'), ('hours', 'Hours'), ('minutes', 'Minutes')],
        string='Hide Completed After (unit)', default='hours', required=True)

    my_day_filter_upcoming = fields.Boolean(
        string='Upcoming Days Filter',
        help="When enabled, only show upcoming items that are due within the specified days."
    )

    my_day_upcoming_days = fields.Integer(
        string='Upcoming Days Filter',
        help="Only show Upcoming items that are due within this many days from "
             "today (for example 7 shows what is due up to 7 days ahead). "
             "Leave it at 0 to show every upcoming item.")

    @api.constrains('my_day_completed_hours', 'my_day_upcoming_days')
    def _check_my_day_values(self):
        if any(rec.my_day_completed_hours < 0 or rec.my_day_upcoming_days < 0
               for rec in self):
            raise ValidationError(_("The number of hours or days cannot be negative."))

    @api.model
    def get_values(self):
        try:
            res = super().get_values()
        except Exception:
            res = {}
        user = self.env.user
        res.update({
            'my_day_hide_completed': user.my_day_hide_completed,
            'my_day_completed_hours': user.my_day_completed_hours,
            'my_day_completed_unit': user.my_day_completed_unit,
            'my_day_filter_upcoming': user.my_day_filter_upcoming,
            'my_day_upcoming_days': user.my_day_upcoming_days,
        })
        return res

    def set_values(self):
        if self.env.is_admin():
            super().set_values()
        # Persist preferences specifically to the current user
        self.env.user.sudo().write({
            'my_day_hide_completed': self.my_day_hide_completed,
            'my_day_completed_hours': self.my_day_completed_hours,
            'my_day_completed_unit': self.my_day_completed_unit or 'hours',
            'my_day_filter_upcoming': self.my_day_filter_upcoming,
            'my_day_upcoming_days': self.my_day_upcoming_days,
        })

    def execute(self):
        if not self.env.is_admin():
            self.ensure_one()
            self.set_values()
            return {
                'type': 'ir.actions.client',
                'tag': 'reload',
            }
        return super().execute()

    def _compute_display_name(self):
        action = self.env['ir.actions.act_window'].sudo().search([('res_model', '=', self._name)], limit=1)
        for record in self:
            record.display_name = action.name or record._name

    def cancel(self):
        actions = self.env['ir.actions.act_window'].sudo().search([('res_model', '=', self._name)], limit=1)
        if actions:
            return actions.read()[0]
        return {}
