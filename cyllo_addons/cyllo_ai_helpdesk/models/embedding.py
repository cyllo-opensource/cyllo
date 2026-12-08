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
"""Text embeddings from the provider configured in Cyllo AI.

An embedding is a list of numbers that represents what a text means; texts
about the same problem get close vectors even when worded differently. They
are stored in a pgvector column on the ticket and compared inside PostgreSQL.
"""
import logging

import requests

from odoo import _, api, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

EMBEDDING_DIMENSIONS = 768
EMBEDDING_MODELS = {
    'ChatOpenAI': 'text-embedding-3-small',
    'OpenRouter': 'openai/text-embedding-3-small',
    'ChatGoogleGenerativeAI': 'gemini-embedding-001',
}
BATCH_SIZE = 64
TEXT_CHARS = 8000
TIMEOUT = 60


def vector_literal(vector):
    """pgvector text form of a vector, e.g. ``[0.1,0.2]``."""
    return '[%s]' % ','.join('%.7f' % value for value in vector)


class CylloAiEmbedding(models.AbstractModel):
    _name = 'cyllo.ai.embedding'
    _description = 'Cyllo AI Text Embeddings'

    @api.model
    def _embedding_model(self):
        """Key of the embedding model in use (``provider:model:dimensions``),
        or '' when Cyllo AI is not configured or its provider has none."""
        config = self.env['cyllo.ai.config'].sudo()._get_config()
        model = EMBEDDING_MODELS.get(config['provider'])
        if not model or not config['api_key']:
            return ''
        return '%s:%s:%s' % (config['provider'], model, EMBEDDING_DIMENSIONS)

    @api.model
    def _embed(self, texts):
        """Embed ``texts`` with the configured provider, in batches.

        :return: one vector of ``EMBEDDING_DIMENSIONS`` floats per text.
        :raise UserError: when the provider cannot be reached or refuses.
        """
        config = self.env['cyllo.ai.config'].sudo()._get_config()
        provider, api_key = config['provider'], config['api_key']
        model = EMBEDDING_MODELS.get(provider)
        if not model or not api_key:
            raise UserError(_("Cyllo AI has no embedding model for this provider."))
        vectors = []
        for start in range(0, len(texts), BATCH_SIZE):
            chunk = [(text or ' ')[:TEXT_CHARS] for text in texts[start:start + BATCH_SIZE]]
            if provider == 'ChatGoogleGenerativeAI':
                vectors += self._embed_gemini(model, api_key, chunk)
            else:
                vectors += self._embed_openai(provider, model, api_key, chunk)
        if any(len(vector) != EMBEDDING_DIMENSIONS for vector in vectors):
            raise UserError(_("The embedding model returned an unexpected vector size."))
        return vectors

    def _embed_openai(self, provider, model, api_key, chunk):
        """Embeddings from the OpenAI-compatible endpoint (OpenAI, OpenRouter)."""
        base = 'https://openrouter.ai/api/v1' if provider == 'OpenRouter' else 'https://api.openai.com/v1'
        data = self._post('%s/embeddings' % base, {'Authorization': 'Bearer %s' % api_key}, {
            'model': model, 'input': chunk, 'dimensions': EMBEDDING_DIMENSIONS,
        })
        rows = sorted(data.get('data') or [], key=lambda row: row.get('index', 0))
        return [row['embedding'] for row in rows]

    def _embed_gemini(self, model, api_key, chunk):
        """Embeddings from Google Gemini's batch endpoint."""
        data = self._post(
            'https://generativelanguage.googleapis.com/v1beta/models/%s:batchEmbedContents' % model,
            {'x-goog-api-key': api_key},
            {'requests': [{
                'model': 'models/%s' % model,
                'content': {'parts': [{'text': text}]},
                'outputDimensionality': EMBEDDING_DIMENSIONS,
            } for text in chunk]})
        return [row['values'] for row in data.get('embeddings') or []]

    @staticmethod
    def _post(url, headers, payload):
        """POST JSON and return the decoded reply; never logs the API key."""
        try:
            response = requests.post(url, headers=headers, json=payload, timeout=TIMEOUT)
        except requests.exceptions.RequestException as error:
            raise UserError(_("The embedding service could not be reached: %s", error)) from error
        if response.status_code >= 400:
            body = (response.text or '')[:300]
            _logger.warning("[cyllo_ai_helpdesk] embedding HTTP %s: %s", response.status_code, body)
            raise UserError(_("The embedding service refused the request (HTTP %(code)s): %(body)s",
                              code=response.status_code, body=body[:200]))
        return response.json()
