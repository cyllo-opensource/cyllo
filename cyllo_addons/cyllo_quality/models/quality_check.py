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

class QualityCheck(models.Model):
    _name = 'quality.check'
    _description = 'Quality Check'
    _rec_name = 'reference'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    reference = fields.Char(default='', readonly=True, tracking=True, copy=False)
    name = fields.Char(tracking=True)
    quality_control_id = fields.Many2one('quality.control.point',
                                         string='Quality Control Point',
                                         tracking=True, required= True)
    user_id = fields.Many2one('res.users', string='Responsible',
                              tracking=True, store=True, readonly=False,
                              default=lambda self: self.env.user)
    quality_team_id = fields.Many2one('quality.team', string='Team',
                                      tracking=True)
    qc_alert_count = fields.Integer(compute='_compute_qc_alert')
    picking_id = fields.Many2one('stock.picking', string='Picking')
    control_type = fields.Selection([
        ('operation', 'Operation'),
        ('product', 'Product'),
        ('quantity', 'Quantity')
    ], default='product', required=True, tracking=True)
    quantity = fields.Integer(string='Quantity')
    uom_id = fields.Many2one('uom.uom', readonly=True)
    product_ids = fields.Many2many('product.product',
                                   compute='_compute_products', store=True)
    product_id = fields.Many2one('product.product',
                                 domain="[('id', 'in', product_ids)]")
    quality_check_line_ids = fields.One2many('quality.check.line',
                                             'quality_check_id', store=True,
                                             compute='_compute_quality_check_line_ids')
    company_id = fields.Many2one(
        'res.company', required=True,
        default=lambda self: self.env.company, tracking=True)
    active = fields.Boolean(default=True, tracking=True, copy=False)
    state = fields.Selection([
        ('todo', 'To Do'),
        ('ongoing', 'Ongoing'),
        ('pass', 'Pass'),
        ('fail', 'Fail'),
    ], string="Status", default='todo',
        tracking=True, compute='_compute_state', store=True)
    restrict_if_failed = fields.Boolean(
        string='Restrict Further Processing if Failed',
        related='quality_control_id.restrict_if_failed', store=True)
    failure_location_id = fields.Many2one(
        'stock.location', string='Failure Location',
        compute='_compute_failure_location_id', store=True, readonly=False,
        help="Location the failed quantity is moved to. Defaults to the one "
             "set on the quality control point and can be overridden here.")
    failed_qty = fields.Float(
        string='Failed Quantity', digits='Product Unit of Measure',
        compute='_compute_failed_qty', store=True, readonly=False, copy=False,
        help="Quantity to route to the Failure Location. Defaults to the "
             "quantity covered by this check.")
    is_failure_routed = fields.Boolean(
        string='Failed Quantity Routed', readonly=True, copy=False)
    failure_move_id = fields.Many2one(
        'stock.move', string='Failure Move', readonly=True, copy=False)

    @api.model
    def create(self, vals):
        """Supering create function to add reference"""
        if vals.get('reference', '') == '':
            vals['reference'] = self.env['ir.sequence'].next_by_code(
                'quality.check') or ''
        return super(QualityCheck, self).create(vals)

    @api.depends('quality_check_line_ids.is_checked',
                 'quality_check_line_ids.status')
    def _compute_state(self):
        for record in self:
            lines = record.quality_check_line_ids
            if not lines:
                record.state = 'todo'
                continue
            checked_lines = lines.filtered(lambda l: l.is_checked)
            # Nothing checked
            if not checked_lines:
                record.state = 'todo'
            # Some checked but not all
            elif len(checked_lines) < len(lines):
                record.state = 'ongoing'
            # All checked
            else:
                # If any line failed → FAIL
                if any(line.status == 'fail' for line in lines):
                    record.state = 'fail'
                else:
                    record.state = 'pass'

    @api.depends('quality_control_id.failure_location_id')
    def _compute_failure_location_id(self):
        for record in self:
            record.failure_location_id = \
                record.quality_control_id.failure_location_id

    @api.depends('state', 'quantity')
    def _compute_failed_qty(self):
        for record in self:
            record.failed_qty = record.quantity if record.state == 'fail' else 0.0

    @api.depends('quality_control_id')
    def _compute_products(self):
        for record in self:
            record.product_ids = record.quality_control_id.product_ids.ids

    @api.depends('quality_control_id')
    def _compute_quality_check_line_ids(self):
        for record in self:
            record.quality_check_line_ids = [fields.Command.clear()] + [
                fields.Command.create({
                    'quality_check_id': record.id,
                    'quality_inspection_id': qc.id,
                    'quality_control_id': qc.quality_control_id.id,
                    'inspection_action_id': qc.inspection_action_id.id,
                    'inspection_type_id': qc.inspection_type_id.id,
                    'instruction': qc.instruction,
                    'blocked_by_id': qc.blocked_by_id.id,
                    'measure_start': qc.measure_start,
                    'measure_end': qc.measure_end,
                    'unit_id': qc.unit_id.id,
                    'unit_value': {
                        "unit": {
                            "id": qc.value['unit'].get('id'),
                            "name": qc.value['unit'].get('name') or ""
                        },
                        "value": qc.value.get('value')
                    },
                }) for qc in record.quality_control_id.quality_inspection_ids]

    def _get_alert_product(self):
        """Product to record on an alert raised from this check.
        """
        self.ensure_one()
        if self.product_id:
            return self.product_id
        if not self.picking_id:
            return self.env['product.product']
        products = self.picking_id.move_ids_without_package.product_id
        qcp = self.quality_control_id
        if qcp:
            all_categ = self.env.ref('product.product_category_all',
                                     raise_if_not_found=False)
            all_categ_id = all_categ.id if all_categ else False
            products = products.filtered(
                lambda p: qcp.is_matching_product(p, all_categ_id))
        return products if len(products) == 1 else self.env['product.product']

    def _compute_qc_alert(self):
        for qc in self:
            qc.qc_alert_count = self.env['quality.alert'].search_count(
                [('quality_check_id', '=', qc.id)])

    def action_view_quality_alert(self):
        quality_alert = self.env['quality.alert'].search(
            [('quality_check_id', '=', self.id)])
        return {
            'name': 'Quality Checks',
            'view_mode': 'tree,form,kanban',
            'res_model': 'quality.alert',
            'domain': [('id', 'in', quality_alert.ids)],
            'type': 'ir.actions.act_window',
            'target': 'current',
        }

    def get_quality_check_actions(self):
        quality_checks = self.exists()
        if not quality_checks:
            return []

        quality_control = quality_checks.read(
            ['reference', 'quality_check_line_ids', 'quality_control_id',
             'control_type', 'product_id', 'user_id', 'quality_team_id',
             'quantity'])
        for qc, qc_rec in zip(quality_control, quality_checks):
            qc['quality_check_line_ids'] = qc_rec.quality_check_line_ids.read()
        return quality_control
