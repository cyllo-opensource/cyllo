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
import re

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL, html2plaintext

from ..hooks import ensure_pgvector
from .embedding import EMBEDDING_DIMENSIONS, vector_literal

_logger = logging.getLogger(__name__)

SEARCH_TEXT_CHARS = 4000
EMBED_BATCH_LIMIT = 1000


class HelpdeskTicket(models.Model):
    _inherit = 'helpdesk.ticket'

    ai_search_text = fields.Text(
        string='AI Search Text', compute='_compute_ai_search_text', store=True, copy=False,
        help='Plain text of the subject and description, used to find similar solved tickets.')
    ai_stage_closed = fields.Boolean(
        string='Solved for AI', related='stage_id.is_closed',
        help='Suggested replies are hidden on tickets in a closed stage.')
    ai_embedding_dirty = fields.Boolean(
        string='AI Embedding Outdated', compute='_compute_ai_embedding_dirty', store=True,
        copy=False, help='The subject or description changed since the embedding was made.')
    ai_embedding_model = fields.Char(
        string='AI Embedding Model', readonly=True, copy=False,
        help='Embedding model that produced the stored vector.')

    @api.depends('name', 'description')
    def _compute_ai_search_text(self):
        """Plain text of subject and description for the similar-ticket search."""
        for ticket in self:
            description = html2plaintext(ticket.description or '') if ticket.description else ''
            text = ' '.join(filter(None, [ticket.name or '', description]))
            ticket.ai_search_text = re.sub(r'\s+', ' ', text).strip()[:SEARCH_TEXT_CHARS]

    @api.depends('name', 'description')
    def _compute_ai_embedding_dirty(self):
        """Mark the embedding as outdated whenever the ticket text changes."""
        for ticket in self:
            ticket.ai_embedding_dirty = True

    def init(self):
        """Enable pgvector and create the embedding column and search indexes."""
        super().init()
        ensure_pgvector(self.env.cr)
        self.env.cr.execute(SQL(
            "ALTER TABLE helpdesk_ticket ADD COLUMN IF NOT EXISTS ai_embedding vector(%s)",
            SQL(str(int(EMBEDDING_DIMENSIONS)))))
        self.env.cr.execute("""
            CREATE INDEX IF NOT EXISTS helpdesk_ticket_ai_embedding_idx
                ON helpdesk_ticket USING hnsw (ai_embedding vector_cosine_ops)
        """)
        self.env.cr.execute("""
            CREATE INDEX IF NOT EXISTS helpdesk_ticket_ai_search_text_idx
                ON helpdesk_ticket
             USING gin (to_tsvector('simple', coalesce(ai_search_text, '')))
        """)

    def _cyllo_ai_set_embeddings(self, vectors, model_key):
        """Store ``vectors`` (same order as ``self``) and mark them up to date."""
        for ticket, vector in zip(self, vectors):
            self.env.cr.execute(SQL(
                """UPDATE helpdesk_ticket
                      SET ai_embedding = %s::vector,
                          ai_embedding_dirty = FALSE,
                          ai_embedding_model = %s
                    WHERE id = %s""",
                vector_literal(vector), model_key, ticket.id))
        self.invalidate_recordset(['ai_embedding_dirty', 'ai_embedding_model'])

    @api.model
    def _cron_cyllo_ai_embed(self, limit=EMBED_BATCH_LIMIT):
        """Embed new or changed tickets, newest first, a batch per run."""
        Embedding = self.env['cyllo.ai.embedding']
        model_key = Embedding._embedding_model()
        if not model_key:
            return
        tickets = self.with_context(active_test=False).search(
            ['|', ('ai_embedding_dirty', '=', True), ('ai_embedding_model', '!=', model_key)],
            limit=limit, order='id desc')
        if not tickets:
            return
        try:
            vectors = Embedding._embed([ticket.ai_search_text or ticket.name or '' for ticket in tickets])
        except UserError as error:
            _logger.warning("[cyllo_ai_helpdesk] ticket embedding skipped: %s", error)
            return
        tickets._cyllo_ai_set_embeddings(vectors, model_key)
