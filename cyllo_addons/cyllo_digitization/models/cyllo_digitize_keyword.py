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
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class CylloDigitizeKeyword(models.Model):
    _name = 'cyllo.digitize.keyword'
    _description = "Digitization Field Keyword"
    _order = 'name'

    name = fields.Char(string="Keyword", required=True, index=True, translate=True)
    color = fields.Integer(default=0)

    _sql_constraints = [
        ('name_uniq', 'unique(name)', 'Keyword must be unique!'),
    ]

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if 'name' in vals and isinstance(vals['name'], str):
                vals['name'] = vals['name'].strip()
        return super().create(vals_list)

    @api.model
    def name_create(self, name):
        clean_name = (name or '').strip()
        if not clean_name:
            raise UserError(_("Keyword cannot be empty."))
        existing = self.search([('name', '=ilike', clean_name)], limit=1)
        if existing:
            return existing.id, existing.display_name
        return super().name_create(clean_name)

