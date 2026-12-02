# -*- coding: utf-8 -*-
from odoo import models, fields, api

class CylloStudioApprovalRule(models.Model):
    _name = 'cyllo.studio.approval.rule'
    _description = 'Studio Object Button Approval Rule'

    model_id = fields.Many2one('ir.model', string='Model', required=True, ondelete='cascade')
    method = fields.Char(string='Method', required=True)
    approver_group_ids = fields.Many2many('res.groups', string='Approver Groups')
    approver_user_ids = fields.Many2many('res.users', string='Approver Users')
    domain = fields.Char(string='Domain', default='[]')
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    _sql_constraints = [
        ('model_method_active_uniq', 'unique(model_id, method, active)',
         'An active approval rule already exists for this method on this model.')
    ]
