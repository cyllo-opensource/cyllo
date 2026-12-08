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
import json

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class CylloDigitizeFieldConfig(models.TransientModel):
    _name = 'cyllo.digitize.field.config'
    _description = "Digitization Field Configuration Wizard"

    digitize_id = fields.Many2one(
        'cyllo.digitize',
        string="Digitization Configuration",
        required=True,
        ondelete='cascade',
    )
    field_path = fields.Char(string="Field Path", required=True)
    field_label = fields.Char(string="Field", readonly=True)
    field_type = fields.Char(string="Field Type", readonly=True)
    model_name = fields.Char(string="Model", readonly=True)
    relation_model = fields.Char(string="Related Model", readonly=True)
    relation_model_id = fields.Many2one('ir.model', string="Related Model Record", readonly=True)
    ir_model_field_id = fields.Many2one('ir.model.fields', string="Field Record", readonly=True)
    has_code_default = fields.Boolean(string="Has Default in Code", readonly=True)
    code_default_display = fields.Char(string="Code Default", readonly=True)

    default_char = fields.Char(string="Default Value")
    default_integer = fields.Char(string="Default Value")
    default_float = fields.Char(string="Default Value")
    default_boolean = fields.Selection(
        selection=[
            ('true', 'True'),
            ('false', 'False'),
        ],
        string="Default Value",
    )
    default_date = fields.Date(string="Default Value")
    default_datetime = fields.Datetime(string="Default Value")

    default_selection_id = fields.Many2one(
        'ir.model.fields.selection',
        string="Default Value",
        domain="[('field_id', '=', ir_model_field_id)]",
    )
    default_char_selection = fields.Char(string="Default Value")

    default_reference = fields.Reference(
        string="Default Record",
        selection='_selection_target_model',
    )

    keywords = fields.Char(
        string="Keywords / Aliases",
        help="Document labels or terms matching this field (e.g. 'Billed To', 'Customer', 'PO #')"
    )

    record_creation_mode = fields.Selection(
        selection=[
            ('auto', 'Automatic'),
            ('ignore', 'Do Not Create'),
            ('cancel', 'Cancel'),
        ],
        string="Record Creation",
        default='ignore',
        help="Specify how to handle relational values when not found in the database during digitization: "
             "Automatic (create automatically), Do Not Create (skip creating and keep empty), "
             "Cancel (block creation if no value found/matched)."
    )

    has_selection_records = fields.Boolean(
        string="Has Selection Records",
        compute="_compute_has_selection_records",
    )

    @api.model
    def _selection_target_model(self):
        models = self.env['ir.model'].sudo().search([('transient', '=', False)])
        return [(m.model, m.name) for m in models]

    @api.depends('ir_model_field_id', 'field_type')
    def _compute_has_selection_records(self):
        for rec in self:
            if rec.field_type == 'selection' and rec.ir_model_field_id:
                count = self.env['ir.model.fields.selection'].sudo().search_count([
                    ('field_id', '=', rec.ir_model_field_id.id)
                ])
                rec.has_selection_records = count > 0
            else:
                rec.has_selection_records = False

    def action_save(self):
        self.ensure_one()
        digitize = self.digitize_id
        configs = dict(digitize.field_configs or {})
        field_conf = dict(configs.get(self.field_path, {}))

        # 1. Handle default value (only if no default is defined in code)
        if not self.has_code_default:
            new_val = None
            ftype = self.field_type
            if ftype in ('char', 'text', 'html'):
                if self.default_char and self.default_char.strip():
                    new_val = self.default_char.strip()
            elif ftype == 'integer':
                if self.default_integer and self.default_integer.strip():
                    try:
                        new_val = int(self.default_integer.strip())
                    except (ValueError, TypeError):
                        raise UserError(_("Default value must be a valid integer."))
            elif ftype in ('float', 'monetary'):
                if self.default_float and self.default_float.strip():
                    try:
                        new_val = float(self.default_float.strip().replace(',', ''))
                    except (ValueError, TypeError):
                        raise UserError(_("Default value must be a valid number."))
            elif ftype == 'boolean':
                if self.default_boolean == 'true':
                    new_val = True
                elif self.default_boolean == 'false':
                    new_val = False
            elif ftype == 'date':
                new_val = str(self.default_date) if self.default_date else None
            elif ftype == 'datetime':
                new_val = str(self.default_datetime) if self.default_datetime else None
            elif ftype == 'selection':
                if self.default_selection_id:
                    new_val = self.default_selection_id.value
                elif self.default_char_selection and self.default_char_selection.strip():
                    new_val = self.default_char_selection.strip()
            elif ftype in ('many2one', 'many2many'):
                if self.default_reference:
                    ref_rec = self.default_reference
                    new_val = [ref_rec.id, ref_rec.display_name]

            if new_val is not None:
                field_conf['default_value'] = new_val
            else:
                field_conf.pop('default_value', None)
        else:
            field_conf.pop('default_value', None)

        # 2. Handle keywords (stored directly per field in JSON field_configs)
        raw_kws = self.keywords
        keywords = []
        if raw_kws:
            try:
                if isinstance(raw_kws, str) and raw_kws.strip().startswith('['):
                    parsed = json.loads(raw_kws)
                    if isinstance(parsed, list):
                        keywords = [str(k).strip() for k in parsed if str(k).strip()]
                elif isinstance(raw_kws, str):
                    keywords = [k.strip() for k in raw_kws.split(',') if k.strip()]
                elif isinstance(raw_kws, list):
                    keywords = [str(k).strip() for k in raw_kws if str(k).strip()]
            except Exception:
                keywords = [k.strip() for k in str(raw_kws).split(',') if k.strip()]
        if keywords:
            field_conf['keywords'] = keywords
        else:
            field_conf.pop('keywords', None)

        # 3. Handle record creation mode (applicable for many2one and many2many)
        if self.field_type in ('many2one', 'many2many') and self.record_creation_mode:
            field_conf['record_creation_mode'] = self.record_creation_mode
        else:
            field_conf.pop('record_creation_mode', None)

        # 4. Update field_configs on cyllo.digitize
        if field_conf:
            configs[self.field_path] = field_conf
        else:
            configs.pop(self.field_path, None)

        digitize.field_configs = configs
        return {'type': 'ir.actions.act_window_close'}
