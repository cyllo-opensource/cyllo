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
"""Suggested replies from previously solved helpdesk tickets.

Similar solved tickets are found in the database as the current agent: an ORM
search (record rules apply) gives the solved tickets the agent may read, and
PostgreSQL full-text search on their stored ``ai_search_text`` ranks only
those. How each one was solved comes from agents' public replies; internal
notes, bot messages and automatic template emails are never used. The
configured LLM only keeps the real matches and drafts the customer reply.
"""
import json
import logging
import math
import re
from datetime import timedelta

import psycopg2

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import SQL, html2plaintext, plaintext2html
from odoo.tools.misc import format_date

from odoo.addons.cyllo_ai.core.llm_client import LLMClient

from .embedding import vector_literal

_logger = logging.getLogger(__name__)

CANDIDATE_LIMIT = 5
SHOW_LIMIT = 3
POOL_LIMIT = 30
LOOKBACK_DAYS = 730
MAX_TERMS = 16
MIN_SHARED_TERMS = 2
MIN_SHARED_SHARE = 0.2
MIN_SIMILARITY = 0.5
SEMANTIC_WEIGHT = 0.7
KEYWORD_WEIGHT = 0.3
PROBLEM_CHARS = 500
SOLUTION_CHARS = 600
CONVERSATION_LIMIT = 6
CONVERSATION_CHARS = 500
SIGN_OFF_RE = re.compile(
    r'^\s*(best( regards)?|kind regards|regards|warm regards|sincerely|thanks|thank you|'
    r'cheers|yours( truly| sincerely)?)\s*[,.!]?\s*$', re.I)
SIGN_OFF_PLACEHOLDER_RE = re.compile(r'^\s*\[[^\]]{1,40}\]\s*$')
FIX_CHARS = 200
STOPWORDS = {
    'the', 'and', 'for', 'with', 'this', 'that', 'from', 'have', 'has', 'are', 'was',
    'were', 'our', 'your', 'you', 'not', 'but', 'can', 'please', 'since', 'when',
    'what', 'there', 'their', 'they', 'them', 'been', 'will', 'would', 'could', 'should',
    'all', 'any', 'out', 'into', 'about', 'after', 'before', 'also', 'just', 'its',
    'hello', 'dear', 'thanks', 'thank', 'regards', 'team', 'issue', 'problem', 'help',
    'every', 'last', 'week', 'today', 'yesterday', 'now', 'still', 'again', 'only', 'some',
    'very', 'much', 'more', 'how', 'why', 'who', 'which', 'where', 'does', 'did', 'doesn',
    'don', 'cannot', 'get', 'got', 'need', 'want', 'like', 'one', 'two', 'day', 'days',
    'time', 'new', 'show', 'shows', 'showing', 'working', 'work', 'works', 'able',
}

REPLY_PROMPT = """You help a support agent write the next reply on a helpdesk ticket, \
using what fixed similar tickets before. You receive JSON with the current ticket \
(its description and its conversation so far, oldest first) and up to 5 solved \
candidates, each with a short ref (T1, T2, ...) and the replies that solved it.

First understand the current ticket:
- What exactly is this customer's problem, and what details did they give (order or \
invoice numbers, error messages, what they already tried)?
- What has already been said in its conversation? The reply must answer the latest \
customer message and must not repeat steps an agent already gave or the customer \
already tried.

Then use the candidates as knowledge, not as text to copy:
- Keep only candidates that are the same problem; drop ones that only share words.
- From the kept ones, work out the cause and the fix that worked. Never copy their \
wording, greetings, names, numbers or customer-specific details.
- Use only fixes found in the kept candidates. Never invent menu paths, settings, \
prices, dates or promises.

Write the draft as a fresh reply to this customer about their own case:
- In {lang}, addressed to the customer by first name when known, friendly and short.
- Refer to the details they gave, adapt the fix to their situation, and use numbered \
steps only when there are several steps.
- If the earlier fixes may not fully apply, say what to check and ask for the one \
detail that is missing.
- When the fix depends on the customer's contact details, use the ones given in the \
ticket (e.g. confirm the email address on file) instead of asking them to look.
- Plain text without markdown and no subject line. Odoo adds the agent's signature, \
so end with one short closing sentence: no sign-off line such as "Best regards" and \
no placeholders such as [Your Name]. Never mention other customers, other ticket \
numbers or internal notes.
- If no candidate matches, return an empty matches list and an empty draft, and put \
in missing_info what the agent should ask the customer.

For each kept candidate give "why" (one short reason it is the same problem) and \
"fix" (one short line, in your own words, of how it was solved), both for the agent.
confidence is high when a kept candidate is clearly the same problem with a clear \
fix that fits this case, low when the fit or the fix is uncertain, otherwise medium.

Reply with JSON only, no code fences:
{{"matches": [{{"ref": "T1", "why": "...", "fix": "..."}}], "draft": "...", \
"confidence": "high|medium|low", "missing_info": "..."}}"""


class CylloAiReplySuggester(models.AbstractModel):
    _name = 'cyllo.ai.reply.suggester'
    _description = 'Cyllo AI Suggested Reply'

    @api.model
    def get_similar_count(self, ticket_id):
        """Number of similar solved tickets for the button badge (no AI call)."""
        ticket = self._ticket(ticket_id)
        if ticket.stage_id.is_closed:
            return 0
        return min(len(self._candidates(ticket, allow_embed=False)), SHOW_LIMIT)

    @api.model
    def get_suggestions(self, ticket_id):
        """Similar solved tickets, how they were solved and a drafted reply.

        :return: dict with ``ticket``, ``matches`` (each with ``why``, ``fix`` and
                 a ``link``), ``draft``, ``confidence``, ``missing_info``,
                 ``source`` ('ai' or 'rules'), ``notice``, ``log_id`` and
                 ``generated_at``.
        """
        ticket = self._ticket(ticket_id)
        if ticket.stage_id.is_closed:
            raise UserError(_("This ticket is already solved."))
        candidates = self._candidates(ticket)
        result = {
            'ticket': {'id': ticket.id, 'ref': self._ref(ticket), 'name': ticket.name or '',
                       'customer': ticket.customer_id.display_name or ''},
            'matches': [],
            'draft': '',
            'confidence': '',
            'missing_info': '',
            'source': 'rules',
            'notice': '',
            'generated_at': fields.Datetime.to_string(fields.Datetime.now()),
        }
        if not candidates:
            result['notice'] = _("No similar solved ticket was found yet.")
        else:
            drafted, notice = self._ask_ai(ticket, candidates)
            if drafted:
                result.update(drafted)
            else:
                result['matches'] = [self._match(candidate, '', '')
                                     for candidate in candidates[:SHOW_LIMIT]]
                result['notice'] = notice
        log = self.env['cyllo.ai.reply.log'].create({
            'ticket_id': ticket.id,
            'matched_ticket_ids': [(6, 0, [match['id'] for match in result['matches']])],
            'confidence': result['confidence'] or False,
            'source': result['source'],
        })
        result['log_id'] = log.id
        return result

    @api.model
    def action_open_composer(self, ticket_id, draft, log_id=False):
        """Open the email composer on the ticket, pre-filled with the draft and
        addressed to the ticket's customer. Nothing is sent until the agent does."""
        ticket = self._ticket(ticket_id)
        if log_id:
            log = self.env['cyllo.ai.reply.log'].browse(int(log_id)).exists()
            if log and log.ticket_id == ticket:
                log.inserted = True
        return {
            'type': 'ir.actions.act_window',
            'name': _("Reply to %s", ticket.customer_id.display_name or ticket.display_name),
            'res_model': 'mail.compose.message',
            'view_mode': 'form',
            'views': [[False, 'form']],
            'target': 'new',
            'context': {
                'default_model': 'helpdesk.ticket',
                'default_res_ids': [ticket.id],
                'default_composition_mode': 'comment',
                'default_subtype_xmlid': 'mail.mt_comment',
                'default_partner_ids': ticket.customer_id.ids,
                'default_body': plaintext2html(draft or ''),
            },
        }

    # -- matching -------------------------------------------------------------

    def _candidates(self, ticket, limit=CANDIDATE_LIMIT, allow_embed=True):
        """Solved tickets most similar to ``ticket`` that the user may read.

        Uses semantic search when the ticket has (or, with ``allow_embed``,
        can get) an embedding, and keyword search otherwise.

        :return: list of ``{'record', 'score', 'solution'}``, best first.
        """
        terms = self._query_terms(ticket.ai_search_text or '')
        Ticket = self.env['helpdesk.ticket']
        Ticket.flush_model(['ai_search_text', 'ai_embedding_dirty', 'ai_embedding_model'])
        since = fields.Datetime.now() - timedelta(days=LOOKBACK_DAYS)
        query = Ticket._search([
            ('id', '!=', ticket.id),
            ('stage_id.is_closed', '=', True),
            '|', ('closed_date', '>=', since),
            '&', ('closed_date', '=', False), ('write_date', '>=', since),
        ])
        if query.is_empty():
            return []
        vector, model_key = self._ticket_vector(ticket, allow_embed)
        if vector:
            scored = self._semantic_pool(ticket, vector, model_key, terms, query)
        elif terms:
            scored = self._keyword_pool(ticket, terms, query)
        else:
            return []
        candidates = []
        for score, record in scored:
            solution = self._solution(record)
            if not solution:
                continue
            candidates.append({'record': record, 'score': score, 'solution': solution})
            if len(candidates) >= limit:
                break
        return candidates

    def _ticket_vector(self, ticket, allow_embed):
        """Up-to-date embedding of ``ticket`` as pgvector text, made on the
        spot when missing and ``allow_embed`` is set.

        :return: ``(vector, model_key)``; ``vector`` is None when unavailable.
        """
        Embedding = self.env['cyllo.ai.embedding']
        model_key = Embedding._embedding_model()
        if not model_key:
            return None, ''
        self.env.cr.execute(SQL(
            """SELECT ai_embedding::text FROM helpdesk_ticket
                WHERE id = %s AND ai_embedding IS NOT NULL
                  AND NOT coalesce(ai_embedding_dirty, TRUE) AND ai_embedding_model = %s""",
            ticket.id, model_key))
        row = self.env.cr.fetchone()
        if row:
            return row[0], model_key
        if not allow_embed:
            return None, model_key
        try:
            vectors = Embedding._embed([ticket.ai_search_text or ticket.name or ''])
        except UserError as error:
            _logger.warning("[cyllo_ai_helpdesk] ticket embedding failed: %s", error)
            return None, model_key
        ticket._cyllo_ai_set_embeddings(vectors, model_key)
        return vector_literal(vectors[0]), model_key

    def _semantic_pool(self, ticket, vector, model_key, terms, query):
        """Closest solved tickets by meaning (pgvector), scored with keywords
        and boosts; tickets below ``MIN_SIMILARITY`` are left out."""
        rank = SQL(
            "ts_rank(to_tsvector('simple', coalesce(t.ai_search_text, '')), to_tsquery('simple', %s))",
            ' | '.join('%s:*' % term for term in terms)) if terms else SQL("0")
        try:
            with self.env.cr.savepoint():
                self.env.cr.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        except psycopg2.Error:
            _logger.debug("[cyllo_ai_helpdesk] pgvector iterative scan not available")
        self.env.cr.execute(SQL(
            """
            SELECT t.id, 1 - (t.ai_embedding <=> %s::vector) AS similarity, %s AS rank
              FROM helpdesk_ticket t
             WHERE t.id IN %s
               AND t.ai_embedding IS NOT NULL
               AND t.ai_embedding_model = %s
          ORDER BY t.ai_embedding <=> %s::vector
             LIMIT %s
            """,
            vector, rank, query.subselect(), model_key, vector, POOL_LIMIT,
        ))
        rows = [row for row in self.env.cr.fetchall() if row[1] >= MIN_SIMILARITY]
        if not rows:
            return []
        best_rank = max(row[2] for row in rows) or 1.0
        records = self.env['helpdesk.ticket'].browse([row[0] for row in rows])
        scores = {row[0]: SEMANTIC_WEIGHT * row[1] + KEYWORD_WEIGHT * (row[2] / best_rank)
                  for row in rows}
        return sorted(((self._score(ticket, record, scores[record.id]), record)
                       for record in records), key=lambda item: item[0], reverse=True)

    def _keyword_pool(self, ticket, terms, query):
        """Solved tickets ranked by full-text search, used when no embedding
        is available; weak matches sharing too few keywords are left out."""
        self.env.cr.execute(SQL(
            """
            SELECT t.id,
                   ts_rank(to_tsvector('simple', coalesce(t.ai_search_text, '')), q.query) AS rank
              FROM helpdesk_ticket t,
                   to_tsquery('simple', %s) AS q(query)
             WHERE t.id IN %s
               AND to_tsvector('simple', coalesce(t.ai_search_text, '')) @@ q.query
          ORDER BY rank DESC, t.id DESC
             LIMIT %s
            """,
            ' | '.join('%s:*' % term for term in terms), query.subselect(), POOL_LIMIT,
        ))
        ranks = dict(self.env.cr.fetchall())
        if not ranks:
            return []
        best = max(ranks.values()) or 1.0
        needed = max(MIN_SHARED_TERMS, math.ceil(len(terms) * MIN_SHARED_SHARE))
        pool = self.env['helpdesk.ticket'].browse(list(ranks)).filtered(
            lambda record: self._shared_terms(terms, record.ai_search_text) >= needed)
        return sorted(((self._score(ticket, record, ranks[record.id] / best), record)
                       for record in pool),
                      key=lambda item: item[0], reverse=True)

    def _score(self, ticket, candidate, text_score):
        """Text rank plus boosts for category, tags, rating, customer and recency."""
        score = text_score
        if ticket.category_id and candidate.category_id == ticket.category_id:
            score += 0.3
        score += 0.1 * min(len(ticket.tag_ids & candidate.tag_ids), 3)
        rating = candidate.rating_last_value or 0
        if rating >= 4:
            score += 0.15
        elif 0 < rating <= 2:
            score -= 0.15
        customer = ticket.customer_id.commercial_partner_id
        if customer and candidate.customer_id.commercial_partner_id == customer:
            score += 0.05
        closed = candidate.closed_date or candidate.write_date
        if closed:
            age = (fields.Datetime.now() - closed).days
            score += 0.1 * max(0.0, 1 - age / LOOKBACK_DAYS)
        return score

    def _solution(self, ticket):
        """Plain text of the last public replies written by agents on ``ticket``,
        leaving out internal notes, bot messages and template emails."""
        comment = self.env.ref('mail.mt_comment', raise_if_not_found=False)
        bot = self.env.ref('base.partner_root', raise_if_not_found=False)
        domain = [
            ('model', '=', 'helpdesk.ticket'),
            ('res_id', '=', ticket.id),
            ('message_type', 'in', ('email', 'comment')),
            ('author_id.user_ids.share', '=', False),
            ('email_add_signature', '=', True),
        ]
        if comment:
            domain.append(('subtype_id', '=', comment.id))
        if bot:
            domain.append(('author_id', '!=', bot.id))
        if ticket.closed_date:
            domain.append(('date', '<=', ticket.closed_date))
        messages = self.env['mail.message'].search(domain, order='date desc, id desc', limit=2)
        text = ' '.join(self._plain(message.body) for message in reversed(messages))
        return text[:SOLUTION_CHARS]

    def _conversation(self, ticket):
        """Latest public messages on ``ticket``, oldest first, each marked as
        from the customer or an agent; internal notes, bot messages and
        template emails are left out."""
        comment = self.env.ref('mail.mt_comment', raise_if_not_found=False)
        bot = self.env.ref('base.partner_root', raise_if_not_found=False)
        domain = [
            ('model', '=', 'helpdesk.ticket'),
            ('res_id', '=', ticket.id),
            ('message_type', 'in', ('email', 'comment')),
            ('email_add_signature', '=', True),
        ]
        if comment:
            domain.append(('subtype_id', '=', comment.id))
        if bot:
            domain.append(('author_id', '!=', bot.id))
        messages = self.env['mail.message'].search(
            domain, order='date desc, id desc', limit=CONVERSATION_LIMIT)
        conversation = []
        for message in reversed(messages):
            text = self._plain(message.body)
            if not text:
                continue
            internal = any(not user.share for user in message.author_id.user_ids)
            conversation.append({
                'from': 'agent' if internal else 'customer',
                'text': text[:CONVERSATION_CHARS],
            })
        return conversation

    @staticmethod
    def _first_name(partner):
        """First name of a contact, or '' for a company or no contact."""
        if not partner or partner.is_company or not partner.name:
            return ''
        return partner.name.split()[0]

    @staticmethod
    def _shared_terms(terms, text):
        """How many query terms (as prefixes) appear in ``text``."""
        words = set(re.findall(r'[^\W_]{3,}', (text or '').lower()))
        return sum(1 for term in terms if any(word.startswith(term) for word in words))

    @staticmethod
    def _query_terms(text):
        """Distinct keywords of a ticket, limited to letters and digits so they
        are always valid in a tsquery."""
        terms = []
        for word in re.findall(r'[^\W_]{3,}', (text or '').lower()):
            if word not in STOPWORDS and word not in terms:
                terms.append(word)
            if len(terms) >= MAX_TERMS:
                break
        return terms

    # -- drafting -------------------------------------------------------------

    def _ask_ai(self, ticket, candidates):
        """Let the LLM keep the real matches and draft the reply.

        :return: ``(result, notice)``; ``result`` is None when the AI is not
                 configured or failed, and ``notice`` then says why.
        """
        client = LLMClient(self.env)
        if not client.is_configured():
            return None, _("Cyllo AI is not configured, so no reply was drafted.")
        refs = {'T%d' % index: candidate for index, candidate in enumerate(candidates, 1)}
        payload = {
            'ticket': {
                'subject': ticket.name or '',
                'customer_first_name': self._first_name(ticket.customer_id),
                'customer_email': ticket.email or ticket.customer_id.email or '',
                'description': self._problem(ticket),
                'category': ticket.category_id.name or '',
                'tags': ticket.tag_ids.mapped('name'),
                'conversation': self._conversation(ticket),
            },
            'candidates': [{
                'ref': ref,
                'subject': candidate['record'].name or '',
                'problem': self._problem(candidate['record']),
                'solution': candidate['solution'],
                'rating': round(candidate['record'].rating_last_value or 0),
            } for ref, candidate in refs.items()],
        }
        try:
            raw = client.complete([
                {'role': 'system', 'content': REPLY_PROMPT.format(lang=self._language(ticket))},
                {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)},
            ])
            data = self._parse_json(raw)
        except Exception as e:
            _logger.warning("[cyllo_ai_helpdesk] suggested reply failed: %s", e)
            return None, _("The AI draft could not be generated, so only the similar "
                           "tickets are shown.")
        matches = []
        for item in data.get('matches') or []:
            candidate = refs.get(str(item.get('ref', '')).strip()) if isinstance(item, dict) else None
            if candidate and all(match['id'] != candidate['record'].id for match in matches):
                matches.append(self._match(candidate, str(item.get('why') or '').strip(),
                                           str(item.get('fix') or '').strip()))
            if len(matches) >= SHOW_LIMIT:
                break
        confidence = data.get('confidence')
        if confidence not in ('high', 'medium', 'low'):
            confidence = 'medium'
        return {
            'matches': matches,
            'draft': self._clean_draft(data.get('draft')) if matches else '',
            'confidence': confidence if matches else 'low',
            'missing_info': str(data.get('missing_info') or '').strip(),
            'source': 'ai',
        }, ''

    def _match(self, candidate, why, fix):
        """Card data for one matched ticket, with its link."""
        record = candidate['record']
        closed = record.closed_date or record.write_date
        return {
            'id': record.id,
            'ref': self._ref(record),
            'name': record.name or '',
            'customer': record.customer_id.display_name or '',
            'closed': format_date(self.env, fields.Datetime.context_timestamp(self, closed).date())
            if closed else '',
            'rating': round(record.rating_last_value or 0),
            'why': why,
            'fix': fix or self._first_sentence(candidate['solution']),
            'link': {'res_model': 'helpdesk.ticket', 'res_id': record.id},
        }

    # -- helpers --------------------------------------------------------------

    def _ticket(self, ticket_id):
        """The ticket, after checking the user may use Cyllo AI and read it."""
        if not self.env.user.has_group('cyllo_ai.group_cyllo_ai_user'):
            raise AccessError(_("Suggested replies are only available to Cyllo AI users."))
        ticket = self.env['helpdesk.ticket'].browse(int(ticket_id)).exists()
        if not ticket:
            raise UserError(_("This ticket no longer exists."))
        ticket.check_access_rights('read')
        ticket.check_access_rule('read')
        return ticket

    def _language(self, ticket):
        """Name of the customer's language, falling back to the agent's."""
        code = ticket.customer_id.lang or self.env.lang or 'en_US'
        lang = self.env['res.lang']._lang_get(code)
        return lang.name if lang else 'English'

    def _problem(self, ticket):
        """Plain-text description of a ticket, shortened."""
        return self._plain(ticket.description)[:PROBLEM_CHARS]

    @staticmethod
    def _ref(ticket):
        """Ticket reference shown to the agent."""
        if ticket.ticket and ticket.ticket != _('New'):
            return ticket.ticket
        return '#%s' % ticket.id

    @staticmethod
    def _plain(html):
        """Plain text of an HTML body on one line."""
        return re.sub(r'\s+', ' ', html2plaintext(html or '')).strip() if html else ''

    @staticmethod
    def _clean_draft(draft):
        """Drop placeholder lines and a trailing sign-off from the AI draft, since
        Odoo adds the agent's own signature when the reply is sent."""
        lines = [line.rstrip() for line in str(draft or '').strip().splitlines()]
        lines = [line for line in lines if not SIGN_OFF_PLACEHOLDER_RE.match(line)]
        while lines and (not lines[-1].strip() or SIGN_OFF_RE.match(lines[-1])):
            lines.pop()
        return '\n'.join(lines).strip()

    @staticmethod
    def _first_sentence(text):
        """First sentence of ``text``, shortened, used when no AI summary exists."""
        sentence = re.split(r'(?<=[.!?])\s', text or '', maxsplit=1)[0]
        return sentence[:FIX_CHARS] + ('…' if len(sentence) > FIX_CHARS else '')

    @staticmethod
    def _parse_json(raw):
        """Parse the model's JSON reply, tolerating code fences or extra prose."""
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', (raw or '').strip())
        match = re.search(r'\{.*\}', text, re.S)
        data = json.loads(match.group(0) if match else text)
        if not isinstance(data, dict):
            raise ValueError("suggested reply is not a JSON object")
        return data
