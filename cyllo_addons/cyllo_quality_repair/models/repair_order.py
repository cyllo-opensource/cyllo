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
from odoo.exceptions import UserError, ValidationError


class RepairOrder(models.Model):
    _inherit = 'repair.order'

    is_quality_check = fields.Boolean(compute='_compute_quality_checks', store=True, copy=False)
    is_quality_check_created = fields.Boolean(default=False, copy=False)
    quality_control_point_ids = fields.Many2many('quality.control.point', copy=False)
    quality_check_ids = fields.Many2many('quality.check', copy=False)
    qc_count = fields.Integer(compute='_compute_quality_checks', copy=False)
    qc_checked_count = fields.Integer(compute='_compute_quality_checks', copy=False)

    def action_validate(self):
        res = super(RepairOrder, self).action_validate()
        all_category = self.env.ref('product.product_category_all', raise_if_not_found=False)
        all_cat_id = all_category.id if all_category else False
        quality_points = self.env['quality.control.point'].search(
            [('operation_type_ids', 'in', self.picking_type_id.id)])
        quality_control_points = []
        for point in quality_points:
            if point.is_matching_product(self.product_id, all_cat_id):
                quality_control_points.append(point.id)

        if quality_control_points:
            self.quality_control_point_ids = [fields.Command.set(quality_control_points)]
            self.action_quality_check()
        return res

    def action_quality_check(self):
        if self.product_qty == 0:
            raise UserError(
                _("You cannot perform a quality check if the quantity is zero."))
        if not self.is_quality_check_created:
            all_category = self.env.ref('product.product_category_all', raise_if_not_found=False)
            all_cat_id = all_category.id if all_category else False
            qc_ids = []
            for qcp in self.quality_control_point_ids:
                if qcp.is_matching_product(self.product_id, all_cat_id):
                    qty = (self.product_qty * qcp.control_quantity) / 100 if qcp.control_type == 'quantity' else self.product_qty
                    quality_check = self.env['quality.check'].create({
                        'name': self.name,
                        'quality_control_id': qcp.id,
                        'product_id': self.product_id.id,
                        'repair_id': self.id,
                        'control_type': qcp.control_type,
                        'quantity': qty,
                        'uom_id': self.product_uom.id
                    })
                    qc_ids.append(quality_check.id)
            if not qc_ids:
                raise UserError(_("No Quality Checks could be generated. Please verify your Quality Control Point configuration (Operations, Products, and Categories)."))
            self.quality_check_ids = [fields.Command.set(qc_ids)]
            self.is_quality_check_created = True

    @api.depends('quality_check_ids', 'quality_check_ids.quality_check_line_ids.is_checked', 'quality_control_point_ids')
    def _compute_quality_checks(self):
        for repair in self:
            if repair.quality_check_ids:
                all_lines = repair.quality_check_ids.quality_check_line_ids
                repair.qc_count = len(all_lines)
                repair.qc_checked_count = len(all_lines.filtered('is_checked'))
            else:
                count = sum(len(qcp.quality_inspection_ids) for qcp in repair.quality_control_point_ids)
                repair.qc_count = count
                repair.qc_checked_count = 0

            if repair.quality_control_point_ids:
                repair.is_quality_check = (repair.qc_count == 0 or repair.qc_count != repair.qc_checked_count)
            else:
                repair.is_quality_check = False

    def action_view_quality_check(self):
        return {
            'name': 'Quality Check lines',
            'view_mode': 'tree,form',
            'res_model': 'quality.check.line',
            'domain': [('quality_check_id', 'in', self.quality_check_ids.ids)],
            'type': 'ir.actions.act_window',
            'target': 'current',
        }

    def _get_restricted_quality_checks(self):
        """Failed checks that must block End Repair."""
        self.ensure_one()
        return self.quality_check_ids.filtered(
            lambda qc: qc.state == 'fail' and qc.restrict_if_failed)

    def _check_quality_failure_restriction(self):
        """Refuse End Repair for every failed restricted quality check."""
        for repair in self:
            for check in repair._get_restricted_quality_checks():
                raise UserError(_(
                    "Quality check %(reference)s failed for %(product)s. "
                    "The quality control point %(point)s restricts further "
                    "processing, so this repair cannot be ended.",
                    reference=check.reference,
                    product=check.product_id.display_name
                            or repair.product_id.display_name,
                    point=check.quality_control_id.name))

    def action_repair_end(self):
        for repair in self:
            if repair.is_quality_check:
                pending = repair.qc_count - repair.qc_checked_count
                if pending > 0:
                    raise UserError(_(
                        "You must complete %s pending quality checks before ending the repair.") % pending)
                raise UserError(_(
                    "You must generate and complete quality checks before ending the repair."))
            repair._check_quality_failure_restriction()
        return super(RepairOrder, self).action_repair_end()

    def _get_quality_checks_to_route(self):
        """Failed checks routed when restriction is not enabled."""
        self.ensure_one()
        return self.quality_check_ids.filtered(
            lambda qc: qc.state == 'fail'
            and not qc.restrict_if_failed
            and qc.failure_location_id
            and not qc.is_failure_routed)

    def _route_failed_product(self, checks):
        """Route the repair's existing completion move to the failure location."""
        self.ensure_one()
        location = checks[:1].failure_location_id
        move = self.move_id
        source = move.location_id or self.location_id
        if not location or not move or not source or location == source:
            return self.env['stock.move']
        move.location_dest_id = location
        move.move_line_ids.location_dest_id = location
        checks.write({
            'is_failure_routed': True,
            'failure_move_id': move.id,
        })
        uom = self.product_uom or self.product_id.uom_id
        self.message_post(body=_(
            "Quality check failed: %(quantity)s %(uom)s of %(product)s "
            "moved to %(location)s.",
            quantity=self.product_qty,
            uom=uom.name,
            product=self.product_id.display_name,
            location=location.display_name))
        return move

    def action_repair_done(self):
        """Move the product to the failure location if its check failed."""
        checks_by_repair = {}
        for repair in self:
            checks = repair._get_quality_checks_to_route()
            if checks:
                checks_by_repair[repair.id] = checks
        res = super(RepairOrder, self).action_repair_done()
        for repair in self.filtered(
                lambda r: r.id in checks_by_repair and r.state == 'done'):
            repair._route_failed_product(checks_by_repair[repair.id])
        return res

