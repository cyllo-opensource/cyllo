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
import io
import json
import os
import uuid
import zipfile

from odoo import http
from odoo.http import request
from werkzeug.exceptions import BadRequest, NotFound


class DocumentFile(http.Controller):
    """Http Controller to create sharable view for selected documents """

    @http.route('/web/content/share/', type='http', auth='public', website='True')
    def document_share(self, **kwargs):
        """Share a document and prepare the context for rendering.
        :param kwargs: A dictionary containing the 'unique' key for identifying the document to share.
        :type kwargs: Dict
        :return: Rendered document_share_preview template with the prepared context.
        :rtype: Http.Response"""
        token = kwargs.get('unique')
        try:
            parsed_token = uuid.UUID(token or '')
        except (ValueError, AttributeError):
            raise NotFound()
        if str(parsed_token) != token:
            raise NotFound()
        folder_ids = request.env['document.share'].sudo().search(
            [('unique_id_access', '=', token)], limit=1
        )
        if not folder_ids:
            raise NotFound()
        context = ({'doc_id': document.id,
                    'doc_name': document.name,
                    'doc_extension': document.extension,
                    'doc_owner': document.user_id,
                    'doc_date': document.date,
                    'doc_url': document.content_url} for document in folder_ids.document_ids)
        return http.request.render('cyllo_documents.document_share_preview', {'context': context})

    @http.route("/get/document", type="http", auth='user', website='True')
    def download_zip(self, param=None):
        """
        HTTP controller to download selected files as a ZIP archive. This controller takes a list of document IDs as
        input, creates a ZIP archive containing those documents, and sends it as a response for download.
        :return: HTTP response containing the ZIP archive.
        :rtype: Http.Response
        """
        try:
            param_list = json.loads(param or '[]')
        except (TypeError, ValueError):
            raise BadRequest()
        if (not isinstance(param_list, list) or not param_list
                or any(type(record_id) is not int or record_id <= 0 for record_id in param_list)):
            raise BadRequest()

        documents = request.env['document.file'].browse(param_list).exists()
        if len(documents) != len(set(param_list)):
            raise NotFound()
        documents.check_access_rights('read')
        documents.check_access_rule('read')

        zip_data = io.BytesIO()
        with zipfile.ZipFile(zip_data, 'w', zipfile.ZIP_DEFLATED) as zipf:
            for doc in documents.filtered(lambda record: record.content_type != 'url'):
                attachment = doc.attachment_id
                if attachment and attachment.store_fname:
                    zipf.write(
                        attachment._full_path(attachment.store_fname),
                        os.path.basename(attachment.name or doc.name),
                    )
        headers = [('Content-Type', 'application/zip'),
                   ('Content-Disposition', http.content_disposition('archive.zip'))]
        return request.make_response(zip_data.getvalue(), headers)
