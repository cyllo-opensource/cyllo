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
import logging

from odoo import _, api, models

_logger = logging.getLogger(__name__)


class MailThread(models.AbstractModel):
    _inherit = 'mail.thread'

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        attachment_id = self.env.context.get('digitized_attachment_id')
        if attachment_id:
            try:
                attachment = self.env['ir.attachment'].sudo().browse(int(attachment_id)).exists()
                if attachment and not attachment.res_id:
                    for record in records:
                        attachment.sudo().write({
                            'res_model': record._name,
                            'res_id': record.id,
                        })
                        if hasattr(record, 'message_post'):
                            record.message_post(
                                body=_("Digitized source document: %s") % attachment.name,
                                attachment_ids=[attachment.id],
                            )
            except Exception as e:
                _logger.warning("[cyllo_digitization] Failed to link digitized attachment on create: %s", e)
        return records
