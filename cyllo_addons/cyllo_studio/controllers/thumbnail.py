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
from odoo import http
from odoo.http import request


class ReportThumbnailController(http.Controller):

    def _check_studio_user(self):
        """Ensure the caller is a Cyllo Studio user, consistent with the other
        studio controllers. These endpoints write report_thumbnail (sudo) and
        can trigger a sudo PDF render, so they must not be open to any
        authenticated user."""
        if not request.env.user.has_group('cyllo_studio.group_cyllo_studio_user'):
            from odoo.exceptions import AccessError
            from odoo import _
            raise AccessError(_("You don't have the access to this request."))

    @http.route('/cyllo_studio/save_report_thumbnail', type='json', auth='user')
    def save_report_thumbnail(self, report_id=None, report_name=None, image_base64=None, **kwargs):
        """
        Save a base64 image as the thumbnail for a specific report.
        """
        self._check_studio_user()
        if not image_base64:
            return {'success': False, 'error': 'Missing image data'}

        # Remove data:image uri prefix if present
        if 'base64,' in image_base64:
            image_base64 = image_base64.split('base64,')[1]

        Report = request.env['ir.actions.report'].sudo()
        report = False
        if report_id:
            report = Report.browse(int(report_id)).exists()

        if not report and report_name:
            report = Report.search([('report_name', '=', report_name)], limit=1)

        if report:
            try:
                report.write({'report_thumbnail': image_base64})
                return {'success': True}
            except Exception as e:
                return {'success': False, 'error': str(e)}

        return {'success': False, 'error': 'Report not found'}

    def _pdf_to_thumbnail_base64(self, pdf_content):
        """Convert page 0 of a PDF document to a JPEG base64 string using PyMuPDF (fitz)."""
        import fitz
        doc = fitz.open("pdf", pdf_content)
        page = doc.load_page(0)
        zoom = 0.5  # 50% scale
        mat = fitz.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        img_data = pix.tobytes("jpeg", jpg_quality=70)
        return base64.b64encode(img_data).decode('utf-8')

    @http.route('/cyllo_studio/generate_report_thumbnail', type='json', auth='user')
    def generate_report_thumbnail(self, report_id=None, record_id=None, **kwargs):
        """
        Generate a thumbnail by rendering the report PDF and converting the first page to an image.
        If record_id is not given, use any existing record of the report's model (lazy kanban call).
        """
        self._check_studio_user()
        if not report_id:
            return {'success': False, 'error': 'Missing report_id'}

        # Import PyMuPDF lazily so a missing optional dependency does not break
        # module import (which would also take down save_report_thumbnail, which
        # does not need fitz).
        try:
            import fitz
        except ImportError:
            return {'success': False, 'error': 'PyMuPDF (fitz) is not installed'}

        Report = request.env['ir.actions.report'].sudo()
        report = Report.browse(int(report_id)).exists()

        if not report:
            return {'success': False, 'error': 'Report not found'}

        if not record_id:
            if not report.model:
                return {'success': False, 'error': 'no_record'}
            sample = request.env[report.model].sudo().search([], limit=1)
            if not sample:
                return {'success': False, 'error': 'no_record'}
            record_id = sample.id

        try:
            # 1. Generate PDF using Odoo's native QWeb engine
            pdf_content, _ = report.with_context(
                report_pdf_no_attachment=True,
                cyllo_studio_pdf=True,
            )._render_qweb_pdf(report_id, [record_id])

            # 2. Convert to Image using PyMuPDF (fitz)
            img_base64 = self._pdf_to_thumbnail_base64(pdf_content)

            # 3. Save to report
            report.write({'report_thumbnail': img_base64})

            return {'success': True}
        except Exception as e:
            return {'success': False, 'error': str(e)}

    @http.route('/cyllo_studio/generate_email_thumbnail', type='json', auth='user')
    def generate_email_thumbnail(self, template_id=None, record_id=None, **kwargs):
        """
        Generate a thumbnail for a mail.template by rendering its body_html to HTML,
        converting to PDF, and rasterizing page 0 to a JPEG image.
        """
        self._check_studio_user()
        if not template_id:
            return {'success': False, 'error': 'Missing template_id'}

        try:
            import fitz
        except ImportError:
            return {'success': False, 'error': 'PyMuPDF (fitz) is not installed'}

        Template = request.env['mail.template'].sudo()
        template = Template.browse(int(template_id)).exists()
        if not template:
            return {'success': False, 'error': 'Template not found'}

        # Render dynamic expressions against a sample record of the template's model if possible
        rendered_html = ""
        model_name = template.model
        if model_name and not record_id:
            sample = request.env[model_name].sudo().search([], limit=1)
            if sample:
                record_id = sample.id

        if record_id and model_name:
            try:
                rendered_dict = template._render_field('body_html', [record_id])
                rendered_html = rendered_dict.get(record_id, '')
            except Exception:
                rendered_html = template.body_html or ''
        else:
            rendered_html = template.body_html or ''

        if not rendered_html:
            return {'success': False, 'error': 'Empty template body'}

        # Wrap in minimal HTML shell for wkhtmltopdf
        html_shell = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8"/>
    <style>
        body {{
            margin: 0;
            padding: 16px;
            font-family: Arial, sans-serif;
            background-color: #ffffff;
        }}
    </style>
</head>
<body>
    {rendered_html}
</body>
</html>"""

        try:
            # Convert HTML to PDF via Odoo native wkhtmltopdf engine
            Report = request.env['ir.actions.report'].sudo()
            pdf_content = Report._run_wkhtmltopdf([html_shell])

            # Convert page 0 of PDF to thumbnail JPEG base64
            img_base64 = self._pdf_to_thumbnail_base64(pdf_content)

            template.write({'email_thumbnail': img_base64})
            return {'success': True}
        except Exception as e:
            return {'success': False, 'error': str(e)}
