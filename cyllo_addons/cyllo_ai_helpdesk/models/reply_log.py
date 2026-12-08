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


class CylloAiReplyLog(models.Model):
    _name = 'cyllo.ai.reply.log'
    _description = 'Cyllo AI Suggested Reply Log'
    _order = 'create_date desc'
    _rec_name = 'ticket_id'

    ticket_id = fields.Many2one('helpdesk.ticket', string='Ticket', required=True,
                                ondelete='cascade', index=True, readonly=True)
    user_id = fields.Many2one('res.users', string='Agent', required=True, readonly=True,
                              default=lambda self: self.env.user)
    matched_ticket_ids = fields.Many2many('helpdesk.ticket', 'cyllo_ai_reply_log_match_rel',
                                          'log_id', 'ticket_id', string='Matched Tickets',
                                          readonly=True)
    confidence = fields.Selection([('high', 'High'), ('medium', 'Medium'), ('low', 'Low')],
                                  readonly=True)
    source = fields.Selection([('ai', 'AI'), ('rules', 'Rules')], readonly=True)
    inserted = fields.Boolean(string='Inserted into Reply', readonly=True,
                              help='The agent opened the reply composer with this draft.')
