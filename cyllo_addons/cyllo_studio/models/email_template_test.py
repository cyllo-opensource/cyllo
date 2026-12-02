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
import base64
import email
import email.policy
import logging
import mimetypes
import re
import urllib.parse
from email.headerregistry import Address
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import make_msgid

import requests

from odoo import _, fields, models, tools
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


class EmailTemplateTest(models.TransientModel):
    _name = "cyllo.studio.email.template.test"
    _description = "Send a test email from Studio"

    email_to = fields.Text(
        string="Recipients",
        required=True,
        default=lambda self: self.env.user.email_formatted,
        help="Enter one or more email addresses, one per line.",
    )
    subject = fields.Char(required=True)
    body_html = fields.Html(required=True, sanitize=False)
    email_from = fields.Char()
    reply_to = fields.Char()
    model = fields.Char(
        help="Technical name of the model the template applies to. Used to "
             "render dynamic fields (t-out) against a sample record.")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _fetch_image_as_attachment(self, image_src):
        """Fetch *image_src* from the Odoo server and return an attachment-values dict.

        *image_src* may be:
        - a server-relative URL  (e.g. ``/web/image/123?access_token=abc``)
        - a full URL             (e.g. ``https://example.com/image.png``)
        - a data-URI             (``data:image/png;base64,...``)

        Returns a dict with keys ``name``, ``datas`` (base64 str), ``mimetype``,
        or ``None`` when the image cannot be resolved.
        """
        if not image_src:
            return None

        # ── data-URI ──────────────────────────────────────────────────
        data_uri_match = re.match(r'data:([^;]+);base64,(.+)', image_src, re.DOTALL)
        if data_uri_match:
            mime_type = data_uri_match.group(1)
            base64_data = data_uri_match.group(2).strip()
            file_extension = mimetypes.guess_extension(mime_type) or '.bin'
            return {
                'name': 'image' + file_extension,
                'datas': base64_data,
                'mimetype': mime_type,
            }

        # ── /web/image/<id> or /web/content/<id> ─────────────────────
        # Fastest path: read directly from the database without HTTP round-trip.
        attachment_id = None
        relative_path_match = re.match(
            r'^/web/(?:image|content)/(?:ir\.attachment/)?(\d+)', image_src)
        if relative_path_match:
            attachment_id = int(relative_path_match.group(1))

        if attachment_id:
            attachment_record = self.env['ir.attachment'].sudo().browse(attachment_id).exists()
            if attachment_record and attachment_record.datas:
                raw_datas = attachment_record.datas
                return {
                    'name': attachment_record.name,
                    'datas': raw_datas.decode() if isinstance(raw_datas, bytes) else raw_datas,
                    'mimetype': attachment_record.mimetype or 'application/octet-stream',
                }

        # ── Absolute or relative URL – fetch via HTTP ─────────────────
        try:
            base_url = self.env['ir.config_parameter'].sudo().get_param(
                'web.base.url', 'http://localhost:8069')
            if image_src.startswith('/'):
                full_url = base_url.rstrip('/') + image_src
            elif image_src.startswith('http'):
                full_url = image_src
            else:
                return None

            http_response = requests.get(full_url, timeout=10)
            if http_response.status_code == 200:
                mime_type = http_response.headers.get(
                    'Content-Type', 'application/octet-stream').split(';')[0]
                file_extension = mimetypes.guess_extension(mime_type) or '.bin'
                file_name = (urllib.parse.urlparse(full_url).path.split('/')[-1]
                             or ('image' + file_extension))
                return {
                    'name': file_name,
                    'datas': base64.b64encode(http_response.content).decode(),
                    'mimetype': mime_type,
                }
        except Exception as fetch_error:
            _logger.warning(
                "Could not fetch image %s for test email: %s", image_src, fetch_error)

        return None

    def _inline_images(self, body_html):
        """Replace every ``<img src="...">`` in *body_html* with a CID
        reference and return ``(new_body_html, attachment_vals_list)``.

        ``attachment_vals_list`` is a list of dicts for inline image parts;
        each dict carries: ``name``, ``datas`` (base64), ``mimetype``, ``_cid``.
        """
        attachment_vals_list = []
        cid_counter = [0]

        def _replace_src(img_tag_match):
            # group(1) = the quote character used, group(2) = the src value
            quote_char = img_tag_match.group(1)
            src_value = img_tag_match.group(2)
            # Skip CID references that are already inlined.
            if src_value.startswith('cid:'):
                return img_tag_match.group(0)

            attachment_info = self._fetch_image_as_attachment(src_value)
            if not attachment_info:
                return img_tag_match.group(0)   # leave unchanged

            cid_counter[0] += 1
            content_id = "studio_img_%d_%d" % (cid_counter[0], self.env.uid)
            attachment_info['_cid'] = content_id
            attachment_vals_list.append(attachment_info)

            # Swap the original src value for "cid:<content_id>".
            original_img_tag = img_tag_match.group(0)
            return original_img_tag.replace(
                quote_char + src_value + quote_char,
                quote_char + 'cid:' + content_id + quote_char,
                1)

        # Matches src="…" or src='…' inside <img …> tags.
        updated_body = re.sub(
            r'<img[^>]+\bsrc=(["\'])([^"\']+)\1',
            _replace_src,
            body_html,
            flags=re.IGNORECASE,
        )
        return updated_body, attachment_vals_list

    def _build_mime_message(self, email_from, recipient, subject,
                             body_html, reply_to, inline_image_list):
        """Build a proper multipart/related MIME message so that inline images
        referenced via ``cid:`` in *body_html* are embedded inside the email.

        Without this structure email clients (Gmail, Outlook …) cannot resolve
        the ``cid:`` references and display a blank/broken image.

        Structure:
            multipart/related
              ├── multipart/alternative
              │     ├── text/plain   (auto-converted from HTML)
              │     └── text/html
              └── image/<subtype>  [Content-ID: <cid>]  (one per inline image)
        """
        # Outer wrapper that groups the HTML body with its inline images.
        mime_related = MIMEMultipart('related')
        mime_related['Message-Id'] = make_msgid()
        mime_related['Subject'] = subject
        mime_related['From'] = email_from
        mime_related['To'] = recipient
        if reply_to:
            mime_related['Reply-To'] = reply_to

        # Inner alternative block: plain text fallback + HTML body.
        mime_alternative = MIMEMultipart('alternative')
        plain_text_body = tools.html2plaintext(body_html)
        mime_alternative.attach(MIMEText(plain_text_body, 'plain', 'utf-8'))
        mime_alternative.attach(MIMEText(body_html, 'html', 'utf-8'))
        mime_related.attach(mime_alternative)

        # Inline image parts — each must have a Content-ID header matching the
        # cid:<content_id> reference used in the HTML body.
        for image_info in inline_image_list:
            image_bytes = base64.b64decode(image_info['datas'])
            mime_type_parts = image_info['mimetype'].split('/')
            image_subtype = mime_type_parts[1] if len(mime_type_parts) == 2 else 'jpeg'
            inline_image_part = MIMEImage(image_bytes, _subtype=image_subtype)
            # Content-ID must be wrapped in angle brackets.
            inline_image_part.add_header('Content-ID', '<%s>' % image_info['_cid'])
            inline_image_part.add_header(
                'Content-Disposition', 'inline', filename=image_info['name'])
            mime_related.attach(inline_image_part)

        return mime_related

    def _render_dynamic_fields(self, body_html):
        """Render ``<t t-out="object....">`` placeholders inserted with
        "/ Field" against the first record of the template's model, the same
        way the template thumbnail is rendered.

        Rendering goes through ``mail.render.mixin`` so Odoo's own rule applies:
        only members of "Mail Template Editor" (or admins) may render dynamic
        content. When the model has no record yet the body is returned as is.
        """
        if not (self.model and self.model in self.env
                and re.search(r'(?<![\w-])t-(?:out|esc|raw|field|if|elif|else|foreach)\s*=', body_html)):
            return body_html
        sample = self.env[self.model].search([], limit=1)
        if not sample:
            _logger.info(
                "No %s record available to render dynamic fields of the test email.", self.model)
            return body_html
        rendered = self.env['mail.render.mixin']._render_template(
            body_html, self.model, sample.ids, engine='qweb',
            options={'post_process': False})
        return str(rendered.get(sample.id) or body_html)

    # ------------------------------------------------------------------
    # Main action
    # ------------------------------------------------------------------

    def action_send_test(self):
        self.ensure_one()
        recipients = []
        invalid_addresses = []
        for candidate in self.email_to.splitlines():
            parsed_addresses = tools.email_split(candidate)
            if parsed_addresses:
                recipients.extend(parsed_addresses)
            elif candidate.strip():
                invalid_addresses.append(candidate.strip())
        if invalid_addresses:
            raise ValidationError(
                _("Invalid email address(es): %s", ", ".join(invalid_addresses)))
        if not recipients:
            raise ValidationError(
                _("Enter at least one valid recipient email address."))

        email_from = self.email_from or self.env.user.email_formatted
        if not email_from:
            raise UserError(
                _("Set a From address in the template or on your user profile "
                  "before sending a test."))

        # Convert relative links into absolute links using web.base.url (same as standard Odoo mail)
        base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url', 'http://localhost:8069')
        body_to_process = self._render_dynamic_fields(self.body_html or '')
        try:
            body_to_process = self.env['mail.render.mixin']._replace_local_links(body_to_process, base_url=base_url)
        except Exception as local_link_error:
            _logger.warning("Could not replace local links for test email: %s", local_link_error)

        # In email clients, placeholder anchors like '#' or '#top' or '' do not work and are unclickable.
        # Fall back to base_url so every button/link in the email is clickable.
        def _fix_placeholder_links(match):
            quote_char = match.group(1)
            href_target = match.group(2).strip()
            if href_target in ('#', '#top', ''):
                return match.group(0).replace(f'href={quote_char}{href_target}{quote_char}', f'href="{base_url}"')
            return match.group(0)

        body_to_process = re.sub(r'<a\b[^>]*\bhref=(["\'])([^"\']*)\1[^>]*>', _fix_placeholder_links, body_to_process, flags=re.IGNORECASE)

        # Ensure all <a> tags have target="_blank" so they open in a new tab in mail clients
        def _ensure_link_target(tag_match):
            a_tag = tag_match.group(0)
            if 'target=' not in a_tag:
                a_tag = a_tag[:-1] + ' target="_blank" rel="noopener noreferrer">'
            return a_tag

        body_to_process = re.sub(r'<a\b[^>]*>', _ensure_link_target, body_to_process, flags=re.IGNORECASE)

        # Convert image URLs in the body to inline CID references and collect
        # the image binary data so we can embed them in the MIME message.
        updated_body_html, inline_image_list = self._inline_images(body_to_process)

        sent_recipients = []
        failed_recipients = []

        ir_mail_server = self.env['ir.mail_server'].sudo()

        for recipient in dict.fromkeys(recipients):
            try:
                mime_message = self._build_mime_message(
                    email_from=email_from,
                    recipient=recipient,
                    subject=self.subject,
                    body_html=updated_body_html,
                    reply_to=self.reply_to or False,
                    inline_image_list=inline_image_list,
                )
                ir_mail_server.send_email(mime_message)
                sent_recipients.append(recipient)
            except Exception as send_error:
                _logger.warning(
                    "Test email could not be sent to %s: %s", recipient, send_error)
                failed_recipients.append({
                    'email': recipient,
                    'reason': str(send_error),
                })

        self.unlink()
        return {
            "sent": sent_recipients,
            "failed": failed_recipients,
        }
