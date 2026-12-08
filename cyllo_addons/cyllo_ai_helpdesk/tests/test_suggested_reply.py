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
"""Tests for suggested replies from previously solved helpdesk tickets."""
import json
import re
from datetime import timedelta
from unittest.mock import MagicMock, patch

import requests

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase, new_test_user

from odoo.addons.cyllo_ai_helpdesk.hooks import ensure_pgvector
from odoo.addons.cyllo_ai_helpdesk.models.embedding import EMBEDDING_DIMENSIONS

LLM_PATH = 'odoo.addons.cyllo_ai_helpdesk.models.reply_suggester.LLMClient'
REQUESTS_POST = 'odoo.addons.cyllo_ai_helpdesk.models.embedding.requests.post'
AGENT_GROUPS = 'base.group_user,base.group_multi_company,cyllo_helpdesk.cyllo_helpdesk_user'
FAKE_MODEL = 'test:fake:%s' % EMBEDDING_DIMENSIONS
TOPICS = [
    {'gst', 'gstin', 'invoice', 'pdf', 'tax'},
    {'printer', 'print', 'printing', 'jams'},
    {'login', 'security', 'code', 'two', 'factor', 'authentication', '2fa'},
]


def fake_embed(texts):
    """Stand-in embeddings: one dimension per topic, so texts about the same
    topic are close even without shared words."""
    vectors = []
    for text in texts:
        vector = [0.0] * EMBEDDING_DIMENSIONS
        words = set(re.findall(r'\w+', (text or '').lower()))
        for index, topic in enumerate(TOPICS):
            vector[index] = float(len(words & topic))
        if not any(vector):
            vector[100 + sum(map(ord, text or '')) % 600] = 1.0
        vectors.append(vector)
    return vectors


@tagged('post_install', '-at_install')
class TestSuggestedReply(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['cyllo.ai.config'].search([]).write({'is_active': False})
        cls.Suggester = cls.env['cyllo.ai.reply.suggester']
        cls.company = cls.env.company
        cls.agent = new_test_user(cls.env, login='sr_agent', groups=AGENT_GROUPS)
        cls.customer = cls.env['res.partner'].create({'name': 'Malabar Traders', 'email': 'm@t.test'})
        cls.other_customer = cls.env['res.partner'].create({'name': 'Kerala Agencies'})
        cls.team = cls.env['helpdesk.team'].create({'name': 'AI Support'})
        cls.closed = cls.env['helpdesk.stage'].create({'name': 'AI Solved', 'is_closed': True})
        cls.open = cls.env['helpdesk.stage'].create({'name': 'AI Open', 'is_closed': False})

        cls.solved = cls._ticket('Wrong GSTIN on printed invoice',
                                 'Invoice PDF shows our old GST number after re-registration.',
                                 cls.other_customer,
                                 reply='Update the GSTIN under Settings > Companies, then '
                                       'regenerate the invoice PDF.',
                                 note='SECRET internal note about this customer')
        cls.unrelated = cls._ticket('Printer jams on delivery slip',
                                    'The warehouse printer jams every morning.',
                                    cls.other_customer, reply='Replaced the printer roller.')
        cls.no_reply = cls._ticket('GST number wrong on invoice PDF',
                                   'Our invoice PDF prints a wrong GST number.', cls.other_customer)
        cls.still_open = cls._ticket('Invoice PDF GST number wrong',
                                     'GST number on invoice PDF is wrong.', cls.other_customer,
                                     reply='Looking into it.', solved=False)
        cls.new = cls._ticket('Our invoice PDF shows the wrong GST number',
                              'Since last week every invoice PDF prints our old GSTIN.',
                              cls.customer, solved=False)

    @classmethod
    def _ticket(cls, name, description, customer, reply=None, note=None, solved=True,
                company=None):
        Ticket = cls.env['helpdesk.ticket']
        if company:
            Ticket = Ticket.with_context(allowed_company_ids=[company.id, cls.company.id])
        ticket = Ticket.create({
            'name': name,
            'description': '<p>%s</p>' % description,
            'customer_id': customer.id,
            'team_id': cls.team.id,
            'stage_id': cls.open.id,
            'company_id': (company or cls.company).id,
        })
        if reply:
            ticket.message_post(body=reply, author_id=cls.agent.partner_id.id,
                                message_type='comment', subtype_xmlid='mail.mt_comment')
        if note:
            ticket.message_post(body=note, author_id=cls.agent.partner_id.id,
                                message_type='comment', subtype_xmlid='mail.mt_note')
        if solved:
            ticket.write({'stage_id': cls.closed.id,
                          'closed_date': fields.Datetime.now() + timedelta(seconds=5)})
        return ticket

    def _as_agent(self):
        return self.Suggester.with_user(self.agent)

    def test_finds_the_solved_ticket_and_skips_the_rest(self):
        candidates = self._as_agent()._candidates(self.new)
        found = [c['record'] for c in candidates]
        self.assertEqual(found[0], self.solved)
        self.assertNotIn(self.unrelated, found)
        self.assertNotIn(self.no_reply, found)
        self.assertNotIn(self.still_open, found)
        self.assertIn('Settings > Companies', candidates[0]['solution'])
        self.assertNotIn('SECRET', candidates[0]['solution'])
        self.assertEqual(self._as_agent().get_similar_count(self.new.id), 1)

    def test_rules_fallback_lists_matches_without_draft(self):
        result = self._as_agent().get_suggestions(self.new.id)
        self.assertEqual(result['source'], 'rules')
        self.assertEqual(result['draft'], '')
        self.assertTrue(result['notice'])
        self.assertEqual([m['id'] for m in result['matches']], [self.solved.id])
        self.assertEqual(result['matches'][0]['link'],
                         {'res_model': 'helpdesk.ticket', 'res_id': self.solved.id})
        log = self.env['cyllo.ai.reply.log'].browse(result['log_id'])
        self.assertEqual(log.user_id, self.agent)
        self.assertEqual(log.ticket_id, self.new)
        self.assertEqual(log.matched_ticket_ids, self.solved)

    def test_ai_draft_maps_refs_and_ignores_made_up_ones(self):
        reply = json.dumps({
            'matches': [{'ref': 'T1', 'why': 'Same old GSTIN problem', 'fix': 'Update GSTIN'},
                        {'ref': 'T9', 'why': 'invented', 'fix': 'invented'}],
            'draft': 'Hello,\n1. Open Settings > Companies.\n2. Update the GSTIN.',
            'confidence': 'high', 'missing_info': '',
        })
        with patch(LLM_PATH) as client:
            client.return_value.is_configured.return_value = True
            client.return_value.complete.return_value = '```json\n%s\n```' % reply
            result = self._as_agent().get_suggestions(self.new.id)
            sent = client.return_value.complete.call_args[0][0][1]['content']
        self.assertEqual(result['source'], 'ai')
        self.assertEqual(result['confidence'], 'high')
        self.assertEqual([m['id'] for m in result['matches']], [self.solved.id])
        self.assertEqual(result['matches'][0]['why'], 'Same old GSTIN problem')
        self.assertIn('Update the GSTIN', result['draft'])
        payload = json.loads(sent)
        self.assertEqual(payload['candidates'][0]['ref'], 'T1')
        self.assertNotIn('SECRET', sent)

    def test_ai_sees_the_current_conversation(self):
        contact = self.env['res.partner'].create({'name': 'Dominic Nelson', 'email': 'd@n.test'})
        ticket = self._ticket('Invoice PDF shows the wrong GST number',
                              'The GSTIN on invoice INV-0412 is our old one.', contact, solved=False)
        ticket.message_post(body='I already updated the GSTIN yesterday, still wrong.',
                            author_id=contact.id, message_type='email',
                            subtype_xmlid='mail.mt_comment')
        ticket.message_post(body='Thanks, checking the company settings now.',
                            author_id=self.agent.partner_id.id, message_type='comment',
                            subtype_xmlid='mail.mt_comment')
        ticket.message_post(body='SECRET internal note', author_id=self.agent.partner_id.id,
                            message_type='comment', subtype_xmlid='mail.mt_note')
        with patch(LLM_PATH) as client:
            client.return_value.is_configured.return_value = True
            client.return_value.complete.return_value = json.dumps(
                {'matches': [{'ref': 'T1', 'why': 'x', 'fix': 'y'}], 'draft': 'Hi Dominic',
                 'confidence': 'medium', 'missing_info': ''})
            self._as_agent().get_suggestions(ticket.id)
            messages = client.return_value.complete.call_args[0][0]
        payload = json.loads(messages[1]['content'])['ticket']
        self.assertEqual(payload['customer_first_name'], 'Dominic')
        self.assertEqual([m['from'] for m in payload['conversation']], ['customer', 'agent'])
        self.assertIn('already updated the GSTIN', payload['conversation'][0]['text'])
        self.assertNotIn('SECRET', messages[1]['content'])
        self.assertIn('Never copy their', messages[0]['content'])

    def test_ai_failure_still_shows_matches(self):
        with patch(LLM_PATH) as client:
            client.return_value.is_configured.return_value = True
            client.return_value.complete.side_effect = UserError('provider down')
            result = self._as_agent().get_suggestions(self.new.id)
        self.assertEqual(result['source'], 'rules')
        self.assertTrue(result['notice'])
        self.assertEqual([m['id'] for m in result['matches']], [self.solved.id])

    def test_other_company_tickets_are_not_matched(self):
        other = self.env['res.company'].create({'name': 'Other Co'})
        self.env.user.company_ids |= other
        self.env['ir.sequence'].create({'name': 'Other Co tickets', 'code': 'helpdesk.ticket',
                                        'prefix': 'OT', 'company_id': other.id})
        hidden = self._ticket('Wrong GSTIN on invoice PDF', 'Invoice PDF prints old GST number.',
                              self.other_customer, reply='Update the GSTIN and regenerate.',
                              company=other)
        branch = self.env['res.company'].create({'name': 'Branch Co'})
        multi_agent = new_test_user(self.env, login='sr_multi_agent', groups=AGENT_GROUPS,
                                    company_id=self.company.id,
                                    company_ids=[(6, 0, [self.company.id, branch.id])])
        self.assertTrue(multi_agent.has_group('base.group_multi_company'))
        agent_found = [c['record'] for c in
                       self.Suggester.with_user(multi_agent)._candidates(self.new)]
        self.assertNotIn(hidden, agent_found)
        self.assertIn(self.solved, agent_found)

    def test_solved_tickets_get_no_suggestion(self):
        self.assertTrue(self.solved.ai_stage_closed)
        self.assertFalse(self.new.ai_stage_closed)
        self.assertEqual(self._as_agent().get_similar_count(self.solved.id), 0)
        with self.assertRaises(UserError):
            self._as_agent().get_suggestions(self.solved.id)

    def test_messages_follow_the_user_language(self):
        self.env['res.lang']._activate_lang('fr_FR')
        with self.assertRaisesRegex(UserError, 'Ce ticket est déjà résolu'):
            self._as_agent().with_context(lang='fr_FR').get_suggestions(self.solved.id)

    def test_portal_users_are_refused(self):
        portal = new_test_user(self.env, login='sr_portal', groups='base.group_portal')
        with self.assertRaises(AccessError):
            self.Suggester.with_user(portal).get_suggestions(self.new.id)

    def test_composer_is_prefilled_for_the_customer(self):
        result = self._as_agent().get_suggestions(self.new.id)
        action = self._as_agent().action_open_composer(self.new.id, 'Line one\nLine two',
                                                       result['log_id'])
        context = action['context']
        self.assertEqual(action['res_model'], 'mail.compose.message')
        self.assertEqual(context['default_res_ids'], [self.new.id])
        self.assertEqual(context['default_partner_ids'], [self.customer.id])
        self.assertEqual(context['default_subtype_xmlid'], 'mail.mt_comment')
        self.assertIn('Line one', context['default_body'])
        self.assertTrue(self.env['cyllo.ai.reply.log'].browse(result['log_id']).inserted)

    def _fake_embeddings(self):
        Embedding = type(self.env['cyllo.ai.embedding'])
        return (patch.object(Embedding, '_embedding_model', return_value=FAKE_MODEL),
                patch.object(Embedding, '_embed', side_effect=fake_embed))

    def test_cron_embeds_tickets_and_tracks_changes(self):
        model_patch, embed_patch = self._fake_embeddings()
        with model_patch, embed_patch:
            self.env['helpdesk.ticket']._cron_cyllo_ai_embed()
        self.assertFalse(self.solved.ai_embedding_dirty)
        self.assertEqual(self.solved.ai_embedding_model, FAKE_MODEL)
        self.env.cr.execute("SELECT ai_embedding IS NOT NULL FROM helpdesk_ticket WHERE id = %s",
                            [self.solved.id])
        self.assertTrue(self.env.cr.fetchone()[0])
        self.solved.name = 'Wrong GSTIN printed on invoice PDF'
        self.assertTrue(self.solved.ai_embedding_dirty)

    def test_semantic_search_matches_meaning_without_shared_words(self):
        auth = self._ticket('Two-factor authentication rejected', 'Authenticator app not accepted.',
                            self.other_customer, reply='Resynced the authenticator time.')
        new = self._ticket('Login security code refused', 'Cannot sign in.', self.customer,
                           solved=False)
        self.assertFalse(set(self.Suggester._query_terms(new.ai_search_text))
                         & set(self.Suggester._query_terms(auth.ai_search_text)))
        model_patch, embed_patch = self._fake_embeddings()
        with model_patch, embed_patch:
            self.env['helpdesk.ticket']._cron_cyllo_ai_embed()
            found = [c['record'] for c in self._as_agent()._candidates(new)]
        self.assertEqual(found, [auth])

    def test_semantic_search_keeps_unrelated_tickets_out(self):
        model_patch, embed_patch = self._fake_embeddings()
        with model_patch, embed_patch:
            self.env['helpdesk.ticket']._cron_cyllo_ai_embed()
            found = [c['record'] for c in self._as_agent()._candidates(self.new)]
        self.assertEqual(found, [self.solved])

    def test_badge_never_calls_the_embedding_api(self):
        model_patch, embed_patch = self._fake_embeddings()
        with model_patch, embed_patch as embed:
            self._as_agent().get_similar_count(self.new.id)
            embed.assert_not_called()

    def _embedding_config(self, api_key='sk-secret-test-key'):
        """An active OpenRouter configuration for the embedding calls."""
        return self.env['cyllo.ai.config'].create({
            'name': 'Embedding test', 'provider': 'OpenRouter', 'api_key': api_key,
            'openrouter_model': 'openai/gpt-4o', 'is_active': True,
        })

    def _response(self, status, payload=None, text=''):
        """A fake HTTP response for ``requests.post``."""
        response = MagicMock(status_code=status, text=text)
        response.json.return_value = payload or {}
        return response

    def test_embedding_needs_a_configured_provider(self):
        Embedding = self.env['cyllo.ai.embedding']
        self.assertEqual(Embedding._embedding_model(), '')
        with self.assertRaisesRegex(UserError, 'no embedding model'):
            Embedding._embed(['printer jams'])

    def test_embedding_service_unreachable_is_reported(self):
        self._embedding_config()
        with patch(REQUESTS_POST, side_effect=requests.exceptions.ConnectionError('timed out')):
            with self.assertRaisesRegex(UserError, 'could not be reached'):
                self.env['cyllo.ai.embedding']._embed(['printer jams'])

    def test_embedding_service_refusal_is_reported_without_the_key(self):
        self._embedding_config()
        with patch(REQUESTS_POST, return_value=self._response(401, text='invalid api key')):
            with self.assertRaises(UserError) as caught:
                self.env['cyllo.ai.embedding']._embed(['printer jams'])
        message = str(caught.exception)
        self.assertIn('HTTP 401', message)
        self.assertIn('invalid api key', message)
        self.assertNotIn('sk-secret-test-key', message)

    def test_embedding_with_a_wrong_vector_size_is_refused(self):
        self._embedding_config()
        payload = {'data': [{'index': 0, 'embedding': [0.1] * 10}]}
        with patch(REQUESTS_POST, return_value=self._response(200, payload)):
            with self.assertRaisesRegex(UserError, 'unexpected vector size'):
                self.env['cyllo.ai.embedding']._embed(['printer jams'])

    def test_missing_pgvector_stops_with_clear_steps(self):
        class NoVectorCursor:
            def execute(self, query, params=None):
                pass

            def fetchone(self):
                return None

        with self.assertRaises(UserError) as error:
            ensure_pgvector(NoVectorCursor())
        self.assertIn('CREATE EXTENSION vector', str(error.exception))
        ensure_pgvector(self.env.cr)

    def test_draft_sign_off_and_placeholders_are_removed(self):
        draft = "Hi Angela,\n\n1. Check spam.\n\nLet me know if that helps!\n\nBest regards,\n[Your Name]\n"
        self.assertEqual(self.Suggester._clean_draft(draft),
                         "Hi Angela,\n\n1. Check spam.\n\nLet me know if that helps!")

    def test_query_terms_are_safe_for_tsquery(self):
        terms = self.Suggester._query_terms("GST's number: 'wrong' | & ! (PDF) — <b>old</b>")
        self.assertTrue(terms)
        for term in terms:
            self.assertRegex(term, r'^\w+$')
            self.assertNotIn('_', term)
