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
from odoo.exceptions import UserError


STAGE_TYPES = [
    ('upcoming', 'Upcoming'),
    ('todo', 'To Do'),
    ('in_progress', 'In Progress'),
    ('completed', 'Completed'),
    ('cancelled', 'Cancelled'),
    ('custom', 'Custom'),
]


class CylloMyDayStage(models.Model):
    """ A column of the My Day board. Every user owns and manages their own
    stages; "Behaves as" decides how a card dropped in the column is handled. """
    _name = 'my.day.stage'
    _description = 'My Day Stage'
    _order = 'sequence, id'
    _fold_name = 'fold'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=50)
    user_id = fields.Many2one('res.users', required=True, ondelete='cascade',
                              default=lambda self: self.env.uid, index=True)
    stage_type = fields.Selection(
        STAGE_TYPES, string="Behaves as", required=True, default='custom',
        help="Upcoming is filled automatically from the deadline. Completed and Cancelled close the source record. "
             "Custom is a personal column that leaves the source untouched.")
    fold = fields.Boolean(string="Folded in Kanban")

    @api.model
    def _default_stage_values(self):
        return [
            (_("Upcoming"), 10, 'upcoming', True),
            (_("To Do"), 20, 'todo', False),
            (_("In Progress"), 30, 'in_progress', False),
            (_("Completed"), 40, 'completed', False),
            (_("Cancelled"), 50, 'cancelled', False),
        ]

    @api.model
    def _ensure_user_stages(self, users=None):
        """ Give users that have no stage yet the default set. """
        users = users or self.env.user
        have = {g['user_id'][0] for g in self.sudo().read_group(
            [('user_id', 'in', users.ids)], ['user_id'], ['user_id'])}
        vals = [{'name': name, 'sequence': sequence, 'stage_type': stage_type,
                 'fold': fold, 'user_id': user.id}
                for user in users if user.id not in have
                for name, sequence, stage_type, fold in self._default_stage_values()]
        if vals:
            self.sudo().create(vals)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if 'sequence' not in vals and vals.get('stage_type', 'custom') == 'custom':
                # a new personal column goes after the last one of its user
                last = self.sudo().search(
                    [('user_id', '=', vals.get('user_id', self.env.uid))],
                    order='sequence desc', limit=1)
                vals['sequence'] = (last.sequence + 1) if last else 50
        return super().create(vals_list)

    def write(self, vals):
        res = super().write(vals)
        if 'stage_type' in vals or 'user_id' in vals:
            self._check_required_types()
        return res

    def unlink(self):
        users = self.user_id
        res = super().unlink()
        self.browse()._check_required_types(users)
        return res

    def _check_required_types(self, users=None):
        """ The automatic moves need one stage of each built-in kind. """
        users = users or self.user_id
        for user in users:
            kinds = set(self.sudo().search(
                [('user_id', '=', user.id)]).mapped('stage_type'))
            missing = {t for t, _label in STAGE_TYPES if t != 'custom'} - kinds
            if missing and kinds:
                labels = dict(STAGE_TYPES)
                raise UserError(_(
                    "Keep at least one stage for each of: %s.",
                    ', '.join(labels[t] for t in sorted(missing))))
