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
from odoo import fields, models


class CylloDigitizeFieldSchema(models.TransientModel):
    _name = 'cyllo.digitize.field.schema'
    _description = "Digitization Field Schema Viewer"

    digitize_id = fields.Many2one(
        'cyllo.digitize',
        string="Digitization Configuration",
        required=True,
        ondelete='cascade',
    )
    name = fields.Char(readonly=True)
    model_name = fields.Char(string="Target Model", readonly=True)
    field_count = fields.Integer(string="Configured Fields", readonly=True)
    schema_json = fields.Text(string="Field Schema (JSON)", readonly=True)
