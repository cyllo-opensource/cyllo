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
from odoo.tools import float_compare, float_is_zero
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    is_quality_check = fields.Boolean(compute='_compute_quality_checks', store=True, copy=False)
    is_quality_check_created = fields.Boolean(default=False, copy=False)
    quality_control_point_ids = fields.Many2many('quality.control.point', copy=False)
    quality_check_ids = fields.Many2many('quality.check', copy=False)
    qc_count = fields.Integer(compute='_compute_quality_checks', copy=False)
    qc_checked_count = fields.Integer(compute='_compute_quality_checks', copy=False)

    @api.depends('quality_check_ids', 'quality_check_ids.quality_check_line_ids.is_checked', 'quality_control_point_ids')
    def _compute_quality_checks(self):
        all_category = self.env.ref('product.product_category_all', raise_if_not_found=False)
        all_cat_id = all_category.id if all_category else False
        for picking in self:
            if picking.quality_check_ids:
                all_lines = picking.quality_check_ids.quality_check_line_ids
                picking.qc_count = len(all_lines)
                picking.qc_checked_count = len(all_lines.filtered('is_checked'))
            else:
                count = 0
                for qcp in picking.quality_control_point_ids:
                    num_actions = len(qcp.quality_inspection_ids)
                    if qcp.control_type == 'operation':
                        count += num_actions
                    else:
                        matching_moves = picking.move_ids_without_package.filtered(
                            lambda m: qcp.is_matching_product(m.product_id, all_cat_id)
                        )
                        count += len(matching_moves.mapped('product_id')) * num_actions
                picking.qc_count = count
                picking.qc_checked_count = 0

            if picking.quality_control_point_ids:
                picking.is_quality_check = (picking.qc_count == 0 or picking.qc_count != picking.qc_checked_count)
            else:
                picking.is_quality_check = False

    def action_confirm(self):
        res = super(StockPicking, self).action_confirm()
        all_category = self.env.ref('product.product_category_all', raise_if_not_found=False)
        all_cat_id = all_category.id if all_category else False
        for picking in self:
            quality_points = self.env['quality.control.point'].search(
                [('operation_type_ids', 'in', picking.picking_type_id.id)])
            quality_control_points = []
            move_products = picking.move_ids_without_package.mapped('product_id')
            for point in quality_points:
                if not point.product_category_ids and not point.product_ids:
                    quality_control_points.append(point.id)
                elif any(point.is_matching_product(prod, all_cat_id) for prod in move_products):
                    quality_control_points.append(point.id)

            if quality_control_points:
                picking.quality_control_point_ids = [fields.Command.set(quality_control_points)]
                picking.action_quality_check()
        return res

    def create_quality_checks(self, move, qcp):
        if move:
            move_qty = move.quantity or move.product_uom_qty
            if qcp.control_type == 'quantity':
                qty = (move_qty * qcp.control_quantity) / 100
            else:
                qty = move_qty
        else:
            qty = 0
        quality_check = self.env['quality.check'].create({
            'name': self.name,
            'quality_control_id': qcp.id,
            'quality_team_id': qcp.quality_team_id.id,
            'user_id': qcp.user_id.id,
            'product_id': move.product_id.id if move else False,
            'picking_id': self.id,
            'control_type': qcp.control_type,
            'quantity': qty,
            'uom_id': move.product_uom.id if move else False,
        })
        return quality_check

    def action_quality_check(self):
        if not self.is_quality_check_created:
            all_category = self.env.ref('product.product_category_all', raise_if_not_found=False)
            all_cat_id = all_category.id if all_category else False
            qc_ids = []
            for qcp in self.quality_control_point_ids:
                if qcp.control_type == 'operation':
                    quality_check = self.create_quality_checks(False, qcp)
                    qc_ids.append(quality_check.id)
                elif qcp.control_type in ('product', 'quantity'):
                    for move in self.move_ids_without_package:
                        if qcp.is_matching_product(move.product_id, all_cat_id):
                            move_qty = move.quantity or move.product_uom_qty
                            if move_qty <= 0:
                                raise UserError(
                                    _("You cannot perform a quality check if the quantity is zero. Please set the product quantity first."))
                            quality_check = self.create_quality_checks(move, qcp)
                            qc_ids.append(quality_check.id)
            self.quality_check_ids = [fields.Command.set(qc_ids)]
            self.is_quality_check_created = True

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
        """Failed checks that must block operation validation."""
        self.ensure_one()
        return self.quality_check_ids.filtered(
            lambda qc: qc.quality_check_line_ids.filtered(
                lambda line: line.is_checked and line.status == 'fail')
            and qc.restrict_if_failed)

    def _get_quality_checks_to_route(self):
        """Failed checks routed when restriction is not enabled."""
        self.ensure_one()
        return self.quality_check_ids.filtered(
            lambda qc: qc.quality_check_line_ids.filtered(
                lambda line: line.is_checked and line.status == 'fail')
            and not qc.restrict_if_failed
            and qc.failure_location_id
            and not qc.is_failure_routed)

    def _check_quality_failure_restriction(self):
        """Refuse validation for every failed restricted quality check."""
        for picking in self:
            for check in picking._get_restricted_quality_checks():
                raise UserError(_(
                    "Quality check %(reference)s failed for %(product)s. "
                    "The quality control point %(point)s restricts further "
                    "processing, so this operation cannot be validated.",
                    reference=check.reference,
                    product=check.product_id.display_name or _('the operation'),
                    point=check.quality_control_id.name))

    def _get_failed_move(self, check):
        """Return the picking move carrying the quantity this check failed."""
        self.ensure_one()
        return self._get_failed_moves(check)[:1]

    def _get_failed_moves(self, check):
        """Return pending moves covered by the given quality check.

        Operation checks have no product and therefore cover all pending
        moves; product checks only cover their selected product. Moves
        already sent to the failure location by another check are skipped.
        """
        self.ensure_one()
        moves = self.move_ids_without_package.filtered(
            lambda move: move.state not in ('done', 'cancel'))
        moves -= self.quality_check_ids.mapped('failure_move_id')
        if check.product_id:
            moves = moves.filtered(
                lambda move: move.product_id == check.product_id)
        return moves

    def _route_failed_quantity(self, check):
        """Send the failed quantity of the given check to the failure location.

        The move holding the failed quantity gets the failure location as its
        destination; when only part of the move failed it is split first so
        the sound quantity keeps following the regular flow. Odoo breaks the
        chain to any downstream move on validation, which is what keeps the
        failed quantity out of the next stage.
        """
        self.ensure_one()
        location = check.failure_location_id
        if not location:
            return self.env['stock.move']
        failed_moves = self.env['stock.move']
        failed_quantity = 0.0
        for move in self._get_failed_moves(check).filtered(
                lambda m: m.state != 'draft'):
            rounding = move.product_uom.rounding
            move_qty = move.quantity or move.product_uom_qty
            requested_qty = check.failed_qty if check.product_id else move_qty
            failed_qty = min(requested_qty, move_qty)
            if float_is_zero(failed_qty, precision_rounding=rounding):
                continue
            if float_compare(failed_qty, move_qty,
                             precision_rounding=rounding) >= 0:
                failed_move = move
                failed_move.location_dest_id = location
            else:
                split_qty = move.product_uom._compute_quantity(
                    failed_qty, move.product_id.uom_id)
                split_vals = move._split(split_qty)
                for vals in split_vals:
                    vals['location_dest_id'] = location.id
                move.quantity = move_qty - failed_qty
                failed_move = self.env['stock.move'].create(split_vals)
                failed_move._action_confirm(merge=False)
                failed_move._action_assign()
                failed_move.quantity = failed_qty
                failed_move.picked = True
            failed_move.move_line_ids.location_dest_id = location
            failed_move.move_line_ids.picked = True
            failed_moves |= failed_move
            failed_quantity += failed_qty
        if not failed_moves:
            return failed_moves
        check.write({
            'is_failure_routed': True,
            'failure_move_id': failed_moves[0].id,
        })
        self.message_post(body=_(
            "Quality check %(reference)s failed: %(quantity)s %(uom)s of "
            "%(product)s routed to %(location)s.",
            reference=check.reference,
            quantity=failed_quantity,
            uom=failed_moves[0].product_uom.name,
            product=check.product_id.display_name or ', '.join(
                failed_moves.mapped('product_id.display_name')),
            location=location.display_name,
        ))
        return failed_moves

    def _apply_quality_failure_restriction(self):
        """Route failed quantities when restriction is not enabled."""
        for picking in self:
            for check in picking._get_quality_checks_to_route():
                picking._route_failed_quantity(check)

    def button_validate(self):
        if self.quality_control_point_ids and (not self.quality_check_ids or self.qc_checked_count != self.qc_count):
            raise UserError(_("You need to complete the quality check."))
        self._check_quality_failure_restriction()
        return super().button_validate()

    def _pre_action_done_hook(self):
        """Reroute failed quantities once the transfer is about to be done."""
        res = super()._pre_action_done_hook()
        if res is True:
            self._apply_quality_failure_restriction()
        return res

