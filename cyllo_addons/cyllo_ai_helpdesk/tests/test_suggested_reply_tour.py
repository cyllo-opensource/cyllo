"""Browser test: a suggested reply is inserted, sent and shown in the chatter."""
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install')
class TestSuggestedReplyTour(HttpCase):

    def test_insert_and_send_suggested_reply(self):
        self.env['cyllo.ai.config'].search([]).write({'is_active': False})
        self.env.ref('base.user_admin').write({
            'groups_id': [(4, self.env.ref('cyllo_ai.group_cyllo_ai_user').id)],
        })
        customer = self.env['res.partner'].create({'name': 'Tour Customer', 'email': 'tour@customer.test'})
        stage = self.env['helpdesk.stage'].create({'name': 'Tour Open', 'is_closed': False})
        team = self.env['helpdesk.team'].create({'name': 'Tour Support'})
        ticket = self.env['helpdesk.ticket'].create({
            'name': 'Login page blank after update',
            'description': '<p>The login page is blank since the last update.</p>',
            'customer_id': customer.id,
            'team_id': team.id,
            'stage_id': stage.id,
        })
        self.start_tour('/web#id=%s&model=helpdesk.ticket&view_type=form' % ticket.id,
                        'cyllo_ai_helpdesk_suggested_reply', login='admin')
        sent = ticket.message_ids.filtered(
            lambda message: 'We are checking on the issue' in (message.body or ''))
        self.assertTrue(sent, "The reply was not posted on the ticket")
        self.assertIn(customer, sent.partner_ids)
