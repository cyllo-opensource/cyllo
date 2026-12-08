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
import base64

from odoo import _, fields, models
from odoo.exceptions import UserError


class CylloDigitizeEmailTest(models.TransientModel):
    _name = 'cyllo.digitize.email.test'
    _description = 'Test Email Digitization Wizard'

    digitize_id = fields.Many2one(
        'cyllo.digitize',
        string="Digitization Configuration",
        required=True,
        ondelete='cascade',
    )
    email_from = fields.Char(
        string="Sender Email",
        default="customer@example.com",
        required=True,
        help="Simulated sender email address (used for auto-matching customer/partner).",
    )
    subject = fields.Char(
        string="Subject",
        default=lambda self: _("Document for Digitization"),
        required=True,
    )
    body = fields.Html(
        string="Email Body",
        help="Simulated body of the email message. Text and structured data will be extracted.",
    )
    attachment_ids = fields.Many2many(
        'ir.attachment',
        string="Attachments (PDF, Excel, Images)",
        help="Upload PDF documents, Excel spreadsheets (.xlsx, .xls), CSVs, or Images to simulate email attachments.",
    )

    def action_test_digitize(self):
        self.ensure_one()
        config = self.digitize_id
        if not config:
            raise UserError(_("No digitization configuration selected."))

        attachments = []
        for att in self.attachment_ids:
            if att.datas:
                attachments.append((att.name, base64.b64decode(att.datas)))

        msg_dict = {
            'subject': self.subject,
            'email_from': self.email_from,
            'from': self.email_from,
            'body': self.body or '',
            'attachments': attachments,
            'attachment_ids': self.attachment_ids.ids,
        }

        created_record = config._process_incoming_email_digitization(msg_dict)
        if created_record and hasattr(created_record, 'id'):
            return {
                'name': _("Digitized Record: %s") % (created_record.display_name or config.model_name),
                'type': 'ir.actions.act_window',
                'res_model': config.model_name,
                'res_id': created_record.id,
                'view_mode': 'form',
                'target': 'current',
            }
        else:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _("Email Digitization Processed"),
                    'message': _("Email simulation processed. Check Chatter logs on '%s' for detailed status.", config.name),
                    'type': 'warning',
                    'sticky': False,
                }
            }
