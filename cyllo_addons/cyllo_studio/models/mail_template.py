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
from odoo import models, fields

class MailTemplate(models.Model):
    _inherit = 'mail.template'

    cyllo_workflow_count = fields.Integer(compute='_compute_cyllo_workflow_count', string='Used In Workflow')
    email_thumbnail = fields.Image(max_width=1024, max_height=1024, attachment=True)

    def _compute_cyllo_workflow_count(self):
        for template in self:
            count = 0
            if 'node.struct' in self.env:
                self.env.cr.execute("SELECT count(*) FROM node_struct WHERE mail_template->>'id' = %s", (str(template.id),))
                res = self.env.cr.fetchone()
                if res:
                    count = res[0]
            template.cyllo_workflow_count = count

    def get_custom_email_page(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.client',
            'tag': 'edit_email_template',
            'params': {
                'template_id': self.id,
                'res_model_id': self.model_id.id,
            }
        }

    def action_duplicate_studio(self):
        self.ensure_one()
        new_template = self.copy()
        return {
            'type': 'ir.actions.client',
            'tag': 'edit_email_template',
            'params': {
                'template_id': new_template.id,
                'res_model_id': new_template.model_id.id,
            }
        }

    def action_preview_studio(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.client',
            'tag': 'cyllo_email_template_preview',
            'params': {'template_id': self.id, 'template_name': self.name},
        }
