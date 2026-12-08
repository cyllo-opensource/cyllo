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
import io
import json
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import email_split, html2plaintext

from odoo.addons.cyllo_ai.core.llm_client import LLMClient

_logger = logging.getLogger(__name__)

try:
    import pandas as pd
except ImportError:
    _logger.debug("Cannot `import pandas`.")
    pd = None

try:
    from PIL import Image, ImageOps
except ImportError:
    _logger.debug("Cannot `import PIL`.")
    Image = None
    ImageOps = None

try:
    import pymupdf
    import pymupdf4llm
except ImportError:
    _logger.debug("Cannot `import pymupdf` or `pymupdf4llm`.")
    pymupdf = None
    pymupdf4llm = None

try:
    import pytesseract
except ImportError:
    _logger.debug("Cannot `import pytesseract`.")
    pytesseract = None



class CylloDigitize(models.Model):
    _name = 'cyllo.digitize'
    _description = "Digitization Configuration"
    _inherit = ['mail.thread', 'mail.alias.mixin.optional']

    EXCLUDED_PREFIXES = (
        'ir.', 'bus.', 'base.', 'mail.', 'report.',
        'utm.', 'digest.', 'onboarding.', 'web.', 'web_editor.',
        'web_tour.', 'iap.', 'sms.', 'rating.', 'spreadsheet.',
        'barcodes.', 'barcode.',
    )

    EXCLUDED_MODELS = {
        'cyllo.digitize',
        'sequence.mixin',
        'res.users',
        'res.groups',
        'res.company',
        'res.lang',
        'res.currency',
        'res.currency.rate',
        'res.country',
        'res.country.state',
    }

    name = fields.Char(
        required=True,
        help="Name of the digitization configuration",
    )
    model_id = fields.Many2one(
        comodel_name='ir.model',
        string="Model",
        domain=lambda self: self._get_model_id_domain(),
        help='Model to be digitized',
        required=True,
        ondelete='cascade',
    )
    model_name = fields.Char(help='Technical Name of the Model', related='model_id.model', store=True)
    company_id = fields.Many2one(
        'res.company',
        string="Company",
        default=lambda self: self.env.company,
        index=True,
        help="If set, this digitization configuration will only be available for this company. "
             "If left empty, it will be available across all companies as a global default.",
    )
    active = fields.Boolean(default=True)
    max_size = fields.Integer(string="Maximum size of file",
                              help="Maximum size of file in MB expected for the pdf file, set zero for no limit")
    model_description = fields.Text(
        help="Short description about the model, helps to map fields with more accuracy",
        required=True,
    )
    field_paths = fields.Json(
        string="Fields to Extract",
        default=lambda self: [],
        help="Selected field paths to map from the document",
    )
    field_configs = fields.Json(
        string="Field Configurations",
        default=lambda self: {},
        help="Field-specific configuration options, such as custom default values",
    )

    use_email_alias = fields.Boolean(
        string="Digitize from Email",
        default=False,
        tracking=True,
        help="Enable an incoming email alias to automatically digitize received emails and documents."
    )
    email_source_preference = fields.Selection([
        ('all', 'Attachments & Email Body'),
        ('attachments_only', 'Attachments Only'),
        ('body_only', 'Email Body Only'),
    ], string="Data Source", default='all',
        tracking=True,
        help="Specify where to extract data from incoming emails: from attachments, email body, or both.")

    # -------------------------------------------------------------------------
    # Helper & Domain Methods
    # -------------------------------------------------------------------------
    @api.model
    def _is_model_allowed(self, model_technical_name):
        """Check if a model is eligible for digitization."""
        if not model_technical_name:
            return False
        if model_technical_name in self.EXCLUDED_MODELS:
            return False
        if any(model_technical_name.startswith(p) for p in self.EXCLUDED_PREFIXES):
            return False
        return True

    @api.model
    def _get_model_id_domain(self):
        """Build the dynamic domain for the model_id field."""
        domain = [
            ('transient', '=', False),
            ('model', 'not in', list(self.EXCLUDED_MODELS)),
        ]
        for prefix in self.EXCLUDED_PREFIXES:
            domain.append('!')
            domain.append(('model', '=like', f"{prefix}%"))
        return domain

    # -------------------------------------------------------------------------
    # Constraints and Onchange Methods
    # -------------------------------------------------------------------------

    @api.constrains('model_id', 'company_id')
    def _check_model_company_unique(self):
        for rec in self:
            domain = [('model_id', '=', rec.model_id.id), ('id', '!=', rec.id)]
            if rec.company_id:
                domain.append(('company_id', '=', rec.company_id.id))
            else:
                domain.append(('company_id', '=', False))
            if self.search_count(domain):
                company_name = rec.company_id.name if rec.company_id else _("all companies (global)")
                raise ValidationError(_(
                    "A digitization configuration for model '%(model)s' already exists for %(company)s.",
                    model=rec.model_id.name,
                    company=company_name,
                ))

    @api.constrains('model_id')
    def _check_model_id_allowed(self):
        for rec in self:
            if rec.model_id and not self._is_model_allowed(rec.model_id.model):
                raise ValidationError(_(
                    "The model '%(name)s' (%(tech)s) is blacklisted and cannot be configured for digitization.",
                    name=rec.model_id.name,
                    tech=rec.model_id.model,
                ))

    @api.onchange('model_id')
    def _onchange_model_id(self):
        if self.model_id:
            self.model_name = self.model_id.model
        else:
            self.model_name = False

    @api.onchange('use_email_alias', 'name')
    def _onchange_use_email_alias(self):
        if self.use_email_alias and not self.alias_name:
            base_name = self.name or (self.model_id.name if self.model_id else 'digitize')
            sanitized = self.env['mail.alias']._sanitize_alias_name(base_name.lower().replace(' ', '-'))
            self.alias_name = sanitized or 'digitize'

    # -------------------------------------------------------------------------
    # CRUD & ORM Overrides
    # -------------------------------------------------------------------------
    def _auto_init(self):
        super()._auto_init()
        # Drop legacy model_unique constraint to allow per-company configurations
        self.env.cr.execute("""
            ALTER TABLE cyllo_digitize
            DROP CONSTRAINT IF EXISTS cyllo_digitize_model_unique;
        """)
        # Ensure default template records loaded from XML remain global (company_id=NULL)
        self.env.cr.execute("""
            UPDATE cyllo_digitize
            SET company_id = NULL
            WHERE id IN (
                SELECT res_id FROM ir_model_data
                WHERE module = 'cyllo_digitization' AND model = 'cyllo.digitize'
            ) AND company_id IS NOT NULL;
        """)

    def _alias_get_creation_values(self):
        values = super()._alias_get_creation_values()
        values['alias_model_id'] = self.env['ir.model']._get_id('cyllo.digitize')
        if self.id:
            values['alias_force_thread_id'] = self.id
            values['alias_parent_thread_id'] = self.id
            values['alias_parent_model_id'] = self.env['ir.model']._get_id('cyllo.digitize')
            values['alias_defaults'] = json.dumps({'config_id': self.id})
        return values

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for record in records:
            if record.alias_id and not record.alias_id.alias_force_thread_id:
                record.alias_id.sudo().write({
                    'alias_force_thread_id': record.id,
                    'alias_parent_thread_id': record.id,
                    'alias_parent_model_id': self.env['ir.model']._get_id('cyllo.digitize'),
                    'alias_defaults': json.dumps({'config_id': record.id}),
                    'alias_model_id': self.env['ir.model']._get_id('cyllo.digitize'),
                })
        return records

    def write(self, vals):
        if 'model_id' in vals:
            for rec in self:
                if vals['model_id'] != rec.model_id.id:
                    if 'field_paths' not in vals:
                        vals['field_paths'] = []
                    if 'field_configs' not in vals:
                        vals['field_configs'] = {}
        if vals.get('use_email_alias') and not vals.get('alias_name'):
            for record in self:
                if not record.alias_name:
                    base_name = record.name or (record.model_id.name if record.model_id else 'digitize')
                    sanitized = self.env['mail.alias']._sanitize_alias_name(base_name.lower().replace(' ', '-'))
                    vals['alias_name'] = sanitized or f"digitize-{record.id}"
                    break
        res = super().write(vals)
        if 'use_email_alias' in vals:
            for record in self:
                if record.use_email_alias and not record.alias_id:
                    alias = self.env['mail.alias'].sudo().create(record._alias_get_creation_values())
                    record.alias_id = alias
                elif not record.use_email_alias and record.alias_id:
                    record.alias_id.sudo().write({'alias_name': False})
        return res

    @api.model
    def get_config_for_model(self, model_name, **kwargs):
        """Return the active digitization configuration for the model,
        preferring the user's current company configuration over global.
        If multiple configurations exist (e.g. account.move with invoices vs bills),
        select the most relevant one based on context (e.g. default_move_type).
        """
        if not model_name:
            return False
        company_id = self.env.company.id
        configs = self.search([
            ('model_name', '=', model_name),
            ('active', '=', True),
            ('company_id', 'in', [company_id, False]),
        ], order='company_id desc, id desc')
        if not configs:
            return False

        config = configs[0]
        if len(configs) > 1 and model_name == 'account.move':
            ctx = dict(self.env.context or {})
            if isinstance(kwargs.get('active_context'), dict):
                ctx.update(kwargs['active_context'])
            move_type = ctx.get('default_move_type') or ctx.get('move_type')
            if move_type:
                if move_type in ('out_invoice', 'out_refund', 'out_receipt'):
                    matched = configs.filtered(
                        lambda c: any(w in (c.name or '').lower() or w in (c.model_description or '').lower()
                                      for w in ('customer', 'out_invoice', 'sale', 'invoice'))
                    )
                    if matched:
                        config = matched[0]
                elif move_type in ('in_invoice', 'in_refund', 'in_receipt'):
                    matched = configs.filtered(
                        lambda c: any(w in (c.name or '').lower() or w in (c.model_description or '').lower()
                                      for w in ('vendor', 'in_invoice', 'bill', 'purchase', 'supplier'))
                    )
                    if matched:
                        config = matched[0]

        return {
            'id': config.id,
            'name': config.name,
            'model_name': config.model_name,
            'max_size': config.max_size,
            'company_id': config.company_id.id if config.company_id else False,
        }

    def digitize(self, **kwargs):
        config_id = kwargs.get('config_id')
        if not config_id:
            return {'status': 'error', 'message': _("No digitization configuration specified.")}
        self = self.browse(int(config_id)).exists()
        if not self:
            return {'status': 'error', 'message': _("Digitization configuration not found.")}
        if self.company_id:
            self = self.with_company(self.company_id)

        file_data = kwargs.get('file_data', False)
        file_name = kwargs.get('file_name', False)
        if not file_data or not file_name:
            return {'status': 'error', 'message': _("Missing file data or file name.")}

        file_bytes = base64.b64decode(file_data)
        if self.max_size and self.max_size > 0:
            max_bytes = self.max_size * 1024 * 1024
            if len(file_bytes) > max_bytes:
                file_size_mb = len(file_bytes) / (1024 * 1024)
                return {
                    'status': 'error',
                    'message': (
                        _("The uploaded file size (%.2f MB) exceeds the maximum allowed limit of %s MB.")
                        % (file_size_mb, self.max_size)
                    ),
                }

        ext = file_name.lower().split('.')[-1] if '.' in file_name else ''
        try:
            if ext == 'pdf':
                data = self._process_pdf_file(file_bytes)
            elif ext in ('xlsx', 'xls'):
                data = self._process_excel_file(file_bytes)
            elif ext == 'csv':
                data = self._process_csv_file(file_bytes)
            else:
                data = self._process_image_file(file_bytes)
        except Exception as e:
            _logger.error("[cyllo_digitization] Text extraction error: %s", e)
            return {'status': 'error', 'message': _("Unable to process the file: %s") % e}

        if not data or not data.strip():
            return {'status': 'error', 'message': _("Unable to process the file: No readable text could be extracted.")}

        client = LLMClient(self.env)
        if not client.is_configured():
            return {'status': 'error', 'message': _("Cyllo AI is not configured. Please configure an LLM provider in Settings.")}

        schema_json = self._prepare_model_fields()
        messages = [
            {
                "role": "system",
                "content": self._prepare_system_prompt()
            },
            {
                "role": "user",
                "content": self._prepare_user_prompt(
                    schema_json=schema_json,
                    markdown_text=data
                )
            }
        ]
        try:
            raw_response = client.complete(messages, timeout=60)
            _logger.debug("[cyllo_digitization] Raw LLM response: %s", raw_response)
        except Exception as e:
            _logger.error("[cyllo_digitization] LLM call error: %s", e)
            return {'status': 'error', 'message': _("AI extraction failed: %s") % e}

        extracted_data = self._clean_raw_response(raw_response)
        _logger.debug("[cyllo_digitization] Clean extracted data: %s", json.dumps(extracted_data))
        if not extracted_data:
            return {'status': 'error', 'message': _("No structured data could be extracted from the document.")}

        try:
            # Resolve relational values (strings → IDs) and build field metadata
            schema = json.loads(schema_json)
            resolved_vals, field_meta = self._resolve_extracted_data(
                self.model_name, extracted_data, schema
            )
            duplicate = self._find_duplicate(self.model_name, resolved_vals)

            call_context = dict(self.env.context or {})
            extra_ctx = kwargs.get('active_context') or kwargs.get('context')
            if isinstance(extra_ctx, dict):
                call_context.update(extra_ctx)

            action = self._prepare_new_form_action(
                resolved_vals=resolved_vals,
                field_meta=field_meta,
                schema=schema,
                file_name=file_name,
                file_data=file_data,
                file_type=kwargs.get('file_type', False),
                extra_context=call_context,
            )
        except UserError as e:
            return {'status': 'error', 'message': str(e)}

        if action.get('status') == 'error':
            return action

        return {
            'status': 'action',
            'action': action,
            'duplicate': duplicate,
        }

    def _prepare_new_form_action(self, resolved_vals, field_meta, schema, file_name, file_data, file_type=False, extra_context=None):
        """Prepare ir.actions.act_window action to open target model's native form view in new (unsaved) mode."""
        model_name = self.model_name
        if not model_name or model_name not in self.env:
            return {'status': 'error', 'message': _("Invalid model configuration.")}

        target_model = self.env[model_name]
        configs = self.field_configs if isinstance(self.field_configs, dict) else {}

        # 1. Check 'cancel' mode: block action if any field configured with 'cancel' is missing or not matched
        for path, fconf in configs.items():
            if not isinstance(fconf, dict) or fconf.get('record_creation_mode') != 'cancel':
                continue
            parts = path.split('.')
            if len(parts) == 1:
                fname = parts[0]
                fschema = schema.get(fname, {})
                ftype = fschema.get('type')
                flabel = fschema.get('label') or fname

                if ftype == 'many2one':
                    val = resolved_vals.get(fname)
                    comodel = fschema.get('relation')
                    has_record = False
                    if val and comodel and comodel in self.env:
                        try:
                            val_id = int(val) if str(val).isdigit() else 0
                            if val_id > 0 and self.env[comodel].browse(val_id).exists():
                                has_record = True
                        except Exception:
                            has_record = False
                    if not has_record:
                        return {
                            'status': 'error',
                            'message': _("Record creation is blocked because '%s' was not found or matched in the database.", flabel),
                        }

                elif ftype == 'many2many':
                    val = resolved_vals.get(fname)
                    has_records = bool(val and isinstance(val, list))
                    if not has_records:
                        return {
                            'status': 'error',
                            'message': _("Record creation is blocked because '%s' was not found or matched in the database.", flabel),
                        }

            elif len(parts) == 2:
                parent_name, child_name = parts[0], parts[1]
                pschema = schema.get(parent_name, {})
                if pschema.get('type') == 'one2many':
                    cschema = pschema.get('children', {}).get(child_name, {})
                    clabel = cschema.get('label') or child_name
                    child_comodel = cschema.get('relation')
                    lines = resolved_vals.get(parent_name, [])
                    if isinstance(lines, list):
                        for idx, line in enumerate(lines):
                            if isinstance(line, dict):
                                val = line.get(child_name)
                                has_record = False
                                if val and child_comodel and child_comodel in self.env:
                                    try:
                                        val_id = int(val) if str(val).isdigit() else 0
                                        if val_id > 0 and self.env[child_comodel].browse(val_id).exists():
                                            has_record = True
                                    except Exception:
                                        has_record = False
                                if not has_record:
                                    return {
                                        'status': 'error',
                                        'message': _("Record creation is blocked because '%s' on item #%s was not found or matched in the database.", clabel, idx + 1),
                                    }

        # 2. Build auto-create flags for missing relationals configured with mode == 'auto'
        create_flags, line_create_flags, tag_create_flags = self._build_auto_create_flags(field_meta)

        # 3. Create top-level auto-create records
        for fname, cdata in create_flags.items():
            fschema = schema.get(fname, {})
            comodel = fschema.get('relation')
            if not comodel or comodel not in self.env or not cdata:
                continue
            try:
                with self.env.cr.savepoint():
                    if isinstance(cdata, dict):
                        new_rec = self.env[comodel].create(cdata)
                        resolved_vals[fname] = new_rec.id
                    else:
                        new_id = self.env[comodel].name_create(str(cdata).strip())[0]
                        resolved_vals[fname] = new_id
            except Exception as e:
                _logger.warning("[cyllo_digitization] Auto-create for %s='%s' failed: %s", fname, cdata, e)

        # 3b. Create many2many tags
        for fname, tag_texts in tag_create_flags.items():
            fschema = schema.get(fname, {})
            comodel = fschema.get('relation')
            if not comodel or comodel not in self.env or not tag_texts:
                continue
            if fname not in resolved_vals or not isinstance(resolved_vals[fname], list):
                resolved_vals[fname] = []
            for tag_text in tag_texts:
                if not tag_text or not str(tag_text).strip():
                    continue
                try:
                    with self.env.cr.savepoint():
                        new_id = self.env[comodel].name_create(str(tag_text).strip())[0]
                        if new_id not in resolved_vals[fname]:
                            resolved_vals[fname].append(new_id)
                except Exception as e:
                    _logger.warning("[cyllo_digitization] Tag create for %s='%s' failed: %s", fname, tag_text, e)

        # 4. Create ir.attachment for source document
        attachment = False
        if file_data and file_name:
            try:
                with self.env.cr.savepoint():
                    ext_lower = str(file_name).lower() if file_name else ''
                    mimetype = file_type or (
                        'application/pdf' if ext_lower.endswith('.pdf')
                        else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if ext_lower.endswith(('.xlsx', '.xlsm'))
                        else 'application/vnd.ms-excel' if ext_lower.endswith('.xls')
                        else 'text/csv' if ext_lower.endswith('.csv')
                        else 'text/html' if ext_lower.endswith(('.html', '.htm'))
                        else 'image/jpeg'
                    )
                    attachment = self.env['ir.attachment'].sudo().create({
                        'name': file_name,
                        'datas': file_data,
                        'res_model': model_name,
                        'res_id': 0,
                        'mimetype': mimetype,
                    })
            except Exception as e:
                _logger.warning("[cyllo_digitization] Failed to stage attachment %s: %s", file_name, e)

        # 5. Build default context
        default_context = dict(extra_context or {})
        for key in ('active_id', 'active_ids', 'active_model', 'params'):
            default_context.pop(key, None)
        for key in list(default_context.keys()):
            if key.startswith('search_default_'):
                default_context.pop(key, None)
        if self.company_id and 'company_id' in target_model._fields:
            if self.company_id.id != self.env.company.id:
                default_context['default_company_id'] = self.company_id.id
            else:
                default_context.pop('default_company_id', None)
        elif default_context.get('default_company_id') == self.env.company.id:
            default_context.pop('default_company_id', None)

        # Add attachment context
        if attachment:
            default_context['digitized_attachment_id'] = attachment.id
            if 'message_main_attachment_id' in target_model._fields:
                default_context['default_message_main_attachment_id'] = attachment.id
            if 'attachment_ids' in target_model._fields:
                default_context['default_attachment_ids'] = [(4, attachment.id)]

        # 6. Populate default values for schema fields
        for field_name, val in resolved_vals.items():
            f_def = target_model._fields.get(field_name)
            if not f_def:
                continue

            ftype = f_def.type

            if ftype == 'one2many':
                if not isinstance(val, list) or not val:
                    continue
                comodel = f_def.comodel_name
                line_model = self.env[comodel] if comodel and comodel in self.env else None
                children_schema = schema.get(field_name, {}).get('children', {})
                command_list = []

                for i, line in enumerate(val):
                    if not isinstance(line, dict):
                        continue
                    line_data = dict(line)

                    # Line-level create flags
                    for child_field, child_schema in children_schema.items():
                        flag_key = f"{field_name}.{i}.{child_field}"
                        if flag_key in line_create_flags:
                            child_comodel = child_schema.get('relation')
                            ai_text = line_create_flags[flag_key]
                            if child_comodel and child_comodel in self.env and ai_text:
                                try:
                                    with self.env.cr.savepoint():
                                        new_id = self.env[child_comodel].name_create(str(ai_text).strip())[0]
                                        line_data[child_field] = new_id
                                except Exception as e:
                                    _logger.warning("[cyllo_digitization] Line create for %s failed: %s", flag_key, e)

                    if line_model is not None:
                        # Strip reverse relation pointing back to parent (e.g. order_id)
                        for f_name, fl_def in line_model._fields.items():
                            if fl_def.type == 'many2one' and fl_def.comodel_name == model_name:
                                line_data.pop(f_name, None)

                        # Clean and type-coerce
                        cleaned_line = {}
                        for k, v in line_data.items():
                            fl_def = line_model._fields.get(k)
                            if not fl_def:
                                continue
                            if fl_def.type == 'many2one':
                                if v and str(v).isdigit() and int(v) > 0:
                                    cleaned_line[k] = int(v)
                                elif isinstance(v, int) and v > 0:
                                    cleaned_line[k] = v
                            elif fl_def.type in ('integer', 'float', 'monetary'):
                                if v is not None and v != "":
                                    try:
                                        cleaned_line[k] = float(v) if fl_def.type != 'integer' else int(v)
                                    except (ValueError, TypeError):
                                        pass
                            elif fl_def.type == 'boolean':
                                cleaned_line[k] = bool(v)
                            elif fl_def.type == 'many2many':
                                if isinstance(v, list):
                                    m2m_ids = [int(x) for x in v if str(x).isdigit() and int(x) > 0]
                                    if m2m_ids:
                                        cleaned_line[k] = [(6, 0, m2m_ids)]
                            elif v is not None and v is not False and str(v).strip() != "":
                                cleaned_line[k] = v

                        # Model-specific line helpers (e.g. product_template_id -> product_id)
                        if 'product_template_id' in cleaned_line and 'product.template' in self.env:
                            tmpl_id = cleaned_line.get('product_template_id')
                            if tmpl_id:
                                try:
                                    tmpl = self.env['product.template'].browse(int(tmpl_id))
                                    if tmpl.exists():
                                        var = tmpl.product_variant_id or (tmpl.product_variant_ids and tmpl.product_variant_ids[0])
                                        if var and ('product_id' not in cleaned_line or not cleaned_line['product_id']):
                                            cleaned_line['product_id'] = var.id
                                except Exception:
                                    pass

                        # Auto-fill UoM & Name if product_id is present
                        if 'product_id' in cleaned_line and cleaned_line['product_id'] and 'product.product' in self.env:
                            try:
                                prod = self.env['product.product'].browse(int(cleaned_line['product_id']))
                                if prod.exists():
                                    for uom_f in ('product_uom', 'product_uom_id'):
                                        if uom_f in line_model._fields and not cleaned_line.get(uom_f) and prod.uom_id:
                                            cleaned_line[uom_f] = prod.uom_id.id
                                    if 'name' in line_model._fields and not cleaned_line.get('name'):
                                        cleaned_line['name'] = prod.display_name or prod.name or 'Line'
                            except Exception:
                                pass

                        command_list.append((0, 0, cleaned_line))
                    else:
                        command_list.append((0, 0, line_data))

                if command_list:
                    default_context[f'default_{field_name}'] = command_list
                continue

            if ftype == 'many2many':
                if isinstance(val, list) and val:
                    m2m_ids = [int(x) for x in val if str(x).isdigit() and int(x) > 0]
                    if m2m_ids:
                        default_context[f'default_{field_name}'] = [(6, 0, m2m_ids)]
                continue

            if ftype == 'many2one':
                val_id = None
                if val and str(val).isdigit() and int(val) > 0:
                    val_id = int(val)
                elif isinstance(val, int) and val > 0:
                    val_id = val
                if val_id:
                    # Skip default_company_id if it matches the current company to avoid
                    # triggering false onchange warning popups (e.g. sale.order _onchange_company_id_warning)
                    if field_name == 'company_id' and val_id == self.env.company.id:
                        continue
                    default_context[f'default_{field_name}'] = val_id
                continue

            if ftype == 'selection':
                if val is not None and val is not False and val != '':
                    default_context[f'default_{field_name}'] = val
                continue

            if ftype in ('integer', 'float', 'monetary'):
                if val is not None and val != "":
                    try:
                        default_context[f'default_{field_name}'] = float(val) if ftype != 'integer' else int(val)
                    except (ValueError, TypeError):
                        pass
                continue

            if ftype == 'boolean':
                default_context[f'default_{field_name}'] = bool(val)
                continue

            if ftype in ('date', 'datetime'):
                if val and str(val).strip():
                    default_context[f'default_{field_name}'] = str(val).strip()
                continue

            if val is not None and val is not False and str(val).strip() != "":
                if field_name == 'name' and self._is_auto_sequence_model(model_name):
                    continue
                default_context[f'default_{field_name}'] = val

        target_description = target_model._description or model_name

        # Ensure account.move opens with correct invoice/bill view and move_type
        if model_name == 'account.move':
            move_type = (
                default_context.get('default_move_type')
                or default_context.get('move_type')
                or (extra_context and (extra_context.get('default_move_type') or extra_context.get('move_type')))
                or (self.env.context.get('default_move_type') or self.env.context.get('move_type'))
                or resolved_vals.get('move_type')
            )
            if not move_type:
                cfg_text = ((self.name or '') + ' ' + (self.model_description or '')).lower()
                if any(w in cfg_text for w in ('bill', 'vendor', 'supplier', 'purchase')):
                    move_type = 'in_invoice'
                elif any(w in cfg_text for w in ('credit note', 'refund')):
                    move_type = 'out_refund'
                else:
                    move_type = 'out_invoice'

            default_context['default_move_type'] = move_type
            default_context['move_type'] = move_type

            # For invoices/bills, ensure line_ids or date fallbacks are mapped to invoice fields
            if move_type != 'entry':
                if 'default_line_ids' in default_context and 'default_invoice_line_ids' not in default_context:
                    default_context['default_invoice_line_ids'] = default_context['default_line_ids']
                if 'default_date' in default_context and 'default_invoice_date' not in default_context:
                    default_context['default_invoice_date'] = default_context['default_date']

            move_type_labels = {
                'out_invoice': _('Customer Invoice'),
                'in_invoice': _('Vendor Bill'),
                'out_refund': _('Customer Credit Note'),
                'in_refund': _('Vendor Credit Note'),
                'out_receipt': _('Sales Receipt'),
                'in_receipt': _('Purchase Receipt'),
                'entry': _('Journal Entry'),
            }
            target_description = move_type_labels.get(move_type, target_description)

        # Inactive currency validation
        if default_context.get('default_currency_id'):
            cur = self.env['res.currency'].sudo().with_context(active_test=False).browse(default_context['default_currency_id'])
            if cur.exists() and not cur.active:
                raise UserError(_(
                    "The 'currency_id' field's currency '%s' is not enabled in the database. "
                    "Please activate it under Accounting > Configuration > Currencies to proceed."
                ) % (cur.name or 'unknown'))

        return {
            'type': 'ir.actions.act_window',
            'name': _('New %s') % target_description,
            'res_model': model_name,
            'res_id': False,
            'views': [[False, 'form']],
            'view_mode': 'form',
            'target': 'current',
            'context': default_context,
        }

    def _clean_extracted_data(self, data):
        """Recursively strip any echoed schema metadata (e.g. {"label": "...", "type": "..."}) and flatten them."""
        if isinstance(data, dict):
            # If the LLM echoed schema definition object for a leaf field: {"label": "Val", "type": "many2one", ...}
            if 'label' in data and ('type' in data or 'relation' in data):
                return data['label']
            return {
                k: self._clean_extracted_data(v)
                for k, v in data.items()
                if k not in ('label', 'type', 'relation', 'help', 'children', 'selection', 'aliases')
            }
        elif isinstance(data, list):
            return [self._clean_extracted_data(item) for item in data]
        return data

    def _clean_raw_response(self, raw_response):
        """Parse raw LLM response text into cleaned JSON dictionary."""
        if not raw_response or not isinstance(raw_response, str):
            return {}
        text = raw_response.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            text = "\n".join(lines).strip()
        try:
            parsed = json.loads(text)
            return self._clean_extracted_data(parsed)
        except Exception as e:
            _logger.warning("Failed to parse LLM JSON response: %s", e)
            return {}

    def _process_pdf_file(self, file_bytes):
        if not pymupdf or not pymupdf4llm:
            _logger.error("pymupdf or pymupdf4llm library is not installed.")
            return ""
        try:
            pdf_file = io.BytesIO(file_bytes)
            with pymupdf.open(stream=pdf_file, filetype='pdf') as doc:
                chunks = pymupdf4llm.to_markdown(doc, page_chunks=True)
                md_text = [chunk.get('text', '') for chunk in chunks if chunk.get('text')]
                if not md_text:
                    # Scanned PDF without embedded text layer: force OCR
                    chunks = pymupdf4llm.to_markdown(doc, page_chunks=True, force_ocr=True)
                    md_text = [chunk.get('text', '') for chunk in chunks if chunk.get('text')]
            return "\n\n".join(md_text)
        except Exception as e:
            _logger.error("PDF processing failed: %s", e)
            return ""

    def _process_image_file(self, file_bytes):
        """Extract markdown text from an image file using OCR."""
        # 1. Primary: PyMuPDF + pymupdf4llm (uses Tesseract OCR with layout awareness)
        if pymupdf and pymupdf4llm:
            try:
                try:
                    doc = pymupdf.open(stream=file_bytes)
                except Exception:
                    # Fallback conversion via PIL for formats not natively opened by PyMuPDF stream (e.g. WEBP)
                    if Image:
                        img = Image.open(io.BytesIO(file_bytes)).convert('RGB')
                        buf = io.BytesIO()
                        img.save(buf, format='PNG')
                        doc = pymupdf.open(stream=buf.getvalue(), filetype='png')
                    else:
                        raise

                md_text = pymupdf4llm.to_markdown(doc, force_ocr=True)
                if md_text and md_text.strip():
                    return md_text.strip()
            except Exception as e:
                _logger.warning("pymupdf4llm image OCR failed: %s, attempting pytesseract fallback", e)

        # 2. Fallback: Direct PIL preprocessing + pytesseract
        try:
            if pytesseract and Image and ImageOps:
                image = Image.open(io.BytesIO(file_bytes)).convert('RGB')
                processed_image = ImageOps.autocontrast(ImageOps.grayscale(image))
                text = pytesseract.image_to_string(processed_image)
                return text.strip() if text else ""
        except Exception as e:
            _logger.error("Image pytesseract fallback failed: %s", e)
            return ""

        return ""

    def _process_excel_file(self, file_bytes):
        """Extract markdown text from an Excel file (.xlsx, .xls) using pandas."""
        if not pd:
            _logger.error("pandas library is not installed.")
            return ""
        try:
            excel_file = io.BytesIO(file_bytes)
            excel_sheets = pd.read_excel(excel_file, sheet_name=None)
            md_sections = []
            for sheet_name, df in excel_sheets.items():
                if df.empty:
                    continue
                df = df.dropna(how='all').dropna(axis=1, how='all')
                if df.empty:
                    continue
                table_md = df.to_markdown(index=False)
                if table_md:
                    md_sections.append(f"### Sheet: {sheet_name}\n\n{table_md}")
            return "\n\n".join(md_sections)
        except Exception as e:
            _logger.error("Excel processing failed: %s", e)
            return ""

    def _process_csv_file(self, file_bytes):
        """Extract markdown text from a CSV file using pandas."""
        if not pd:
            _logger.error("pandas library is not installed.")
            return ""
        try:
            csv_file = io.BytesIO(file_bytes)
            try:
                df = pd.read_csv(csv_file)
            except Exception:
                csv_file.seek(0)
                df = pd.read_csv(csv_file, sep=';')
            if df.empty:
                return ""
            df = df.dropna(how='all').dropna(axis=1, how='all')
            if df.empty:
                return ""
            return df.to_markdown(index=False) or ""
        except Exception as e:
            _logger.error("CSV processing failed: %s", e)
            return ""

    def _prepare_model_fields(self):
        fields_schema = {}
        model_name = self.model_name or (self.model_id.model if self.model_id else False)
        if not model_name or model_name not in self.env:
            return json.dumps(fields_schema)

        model = self.env[model_name]

        if self.field_paths:
            paths = self.field_paths if isinstance(self.field_paths, list) else json.loads(self.field_paths or "[]")
            configs = self.field_configs if isinstance(self.field_configs, dict) else {}
            if configs:
                paths = list(dict.fromkeys(list(paths) + [k for k in configs.keys() if k]))
            for path in paths:
                if not path or not isinstance(path, str):
                    continue
                parts = path.split('.')
                curr_model = model
                curr_dict = fields_schema
                for i, p in enumerate(parts):
                    subpath = '.'.join(parts[:i + 1])
                    sub_conf = configs.get(subpath, {}) if isinstance(configs, dict) else {}
                    if i == len(parts) - 1:
                        # Support common technical field aliases/synonyms
                        if p not in curr_model._fields:
                            if p == 'product_uom_quantity' and 'product_uom_qty' in curr_model._fields:
                                p = 'product_uom_qty'
                            elif p == 'complete_address' and 'contact_address' in curr_model._fields:
                                p = 'contact_address'
                        f = curr_model._fields.get(p)
                        if not f:
                            continue
                        if f.type == 'binary':
                            continue
                        # Never include readonly non-required fields (computed totals, audit fields, status fields)
                        if f.readonly and not f.required:
                            continue
                        # Never include non-stored fields without database column (e.g. product_template_id on lines)
                        if not f.store and f.type not in ('one2many', 'many2many'):
                            continue
                        # Never include reverse Many2one pointing back to parent model in child lines
                        if len(parts) > 1 and f.type == 'many2one' and f.comodel_name == model_name:
                            continue
                        # Never include line-level related shortcut fields
                        if len(parts) > 1 and f.related:
                            continue
                        # Never include technical framework relations (mail chatter, activities, system attachments)
                        if f.relational and f.comodel_name and any(f.comodel_name.startswith(pre) for pre in ('ir.', 'mail.', 'bus.', 'rating.')):
                            continue
                        leaf_entry = {
                            'label': f.string or p,
                            'type': f.type,
                        }
                        if f.type == 'selection' and hasattr(f, 'selection'):
                            sel = f.selection(curr_model) if callable(f.selection) else f.selection
                            leaf_entry['selection'] = dict(sel) if isinstance(sel, (list, tuple)) else {}
                        if f.relational:
                            leaf_entry['relation'] = f.comodel_name
                        if f.help:
                            leaf_entry['help'] = f.help
                        if isinstance(sub_conf, dict) and sub_conf.get('keywords'):
                            leaf_entry['aliases'] = [str(k).strip() for k in sub_conf['keywords'] if str(k).strip()]
                        # Preserve existing children if parent was added or processed before
                        if p in curr_dict and 'children' in curr_dict[p]:
                            leaf_entry['children'] = curr_dict[p]['children']
                        curr_dict[p] = leaf_entry
                    else:
                        # Relational traversal step
                        f = curr_model._fields.get(p)
                        if not f or not f.relational:
                            break
                        rel_name = f.comodel_name
                        if not rel_name or rel_name not in self.env:
                            break
                        if p not in curr_dict:
                            parent_entry = {
                                'label': f.string or p,
                                'type': f.type,
                                'relation': rel_name,
                                'children': {},
                            }
                            if isinstance(sub_conf, dict) and sub_conf.get('keywords'):
                                parent_entry['aliases'] = [str(k).strip() for k in sub_conf['keywords'] if str(k).strip()]
                            curr_dict[p] = parent_entry
                        else:
                            if 'children' not in curr_dict[p]:
                                curr_dict[p]['children'] = {}
                            if isinstance(sub_conf, dict) and sub_conf.get('keywords'):
                                curr_dict[p]['aliases'] = [str(k).strip() for k in sub_conf['keywords'] if str(k).strip()]
                        curr_dict = curr_dict[p]['children']
                        curr_model = self.env[rel_name]

            # Filter out bare one2many fields that have no children (cannot be mapped to line records)
            def _filter_schema(schema_dict):
                filtered = {}
                for k, v in schema_dict.items():
                    if v.get('type') == 'one2many' and not v.get('children'):
                        _logger.warning(
                            "[cyllo_digitization] Omitting bare one2many field '%s' from schema because it has no children defined.",
                            k
                        )
                        continue
                    if 'children' in v:
                        v['children'] = _filter_schema(v['children'])
                    filtered[k] = v
                return filtered

            fields_schema = _filter_schema(fields_schema)

            # Ensure currency_id is present for account.move if on model so currency is always extracted
            if model_name == 'account.move' and 'currency_id' in model._fields and 'currency_id' not in fields_schema:
                cur_f = model._fields['currency_id']
                fields_schema['currency_id'] = {
                    'label': cur_f.string or 'Currency',
                    'type': 'many2one',
                    'relation': 'res.currency',
                    'help': _('Currency of the invoice/bill (e.g. USD, EUR, INR, GBP).'),
                }

            return json.dumps(fields_schema, indent=2)

        return json.dumps(fields_schema, indent=2)

    def _prepare_system_prompt(self):
        return """You are a universal intelligent data extraction engine embedded in an Odoo ERP module.
Your job is to read an extracted document (in Markdown/text format) and accurately map its contents into the fields of a target Odoo model.

You will receive:
1. TARGET MODEL: The technical model name and its functional description (e.g. sale.order, hr.applicant, account.move, res.partner, project.task, fleet.vehicle, crm.lead).
2. FIELD SCHEMA: A JSON object  defining the fields to extract. Each key is the technical field name. Each value provides "label", "type", and optional properties: "help", "selection" (allowed key-value mappings), "relation" (comodel name), "children" (sub-fields for structured relational records), and "aliases" (keywords or labels commonly used in documents for this field).
3. DOCUMENT: The raw or formatted text extracted from the document file.

UNIVERSAL EXTRACTION & SEMANTIC MAPPING RULES
You must understand the context of the TARGET MODEL and MODEL DESCRIPTION to interpret the document correctly. Apply real-world semantic understanding rather than relying strictly on literal label matches:

1. Primary Identifiers & Subject Names (e.g. fields named 'name', 'ref', 'code', 'subject', 'title'):
   - For transactional documents (orders, invoices, bills, quotes, delivery notes, tickets): Extract the primary document or reference number (e.g. Order #, Invoice #, PO #, Quote #, Case #). If no explicit document number exists, use null. Never use an address or header string as the document number.
   - For entity/person documents (job applicants, contacts, employees, partners): Extract the primary person or organization name.
   - For products/assets/equipment: Extract the complete product name/title. If the product includes an internal code or reference (e.g. "[FURN_6666] SoundproofCurtains"), extract the FULL name including the code (do NOT truncate to only "FURN_6666").
   - For tasks/projects/leads: Extract the task summary, opportunity name, or subject line.

2. Contact & Communication Details (Phone, Mobile, Email, Website):
   - Phone and Mobile: In real-world documents, phone numbers are labeled variously as "Phone", "Tel", "Telephone", "Cell", "Mobile", "Contact", "Mob", or appear as standalone formatted numbers (e.g. +1 555-0199). If the schema includes a `mobile` or `phone` field, map any relevant contact/phone number for that party into that field. Do NOT return null merely because the document says "Phone" instead of "Mobile" (or vice versa).
   - Email & Website: Extract any email address or web URL belonging to the relevant entity or person, even if it lacks an explicit "Email:" or "Website:" prefix.

3. Addresses & Locations (e.g. 'street', 'city', 'zip', 'country_id', 'state_id'):
   - Parse physical or mailing addresses into their constituent parts (street, city, state/province, postal/zip code, country) matching the requested schema fields.

4. Dates & Times:
   - Identify the document's dates (e.g. document date, birth date, start/end dates, deadline, validity/expiration date) and map each to the schema field whose label, help, or purpose best corresponds to that date.

5. Identifiers, Registrations & Tax Numbers:
   - Map tax IDs, VAT numbers, GSTIN, TIN, SSN, national ID numbers, registration numbers, or license plates to the corresponding identification fields in the schema.

6. Repeating Lines, Lists & Tabular Data (Fields with 'children'):
   - Many documents contain repeating itemized entries: invoice/order lines, resume work experience/education entries, bill of materials components, packing slip items, task checklists, or timesheet rows.
   - Extract only distinct, billable/actual itemized entries as objects inside the array matching the defined child fields and type rules.
   - Filtering non-item rows: If a row in a table contains only notes, continuations, sub-descriptions (e.g. "Three SeaterSofa with Lounger in Steel GreyColour"), section headers, or empty cells without quantity/price, NEVER create a separate object in the array for it. Either concatenate that text to the previous item's product/description or discard it. Every object in the array must represent a valid, non-empty item.
   - Product fields: When mapping products (e.g. `product_id`, `product_template_id`), extract the complete item name/description as written in the document (e.g. "[FURN_6666] SoundproofCurtains"), NEVER just the isolated code.

7. Inspect the Entire Document:
   - Always examine the ENTIRE document: headers, footers, letterheads, sidebars, metadata blocks, and signatures. Key information (names, reference numbers, contact details, tax IDs, and dates) is frequently placed in header banners or footer lines.

8. Tags, Skills & Categories (Many2many / Lists without children):
   - When mapping tag, skill, or category fields (e.g. `tag_ids`, `categ_ids`), identify relevant keywords, skills, topics, or labels explicitly mentioned in the document and return them as an array of concise strings (e.g. ["Python", "PostgreSQL", "Docker"]).

9. Boilerplate & Unmatched Content:
   - Real-world documents often contain boilerplate terms, regulatory notices, footer disclaimers, or promotional copy. Ignore irrelevant boilerplate and do not force it into unrelated schema fields.

10. Keyword & Label Aliases:
   - When a field provides "aliases" (e.g. ["Billed To", "Customer", "Sold To"]), prioritize text, headers, and values found near or directly matching any of these alias keywords in the document.

TYPE SPECIFICATIONS (Odoo Serialization)
- char / text: Clean string, trimmed.
- integer: Integer number with no decimal point.
- float / monetary: Numeric value using standard "." as decimal separator. Strip currency symbols ($, €, £, ₹), commas, and spaces (e.g. "$1,234.50" -> 1234.5).
- boolean: true or false (or null if undetermined).
- date: "YYYY-MM-DD".
- datetime: "YYYY-MM-DD HH:MM:SS".
- selection: Return ONLY one of the allowed keys from the field's "selection" map (the key, not the display label). Return null if no key matches.
- many2one:
  - If field has NO "children": Return a FLAT STRING containing the direct human-readable name of the related record (e.g. "product_template_id": "Acoustic Bloc Screens (White, S)"). It MUST be a flat string, NEVER a JSON object or dictionary!
  - If field HAS "children": Return a single JSON object containing only those child fields. Return null if the entity is not present.
- one2many:
  - Must have "children": Return an ARRAY OF OBJECTS, one per row/item, using the child field names. Return [] if no rows are present. Do NOT include empty or all-null objects.
- many2many:
  - If field HAS "children": Return an ARRAY OF OBJECTS, one per row/item, using the child field names. Return [] if no rows are present.
  - If field has NO "children" (e.g. tags or categories): Return an array of strings (e.g. ["Python", "Management"]). Return [] if none are present.

OUTPUT FORMAT & SCHEMA INTEGRITY
- Return ONLY a single valid JSON object ready for direct database record creation. No Markdown code fences, no explanations.
- Keys must match the technical field names in FIELD SCHEMA exactly. Never invent new keys.
- CRITICAL: The words "label", "type", "relation", "help", "children", "selection", and "aliases" in FIELD SCHEMA are metadata descriptions for YOU. NEVER output an object containing "label", "type", "relation", or "aliases" in your JSON response!
  - WRONG:
    "product_template_id": {
      "label": "Acoustic Bloc Screens (White, S)",
      "type": "many2one",
      "relation": "product.template"
    }
  - WRONG:
    "product_template_id": {
      "name": "Acoustic Bloc Screens (White, S)"
    }
  - CORRECT:
    "product_template_id": "Acoustic Bloc Screens (White, S)"
- Include every key requested in FIELD SCHEMA. Inside child objects, include every child key.
- If a value cannot be found anywhere in the document, use null (or [] for arrays). Never fabricate or hallucinate information that does not exist in the document.
"""

    def _prepare_user_prompt(self, schema_json, markdown_text):
        clean_text = str(markdown_text or "").strip()
        return f"""TARGET MODEL: {self.model_name} ({self.model_description})

FIELD SCHEMA:
{schema_json}

DOCUMENT:
<document>
{clean_text}
</document>

Return the JSON object now."""

    @api.model
    def get_field_default_info(self, model_name, field_path):
        """
        Check if the field at field_path on model_name has a default value set in code.
        Returns metadata including whether a code default exists, the code default value,
        field type, label, and selection options if applicable.
        """
        res = {
            'has_code_default': False,
            'code_default_value': None,
            'code_default_display': '',
            'field_type': 'char',
            'field_string': field_path,
            'selection_options': [],
            'relation': False,
        }
        if not model_name or model_name not in self.env or not field_path:
            return res

        curr_model = self.env[model_name]
        parts = field_path.split('.')
        for p in parts[:-1]:
            f = curr_model._fields.get(p)
            if not f or not f.relational or not f.comodel_name or f.comodel_name not in self.env:
                return res
            curr_model = self.env[f.comodel_name]

        leaf_name = parts[-1]
        field = curr_model._fields.get(leaf_name)
        if not field:
            return res

        res['field_type'] = field.type
        res['field_string'] = field.string or leaf_name
        res['relation'] = getattr(field, 'comodel_name', False)
        if field.type == 'selection':
            sel = field.selection(curr_model) if callable(field.selection) else field.selection
            if isinstance(sel, (list, tuple)):
                res['selection_options'] = [{'value': k, 'label': str(v)} for k, v in sel]

        has_default = False
        default_val = None

        if field.compute is not None:
            has_default = True
            compute_name = field.compute if isinstance(field.compute, str) else getattr(field.compute, '__name__', 'compute')
            default_val = f"<computed automatically: {compute_name}>"
        elif field.default is not None:
            has_default = True
            try:
                if callable(field.default):
                    default_val = field.default(curr_model)
                else:
                    default_val = field.default
            except Exception:
                default_val = "<dynamic default>"

        # Also check default_get on model
        try:
            with self.env.cr.savepoint():
                defaults = curr_model.default_get([leaf_name])
                if leaf_name in defaults:
                    has_default = True
                    if default_val is None:
                        default_val = defaults[leaf_name]
        except Exception:
            pass

        # String representation for display
        default_display = ''
        if default_val is not None:
            if isinstance(default_val, str) and default_val.startswith('<computed'):
                default_display = 'Computed automatically by system'
            elif hasattr(default_val, 'display_name'):
                default_display = default_val.display_name
            elif hasattr(default_val, 'id'):
                default_display = str(default_val.id)
            elif field.type == 'selection' and res['selection_options']:
                matching = next((opt['label'] for opt in res['selection_options'] if opt['value'] == default_val), None)
                default_display = matching or str(default_val)
            elif isinstance(default_val, bool):
                default_display = 'Yes (True)' if default_val else 'No (False)'
            else:
                default_display = str(default_val)

        res['has_code_default'] = has_default
        res['code_default_value'] = default_val
        res['code_default_display'] = default_display
        return res

    @api.model
    def get_model_required_fields_info(self, model_name):
        """
        Return metadata for all required, stored fields on model_name,
        including whether a default value exists in code (via compute, field.default, or default_get).
        """
        if not model_name or model_name not in self.env:
            return {}

        model = self.env[model_name]
        fields = model._fields

        try:
            with self.env.cr.savepoint():
                defaults = model.default_get(list(fields.keys()))
        except Exception:
            defaults = {}

        res = {}
        for name, field in fields.items():
            if not field.required or not field.store or field.type == 'binary':
                continue
            if field.readonly and not field.required:
                continue

            has_default = False
            default_val = None

            # 1. Computed fields are automatically populated by Odoo's compute methods during record creation
            if field.compute is not None:
                has_default = True

            # 2. Python field.default
            elif field.default is not None:
                has_default = True
                try:
                    if callable(field.default):
                        default_val = field.default(model)
                    else:
                        default_val = field.default
                except Exception:
                    default_val = "<dynamic default>"

            # 3. Model default_get
            if not has_default and name in defaults:
                has_default = True
                if default_val is None:
                    default_val = defaults[name]

            res[name] = {
                'name': name,
                'string': field.string or name,
                'type': field.type,
                'relation': getattr(field, 'comodel_name', False),
                'readonly': field.readonly,
                'has_code_default': has_default,
            }
        return res

    # -------------------------------------------------------------------------
    # Action Methods
    # -------------------------------------------------------------------------
    def action_open_field_config(self, field_path, readonly=False):
        """Open the transient configuration wizard for a specific field path."""
        self.ensure_one()
        if not field_path or not self.model_name or self.model_name not in self.env:
            raise UserError(_("Invalid model or field path."))

        curr_model_name = self.model_name
        curr_model = self.env[curr_model_name]
        parts = field_path.split('.')
        for p in parts[:-1]:
            f = curr_model._fields.get(p)
            if not f or not f.relational or not f.comodel_name or f.comodel_name not in self.env:
                raise UserError(_("Invalid path component '%s' in '%s'.", p, field_path))
            curr_model_name = f.comodel_name
            curr_model = self.env[curr_model_name]

        leaf_name = parts[-1]
        field = curr_model._fields.get(leaf_name)
        if not field:
            raise UserError(_("Field '%s' not found on model '%s'.", leaf_name, curr_model_name))

        # Check code default info
        info = self.get_field_default_info(self.model_name, field_path)
        has_code_default = info.get('has_code_default', False)
        code_default_display = info.get('code_default_display', '')

        relation_model = getattr(field, 'comodel_name', False)
        relation_model_id = False
        if relation_model:
            rel_rec = self.env['ir.model'].sudo().search([('model', '=', relation_model)], limit=1)
            relation_model_id = rel_rec.id if rel_rec else False

        field_rec = self.env['ir.model.fields'].sudo().search([
            ('model', '=', curr_model_name),
            ('name', '=', leaf_name)
        ], limit=1)
        ir_model_field_id = field_rec.id if field_rec else False

        configs = self.field_configs if isinstance(self.field_configs, dict) else {}
        field_conf = configs.get(field_path, {}) if isinstance(configs, dict) else {}
        custom_default = field_conf.get('default_value') if isinstance(field_conf, dict) else None
        existing_keywords = field_conf.get('keywords', []) if isinstance(field_conf, dict) else []
        record_creation_mode = field_conf.get('record_creation_mode', 'ignore') if isinstance(field_conf, dict) else 'ignore'
        if record_creation_mode == 'manual':
            record_creation_mode = 'ignore'

        default_char = False
        default_integer = False
        default_float = False
        default_boolean = False
        default_date = False
        default_datetime = False
        default_selection_id = False
        default_char_selection = False
        default_reference = False

        if custom_default is not None:
            ftype = field.type
            if ftype in ('char', 'text', 'html'):
                default_char = str(custom_default)
            elif ftype == 'integer':
                default_integer = str(custom_default)
            elif ftype in ('float', 'monetary'):
                default_float = str(custom_default)
            elif ftype == 'boolean':
                default_boolean = 'true' if bool(custom_default) else 'false'
            elif ftype == 'date':
                default_date = custom_default
            elif ftype == 'datetime':
                default_datetime = custom_default
            elif ftype == 'selection':
                if ir_model_field_id:
                    sel_rec = self.env['ir.model.fields.selection'].sudo().search([
                        ('field_id', '=', ir_model_field_id),
                        ('value', '=', str(custom_default))
                    ], limit=1)
                    if sel_rec:
                        default_selection_id = sel_rec.id
                    else:
                        default_char_selection = str(custom_default)
                else:
                    default_char_selection = str(custom_default)
            elif ftype in ('many2one', 'many2many') and relation_model:
                rec_id = None
                if isinstance(custom_default, int):
                    rec_id = custom_default
                elif isinstance(custom_default, str) and custom_default.isdigit():
                    rec_id = int(custom_default)
                elif isinstance(custom_default, (list, tuple)) and len(custom_default) > 0:
                    if isinstance(custom_default[0], int) or str(custom_default[0]).isdigit():
                        rec_id = int(custom_default[0])
                elif isinstance(custom_default, dict) and 'id' in custom_default:
                    rec_id = int(custom_default['id'])

                if rec_id and relation_model in self.env:
                    target_rec = self.env[relation_model].browse(rec_id)
                    if target_rec.exists():
                        default_reference = f"{relation_model},{rec_id}"

        # Resolve field-specific keywords
        clean_keywords = []
        if isinstance(existing_keywords, list):
            clean_keywords = [str(kw).strip() for kw in existing_keywords if str(kw).strip()]

        wizard = self.env['cyllo.digitize.field.config'].create({
            'digitize_id': self.id,
            'field_path': field_path,
            'field_label': field.string or leaf_name,
            'field_type': field.type,
            'model_name': curr_model_name,
            'relation_model': relation_model,
            'relation_model_id': relation_model_id,
            'ir_model_field_id': ir_model_field_id,
            'has_code_default': has_code_default,
            'code_default_display': code_default_display,
            'default_char': default_char,
            'default_integer': default_integer,
            'default_float': default_float,
            'default_boolean': default_boolean,
            'default_date': default_date,
            'default_datetime': default_datetime,
            'default_selection_id': default_selection_id,
            'default_char_selection': default_char_selection,
            'default_reference': default_reference,
            'keywords': json.dumps(clean_keywords) if clean_keywords else '[]',
            'record_creation_mode': record_creation_mode or 'ignore',
        })

        view = self.env.ref('cyllo_digitization.view_cyllo_digitize_field_config_form', raise_if_not_found=False)
        ctx = dict(self.env.context)
        ctx['dialog_size'] = 'medium'
        action = {
            'name': _("Configure Field: %s", field.string or leaf_name),
            'type': 'ir.actions.act_window',
            'res_model': 'cyllo.digitize.field.config',
            'res_id': wizard.id,
            'view_mode': 'form',
            'views': [(view.id if view else False, 'form')],
            'target': 'new',
            'context': ctx,
        }
        if readonly:
            action['flags'] = {'mode': 'readonly'}
        return action

    def action_show_field_schema(self):
        self.ensure_one()
        schema_json = self._prepare_model_fields()
        try:
            parsed = json.loads(schema_json)
            field_count = len(parsed) if isinstance(parsed, dict) else 0
        except Exception:
            field_count = 0

        wizard = self.env['cyllo.digitize.field.schema'].create({
            'digitize_id': self.id,
            'name': self.name or self.model_name or '',
            'model_name': self.model_name or (self.model_id.model if self.model_id else ''),
            'field_count': field_count,
            'schema_json': schema_json,
        })
        view = self.env.ref('cyllo_digitization.view_cyllo_digitize_field_schema_form', raise_if_not_found=False)
        ctx = dict(self.env.context)
        ctx['dialog_size'] = 'large'
        return {
            'name': _("Field Schema"),
            'type': 'ir.actions.act_window',
            'res_model': 'cyllo.digitize.field.schema',
            'res_id': wizard.id,
            'view_mode': 'form',
            'views': [(view.id if view else False, 'form')],
            'target': 'new',
            'context': ctx,
        }

    def action_test_email_digitization(self):
        """Open the test email digitization wizard pre-populated with this configuration."""
        self.ensure_one()
        return {
            'name': _("Test Email Digitization"),
            'type': 'ir.actions.act_window',
            'res_model': 'cyllo.digitize.email.test',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_digitize_id': self.id,
                'dialog_size': 'large',
            }
        }

    # -------------------------------------------------------------------------
    # Business Methods
    # -------------------------------------------------------------------------
    def _resolve_extracted_data(self, model_name, extracted_data, schema, prefix=""):
        """Walk the AI-extracted JSON alongside the field schema,
        resolving relational string values to database IDs and pre-populating
        defaults for unextracted fields.

        Returns:
            (resolved_vals, field_meta)
            - resolved_vals: dict suitable for Model.create() (IDs for relationals)
            - field_meta: dict keyed by field_name with per-field metadata
        """
        if not isinstance(extracted_data, dict):
            extracted_data = {}
        if model_name not in self.env:
            return {}, {}

        target_model = self.env[model_name]
        resolved_vals = {}
        field_meta = {}
        simple_types = (
            'char', 'text', 'html', 'integer', 'float',
            'monetary', 'boolean', 'date', 'datetime',
        )

        # Retrieve default values for top-level schema fields
        defaults = {}
        try:
            with self.env.cr.savepoint():
                defaults = target_model.default_get(list(schema.keys()))
        except Exception:
            defaults = {}

        for field_name, field_schema in schema.items():
            ai_value = extracted_data.get(field_name)
            ftype = field_schema.get('type', '')
            field_def = target_model._fields.get(field_name)
            if not field_def:
                continue

            full_path = f"{prefix}{field_name}" if prefix else field_name
            custom_default = None
            record_creation_mode = 'ignore'
            if self.field_configs and isinstance(self.field_configs, dict):
                field_conf = self.field_configs.get(full_path, {})
                if isinstance(field_conf, dict):
                    custom_default = field_conf.get('default_value')
                    record_creation_mode = field_conf.get('record_creation_mode', 'ignore')
                    if record_creation_mode == 'manual':
                        record_creation_mode = 'ignore'

            is_ai_empty = (
                ai_value is None
                or (ai_value is False and ftype != 'boolean')
                or ai_value == ""
                or (isinstance(ai_value, str) and ai_value.strip().lower() in ('null', 'none', 'n/a', 'na', '-', 'undefined'))
            )

            if ftype in simple_types:
                # Special handling for auto-sequenced 'name' field (e.g. sale.order, purchase.order)
                if field_name == 'name' and self._is_auto_sequence_model(model_name):
                    resolved_vals['name'] = _('New')
                    field_meta['name'] = {
                        'label': field_schema.get('label', field_name),
                        'type': ftype,
                        'ai_value': ai_value,
                        'resolved_value': _('New (Auto-generated)'),
                        'status': 'auto',
                        'is_auto_sequence': True,
                        'readonly': True,
                        'help': _('Odoo will automatically generate the sequence number upon creation.'),
                    }
                    # If AI extracted a document reference, populate customer/external reference field
                    if ai_value and str(ai_value).strip() and str(ai_value).strip().lower() not in ('new', '/', 'draft', 'new (auto-generated)'):
                        ref_field = self._get_external_ref_field(model_name)
                        if ref_field and ref_field in target_model._fields:
                            current_ref_meta = field_meta.get(ref_field, {})
                            if not resolved_vals.get(ref_field) or current_ref_meta.get('status') == 'empty':
                                ref_val = str(ai_value).strip()
                                resolved_vals[ref_field] = ref_val
                                field_meta[ref_field] = {
                                    'label': schema.get(ref_field, {}).get('label') or target_model._fields[ref_field].string or ref_field,
                                    'type': 'char',
                                    'ai_value': ai_value,
                                    'resolved_value': ref_val,
                                    'status': 'matched',
                                }
                    continue

                if is_ai_empty:
                    # If this field was already populated (e.g. external ref mapped from auto-sequenced name)
                    if field_name in resolved_vals and resolved_vals[field_name]:
                        continue
                    # 1. Custom configured default from field_configs
                    if custom_default is not None and custom_default != "":
                        dval = custom_default
                        if ftype in ('float', 'monetary'):
                            try:
                                dval = float(custom_default)
                            except (ValueError, TypeError):
                                dval = 0.0
                        elif ftype == 'integer':
                            try:
                                dval = int(custom_default)
                            except (ValueError, TypeError):
                                dval = 0
                        elif ftype == 'boolean':
                            dval = bool(custom_default)
                        resolved_vals[field_name] = dval
                        field_meta[field_name] = {
                            'label': field_schema.get('label', field_name),
                            'type': ftype,
                            'ai_value': None,
                            'resolved_value': dval,
                            'status': 'matched',
                        }
                        continue
                    # 2. Fallback to model default if available
                    if field_name in defaults and defaults[field_name] is not None:
                        dval = defaults[field_name]
                        if hasattr(dval, 'strftime'):
                            dval = dval.strftime('%Y-%m-%d %H:%M:%S' if ftype == 'datetime' else '%Y-%m-%d')
                        resolved_vals[field_name] = dval
                        field_meta[field_name] = {
                            'label': field_schema.get('label', field_name),
                            'type': ftype,
                            'ai_value': None,
                            'resolved_value': dval,
                            'status': 'matched',
                        }
                        continue

                # Parse non-empty ai_value with type fallback to custom default
                resolved_scalar = ai_value
                if ftype in ('float', 'monetary') and ai_value is not None:
                    try:
                        resolved_scalar = float(str(ai_value).replace(',', '').strip())
                    except (ValueError, TypeError):
                        if custom_default is not None and custom_default != "":
                            try:
                                resolved_scalar = float(custom_default)
                            except (ValueError, TypeError):
                                resolved_scalar = 0.0
                elif ftype == 'integer' and ai_value is not None:
                    try:
                        resolved_scalar = int(float(str(ai_value).replace(',', '').strip()))
                    except (ValueError, TypeError):
                        if custom_default is not None and custom_default != "":
                            try:
                                resolved_scalar = int(custom_default)
                            except (ValueError, TypeError):
                                resolved_scalar = 0

                resolved_vals[field_name] = resolved_scalar
                field_meta[field_name] = {
                    'label': field_schema.get('label', field_name),
                    'type': ftype,
                    'ai_value': ai_value,
                    'resolved_value': resolved_scalar,
                    'status': 'matched' if resolved_scalar is not None else 'empty',
                }

            elif ftype == 'selection':
                valid_keys = list((field_schema.get('selection') or {}).keys())
                resolved = ai_value if (ai_value and str(ai_value) in valid_keys) else False
                if not resolved:
                    # 1. Custom configured default from field_configs
                    if custom_default and str(custom_default) in valid_keys:
                        resolved = str(custom_default)
                        resolved_vals[field_name] = resolved
                        field_meta[field_name] = {
                            'label': field_schema.get('label', field_name),
                            'type': 'selection',
                            'selection': field_schema.get('selection', {}),
                            'ai_value': ai_value if not is_ai_empty else None,
                            'resolved_value': resolved,
                            'status': 'matched',
                        }
                        continue
                    # 2. Fallback to model default
                    if field_name in defaults and str(defaults[field_name]) in valid_keys:
                        resolved = str(defaults[field_name])
                        resolved_vals[field_name] = resolved
                        field_meta[field_name] = {
                            'label': field_schema.get('label', field_name),
                            'type': 'selection',
                            'selection': field_schema.get('selection', {}),
                            'ai_value': ai_value if not is_ai_empty else None,
                            'resolved_value': resolved,
                            'status': 'matched',
                        }
                        continue
                resolved_vals[field_name] = resolved
                field_meta[field_name] = {
                    'label': field_schema.get('label', field_name),
                    'type': 'selection',
                    'selection': field_schema.get('selection', {}),
                    'ai_value': ai_value,
                    'resolved_value': resolved,
                    'status': 'matched' if resolved else (
                        'unresolved' if not is_ai_empty else 'empty'
                    ),
                }

            elif ftype == 'many2one':
                comodel = field_schema.get('relation', '')

                def _get_custom_default_rec():
                    if not custom_default or not comodel or comodel not in self.env:
                        return None
                    try:
                        with self.env.cr.savepoint():
                            rec = None
                            if isinstance(custom_default, (int, float)) or (isinstance(custom_default, str) and custom_default.isdigit()):
                                rec = self.env[comodel].browse(int(custom_default))
                            elif isinstance(custom_default, (list, tuple)) and len(custom_default) > 0:
                                first = custom_default[0]
                                if isinstance(first, int) or (isinstance(first, str) and str(first).isdigit()):
                                    rec = self.env[comodel].browse(int(first))
                            elif isinstance(custom_default, dict) and 'id' in custom_default:
                                rec = self.env[comodel].browse(int(custom_default['id']))
                            elif isinstance(custom_default, str):
                                if ',' in custom_default and custom_default.split(',')[1].isdigit():
                                    rec = self.env[comodel].browse(int(custom_default.split(',')[1]))
                                else:
                                    rec = self.env[comodel].search([('display_name', '=', custom_default)], limit=1)
                            if rec and rec.exists():
                                return rec
                    except Exception:
                        pass
                    return None

                if 'children' in field_schema and isinstance(ai_value, dict):
                    # Many2one with sub-fields: try to match by name-like child
                    search_val = (
                        ai_value.get('name')
                        or ai_value.get('display_name')
                        or next(
                            (v for v in ai_value.values()
                             if isinstance(v, str) and v.strip()),
                            None
                        )
                    )
                    result = (
                        self._resolve_many2one(comodel, search_val, field_name=field_name)
                        if search_val
                        else {'id': False, 'resolved_name': None, 'status': 'empty'}
                    )
                    if result.get('id'):
                        resolved_vals[field_name] = result['id']
                        field_meta[field_name] = {
                            'label': field_schema.get('label', field_name),
                            'type': 'many2one',
                            'comodel': comodel,
                            'has_children': True,
                            'child_values': ai_value,
                            'ai_value': search_val,
                            'record_creation_mode': record_creation_mode,
                            'blocked': False,
                            **result,
                        }
                    else:
                        rec = _get_custom_default_rec()
                        if rec:
                            resolved_vals[field_name] = rec.id
                            field_meta[field_name] = {
                                'label': field_schema.get('label', field_name),
                                'type': 'many2one',
                                'comodel': comodel,
                                'id': rec.id,
                                'resolved_name': rec.display_name,
                                'status': 'matched',
                                'has_children': True,
                                'child_values': ai_value,
                                'ai_value': search_val,
                                'record_creation_mode': record_creation_mode,
                                'blocked': False,
                            }
                        else:
                            resolved_vals[field_name] = False
                            field_meta[field_name] = {
                                'label': field_schema.get('label', field_name),
                                'type': 'many2one',
                                'comodel': comodel,
                                'has_children': True,
                                'child_values': ai_value,
                                'ai_value': search_val,
                                'record_creation_mode': record_creation_mode,
                                'blocked': (record_creation_mode == 'cancel'),
                                **result,
                            }
                else:
                    # Flat string → name_search
                    matched = False
                    if not is_ai_empty:
                        result = self._resolve_many2one(comodel, ai_value, field_name=field_name)
                        if result.get('id'):
                            resolved_vals[field_name] = result['id']
                            field_meta[field_name] = {
                                'label': field_schema.get('label', field_name),
                                'type': 'many2one',
                                'comodel': comodel,
                                'ai_value': ai_value,
                                'record_creation_mode': record_creation_mode,
                                'blocked': False,
                                **result,
                            }
                            matched = True

                    if not matched:
                        # 1. Custom configured default from field_configs
                        rec = _get_custom_default_rec()
                        if rec:
                            resolved_vals[field_name] = rec.id
                            field_meta[field_name] = {
                                'label': field_schema.get('label', field_name),
                                'type': 'many2one',
                                'comodel': comodel,
                                'id': rec.id,
                                'resolved_name': rec.display_name,
                                'status': 'matched',
                                'ai_value': ai_value if not is_ai_empty else None,
                                'ai_text': str(ai_value).strip() if not is_ai_empty else None,
                                'record_creation_mode': record_creation_mode,
                                'blocked': False,
                            }
                            continue

                        # 2. If ai_value was extracted but unresolved
                        if not is_ai_empty:
                            result = self._resolve_many2one(comodel, ai_value, field_name=field_name)
                            resolved_vals[field_name] = False
                            field_meta[field_name] = {
                                'label': field_schema.get('label', field_name),
                                'type': 'many2one',
                                'comodel': comodel,
                                'ai_value': ai_value,
                                'record_creation_mode': record_creation_mode,
                                'blocked': (record_creation_mode == 'cancel'),
                                **result,
                            }
                            continue

                        # 3. Check model default
                        def_id = defaults.get(field_name)
                        if def_id and comodel and comodel in self.env:
                            try:
                                with self.env.cr.savepoint():
                                    rec = self.env[comodel].browse(def_id)
                                    if rec.exists():
                                        resolved_vals[field_name] = rec.id
                                        field_meta[field_name] = {
                                            'label': field_schema.get('label', field_name),
                                            'type': 'many2one',
                                            'comodel': comodel,
                                            'id': rec.id,
                                            'resolved_name': rec.display_name,
                                            'status': 'matched',
                                            'ai_value': None,
                                            'record_creation_mode': record_creation_mode,
                                            'blocked': False,
                                        }
                                        continue
                            except Exception:
                                pass

                        resolved_vals[field_name] = False
                        field_meta[field_name] = {
                            'label': field_schema.get('label', field_name),
                            'type': 'many2one',
                            'comodel': comodel,
                            'ai_value': None,
                            'id': False,
                            'resolved_name': None,
                            'status': 'empty',
                            'record_creation_mode': record_creation_mode,
                            'blocked': (record_creation_mode == 'cancel'),
                        }

            elif ftype == 'one2many' and 'children' in field_schema:
                lines_data = ai_value if isinstance(ai_value, list) else []
                comodel = field_schema.get('relation', '')
                children_schema = field_schema.get('children', {})
                resolved_lines = []
                lines_meta = []
                for line in lines_data:
                    if not isinstance(line, dict):
                        continue
                    child_resolved, child_meta = self._resolve_extracted_data(
                        comodel, line, children_schema, prefix=f"{prefix}{field_name}."
                    )
                    if child_resolved:
                        resolved_lines.append(child_resolved)
                        lines_meta.append(child_meta)

                resolved_vals[field_name] = resolved_lines
                field_meta[field_name] = {
                    'label': field_schema.get('label', field_name),
                    'type': 'one2many',
                    'comodel': comodel,
                    'children_schema': {
                        k: {
                            'label': v.get('label', k),
                            'type': v.get('type', 'char'),
                            'comodel': v.get('relation', ''),
                            'selection': v.get('selection', {}),
                        }
                        for k, v in children_schema.items()
                    },
                    'lines': lines_meta,
                }

            elif ftype == 'many2many':
                comodel = field_schema.get('relation', '')
                if 'children' in field_schema and isinstance(ai_value, list):
                    # Structured many2many with sub-fields
                    children_schema = field_schema.get('children', {})
                    resolved_items = []
                    items_meta = []
                    for item in ai_value:
                        if not isinstance(item, dict):
                            continue
                        item_resolved, item_meta = self._resolve_extracted_data(
                            comodel, item, children_schema, prefix=f"{prefix}{field_name}."
                        )
                        if item_resolved:
                            resolved_items.append(item_resolved)
                            items_meta.append(item_meta)
                    resolved_vals[field_name] = resolved_items
                    field_meta[field_name] = {
                        'label': field_schema.get('label', field_name),
                        'type': 'many2many',
                        'comodel': comodel,
                        'has_children': True,
                        'children_schema': {
                            k: {
                                'label': v.get('label', k),
                                'type': v.get('type', 'char'),
                                'comodel': v.get('relation', ''),
                            }
                            for k, v in children_schema.items()
                        },
                        'items': items_meta,
                    }
                else:
                    # Tag-style: ["Python", "Docker"]
                    tags = ai_value if isinstance(ai_value, list) else []
                    resolved_ids, tag_meta = self._resolve_many2many_tags(
                        comodel, tags
                    )
                    if not resolved_ids and custom_default and comodel and comodel in self.env:
                        try:
                            with self.env.cr.savepoint():
                                c_ids = []
                                if isinstance(custom_default, (int, float)):
                                    c_ids = [int(custom_default)]
                                elif isinstance(custom_default, (list, tuple)):
                                    for item in custom_default:
                                        if isinstance(item, (list, tuple)) and item:
                                            c_ids.append(int(item[0]))
                                        elif isinstance(item, int) or (isinstance(item, str) and item.isdigit()):
                                            c_ids.append(int(item))
                                elif isinstance(custom_default, str) and custom_default.isdigit():
                                    c_ids = [int(custom_default)]
                                recs = self.env[comodel].browse(c_ids).exists()
                                if recs:
                                    resolved_ids = recs.ids
                                    tag_meta = [{'id': r.id, 'resolved_id': r.id, 'resolved_name': r.display_name, 'ai_value': r.display_name, 'status': 'matched', 'name': r.display_name} for r in recs]
                        except Exception:
                            pass
                    resolved_vals[field_name] = resolved_ids
                    is_m2m_blocked = (
                        record_creation_mode == 'cancel'
                        and (not resolved_ids or any(t.get('status') == 'unresolved' for t in tag_meta))
                    )
                    field_meta[field_name] = {
                        'label': field_schema.get('label', field_name),
                        'type': 'many2many',
                        'comodel': comodel,
                        'tags': tag_meta,
                        'record_creation_mode': record_creation_mode,
                        'blocked': is_m2m_blocked,
                    }

        # Smart partner address resolution for sales/invoicing models
        partner_id = resolved_vals.get('partner_id')
        if partner_id and isinstance(partner_id, int) and 'res.partner' in self.env:
            try:
                with self.env.cr.savepoint():
                    partner = self.env['res.partner'].browse(partner_id)
                    if partner.exists():
                        addr = partner.address_get(['delivery', 'invoice'])
                        for addr_field, addr_key in [('partner_shipping_id', 'delivery'), ('partner_invoice_id', 'invoice')]:
                            if addr_field in schema:
                                current_meta = field_meta.get(addr_field, {})
                                if not resolved_vals.get(addr_field) or current_meta.get('status') == 'empty':
                                    target_id = addr.get(addr_key)
                                    if target_id:
                                        target_rec = self.env['res.partner'].browse(target_id)
                                        resolved_vals[addr_field] = target_id
                                        field_meta[addr_field] = {
                                            'label': schema[addr_field].get('label', addr_field),
                                            'type': 'many2one',
                                            'comodel': 'res.partner',
                                            'id': target_id,
                                            'resolved_name': target_rec.display_name,
                                            'status': 'matched',
                                            'ai_value': None,
                                        }
            except Exception:
                pass

        return resolved_vals, field_meta

    def _resolve_many2one(self, comodel_name, value, field_name=False):
        """Attempt to match a string value to an existing record via name_search.

        Returns a dict with resolution metadata:
            id, resolved_name, status, ai_text, suggestions
        """
        if not value or not comodel_name or comodel_name not in self.env:
            return {'id': False, 'resolved_name': None, 'status': 'empty'}

        value_str = str(value).strip()
        if not value_str:
            return {'id': False, 'resolved_name': None, 'status': 'empty'}

        target_company = self.company_id or self.env.company

        # Special handling for res.currency (support symbol/name mappings and check active status)
        if comodel_name == 'res.currency':
            cur_model = self.env['res.currency'].sudo().with_context(active_test=False)
            clean_val = value_str.strip()

            currency_map = {
                '₹': 'INR', 'rs': 'INR', 'rs.': 'INR', 'inr': 'INR', 'rupees': 'INR', 'rupee': 'INR', 'indian rupee': 'INR',
                '$': 'USD', 'usd': 'USD', 'us dollar': 'USD', 'dollar': 'USD',
                '€': 'EUR', 'eur': 'EUR', 'euro': 'EUR',
                '£': 'GBP', 'gbp': 'GBP', 'pound': 'GBP', 'british pound': 'GBP',
                '¥': 'JPY', 'jpy': 'JPY', 'yen': 'JPY',
                'cny': 'CNY', 'rmb': 'CNY', 'yuan': 'CNY',
                'a$': 'AUD', 'aud': 'AUD', 'australian dollar': 'AUD',
                'c$': 'CAD', 'cad': 'CAD', 'canadian dollar': 'CAD',
                'chf': 'CHF', 'swiss franc': 'CHF',
                'aed': 'AED', 'dirham': 'AED',
                'sar': 'SAR', 'riyal': 'SAR',
                'sgd': 'SGD', 's$': 'SGD', 'singapore dollar': 'SGD',
                'kwd': 'KWD', 'kuwaiti dinar': 'KWD',
                'bhd': 'BHD', 'bahraini dinar': 'BHD',
                'omr': 'OMR', 'omani rial': 'OMR',
                'qar': 'QAR', 'qatari riyal': 'QAR',
                'nzd': 'NZD', 'nz$': 'NZD',
                'brl': 'BRL', 'r$': 'BRL',
                'rub': 'RUB', 'ruble': 'RUB', '₽': 'RUB',
                'krw': 'KRW', 'won': 'KRW', '₩': 'KRW',
                'try': 'TRY', 'lira': 'TRY', '₺': 'TRY',
                'zar': 'ZAR', 'rand': 'ZAR',
            }

            normalized_code = currency_map.get(clean_val.lower(), clean_val.upper())

            # 1. Search by ISO 3-letter code (e.g. INR, USD, EUR)
            currency = cur_model.search([('name', '=ilike', normalized_code)], limit=1)
            # 2. Search by symbol (e.g. ₹, $, €)
            if not currency:
                currency = cur_model.search([('symbol', '=', clean_val)], limit=1)
            # 3. Search by full name (e.g. Indian Rupee)
            if not currency:
                currency = cur_model.search([('full_name', '=ilike', clean_val)], limit=1)
            # 4. Standard name_search with active_test=False
            if not currency:
                try:
                    res = cur_model.name_search(clean_val, limit=1)
                    if res:
                        currency = cur_model.browse(res[0][0])
                except Exception:
                    pass

            if currency:
                fname = field_name or 'currency_id'
                if not currency.active:
                    raise UserError(_(
                        "The '%s' field's currency '%s' is not enabled in the database. "
                        "Please activate it under Accounting > Configuration > Currencies to proceed."
                    ) % (fname, currency.name or clean_val))
                return {
                    'id': currency.id,
                    'resolved_name': currency.display_name,
                    'status': 'matched',
                }
            elif clean_val:
                fname = field_name or 'currency_id'
                raise UserError(_(
                    "The currency '%s' for field '%s' was not found or recognized in the database."
                ) % (clean_val, fname))

        try:
            comodel = self.env[comodel_name].sudo().with_company(target_company)
        except Exception:
            return {
                'id': False, 'resolved_name': None,
                'ai_text': value_str, 'status': 'unresolved',
            }

        search_domain = [('company_id', 'in', [False, target_company.id])] if 'company_id' in comodel._fields else []

        # 1. name_search (respects _rec_name, name_search overrides)
        results = []
        try:
            with self.env.cr.savepoint():
                results = comodel.name_search(value_str, args=search_domain, limit=10)
        except Exception:
            results = []

        if results:
            # Exact case-insensitive match gets priority
            for rec_id, rec_name in results:
                if rec_name.strip().lower() == value_str.lower():
                    return {
                        'id': rec_id,
                        'resolved_name': rec_name,
                        'status': 'matched',
                    }
            # Best partial match (first result from name_search ranking)
            return {
                'id': results[0][0],
                'resolved_name': results[0][1],
                'ai_text': value_str,
                'status': 'partial',
                'suggestions': [
                    {'id': r[0], 'name': r[1]} for r in results[:5]
                ],
            }

        # 2. Fallback: direct ilike search on 'name' field
        if 'name' in comodel._fields:
            try:
                with self.env.cr.savepoint():
                    search_dom = [('name', '=ilike', value_str)] + search_domain
                    rec = comodel.search(
                        search_dom, limit=1
                    )
                    if rec:
                        return {
                            'id': rec.id,
                            'resolved_name': rec.display_name,
                            'status': 'matched',
                        }
            except Exception:
                pass

        return {
            'id': False,
            'resolved_name': None,
            'ai_text': value_str,
            'status': 'unresolved',
        }

    def _resolve_many2many_tags(self, comodel_name, tag_names):
        """Resolve a list of tag name strings to record IDs.

        Returns:
            (resolved_ids, tag_meta)
        """
        resolved_ids = []
        tag_meta = []
        if not comodel_name or comodel_name not in self.env:
            return resolved_ids, tag_meta

        target_company = self.company_id or self.env.company
        comodel = self.env[comodel_name].sudo().with_company(target_company)
        search_domain = [('company_id', 'in', [False, target_company.id])] if 'company_id' in comodel._fields else []
        for tag_name in tag_names:
            if not tag_name:
                continue
            name_str = str(tag_name).strip()
            results = []
            try:
                with self.env.cr.savepoint():
                    results = comodel.name_search(name_str, args=search_domain, limit=1)
            except Exception:
                results = []

            if results:
                resolved_ids.append(results[0][0])
                tag_meta.append({
                    'ai_value': name_str,
                    'resolved_id': results[0][0],
                    'resolved_name': results[0][1],
                    'status': 'matched',
                })
            else:
                tag_meta.append({
                    'ai_value': name_str,
                    'resolved_id': False,
                    'resolved_name': None,
                    'status': 'unresolved',
                })

        return resolved_ids, tag_meta

    def _is_auto_sequence_model(self, model_name):
        """Check if the given model generates an automatic sequence for its 'name' field."""
        if not model_name or model_name not in self.env:
            return False
        # Known models with automatic sequences for 'name'
        if model_name in (
            'sale.order', 'purchase.order', 'stock.picking',
            'account.move', 'account.payment', 'mrp.production', 'repair.order',
            'pos.order', 'stock.scrap', 'stock.landed.cost', 'purchase.requisition',
            'hr.expense',
        ):
            return True
        target_model = self.env[model_name]
        # Check if model inherits sequence.mixin (e.g. account.move, custom journal entries)
        if 'sequence.mixin' in self.env:
            try:
                if isinstance(target_model, type(self.env['sequence.mixin'])):
                    return True
            except Exception:
                pass
        # Check if model delegates to account.move (e.g. account.payment)
        if getattr(target_model, '_inherits', None) and 'account.move' in target_model._inherits:
            return True
        try:
            if self.env['ir.sequence'].sudo().search_count([('code', '=', model_name)]) > 0:
                return True
        except Exception:
            pass
        f = target_model._fields.get('name')
        if f:
            if callable(f.default):
                try:
                    val = f.default(target_model)
                    if val in ('New', '/', 'Draft', _('New')):
                        return True
                except Exception:
                    pass
            elif f.default in ('New', '/', 'Draft'):
                return True
        return False

    def _get_external_ref_field(self, model_name):
        """Return the field name on the model that stores customer/vendor/external references."""
        if not model_name or model_name not in self.env:
            return None
        target_model = self.env[model_name]
        for candidate in ('client_order_ref', 'partner_ref', 'ref', 'origin', 'reference'):
            if candidate in target_model._fields:
                return candidate
        return None

    def _get_identity_fields(self, model_name, resolved_vals):
        """Return an ordered list of field names that together form
        a 'natural key' for duplicate detection on the given model.
        Only returns fields that carry a non-empty resolved value."""
        if model_name not in self.env:
            return []

        target_model = self.env[model_name]
        candidates = []

        # Priority 1: Explicit reference / external-ID fields
        ref_fields = [
            'ref', 'partner_ref', 'client_order_ref',
            'supplier_invoice_number', 'default_code', 'barcode',
            'internal_reference',
        ]
        for f in ref_fields:
            if f in target_model._fields and resolved_vals.get(f):
                candidates.append(f)

        # Priority 2: Unique identifiers
        for f in ('vat', 'email', 'email_from'):
            if f in target_model._fields and resolved_vals.get(f):
                candidates.append(f)

        # Priority 3: Relational anchor (partner on transactional models)
        if 'partner_id' in target_model._fields and resolved_vals.get('partner_id'):
            candidates.append('partner_id')

        # Priority 4: Date fields (transactional models)
        for f in ('invoice_date', 'date_order', 'date', 'date_done'):
            if f in target_model._fields and resolved_vals.get(f):
                candidates.append(f)

        # Priority 5: Name (only if no stronger signal and not auto-sequenced placeholder)
        if not candidates:
            for f in ('name', 'partner_name'):
                if f in target_model._fields and resolved_vals.get(f):
                    val = str(resolved_vals.get(f, '')).strip().lower()
                    if val in ('new', '/', 'draft', 'new (auto-generated)'):
                        continue
                    candidates.append(f)

        return candidates

    def _find_duplicate(self, model_name, resolved_vals):
        """Check if a similar record already exists.

        Returns a dict:
            {'found': bool, 'record_id': int, 'record_name': str, 'match_fields': list}
        """
        if not model_name or model_name not in self.env:
            return {'found': False}

        target_model = self.env[model_name]
        identity_fields = self._get_identity_fields(model_name, resolved_vals)

        domain = []
        matched_on = []
        for fname in identity_fields:
            val = resolved_vals.get(fname)
            if val and not isinstance(val, (list, dict)):
                domain.append((fname, '=', val))
                matched_on.append(fname)

        # Need at least 2 identity signals for a reliable duplicate check
        if len(domain) < 2:
            return {'found': False}

        try:
            with self.env.cr.savepoint():
                existing = target_model.search(domain, limit=1)
        except Exception:
            return {'found': False}

        if existing:
            return {
                'found': True,
                'record_id': existing.id,
                'record_name': existing.display_name,
                'match_fields': matched_on,
            }
        return {'found': False}

    def create_record(self, **kwargs):
        """Create the final record from resolved values and creation flags.

        Params (via kwargs):
            config_id: int — the cyllo.digitize configuration record ID
            final_vals: dict — resolved field values
            create_flags: dict — {field_name: ai_text_or_child_vals}
                          for unresolved many2one fields to create
            line_create_flags: dict — {"field.idx.child": ai_text}
                               for unresolved many2one inside one2many lines
        """
        config_id = kwargs.get('config_id')
        if config_id:
            self = self.browse(int(config_id))

        raw_final_vals = kwargs.get('final_vals', {})
        create_flags = kwargs.get('create_flags', {})
        line_create_flags = kwargs.get('line_create_flags', {})
        tag_create_flags = kwargs.get('tag_create_flags', {})

        model_name = self.model_name
        if not model_name or model_name not in self.env:
            return {'status': 'error', 'message': _('Invalid model configuration.')}

        target_model = self.env[model_name]
        schema = json.loads(self._prepare_model_fields())
        configs = self.field_configs if isinstance(self.field_configs, dict) else {}

        # Strip create flags for fields configured with 'ignore' mode (skip creating, keep empty)
        for path, fconf in configs.items():
            if not isinstance(fconf, dict) or fconf.get('record_creation_mode') not in ('ignore', 'manual'):
                continue
            parts = path.split('.')
            if len(parts) == 1:
                fname = parts[0]
                create_flags.pop(fname, None)
                tag_create_flags.pop(fname, None)
                if fname in raw_final_vals and not (isinstance(raw_final_vals[fname], int) and raw_final_vals[fname] > 0):
                    raw_final_vals[fname] = False
            elif len(parts) == 2:
                p_name, c_name = parts[0], parts[1]
                keys_to_remove = [k for k in list(line_create_flags.keys()) if k.startswith(f"{p_name}.") and k.endswith(f".{c_name}")]
                for k in keys_to_remove:
                    line_create_flags.pop(k, None)

        # 1. Handle top-level "Create" flags for unresolved relationals (each in a savepoint)
        for field_name, create_data in create_flags.items():
            field_schema = schema.get(field_name, {})
            comodel = field_schema.get('relation')
            if not comodel or comodel not in self.env or not create_data:
                continue
            try:
                with self.env.cr.savepoint():
                    if isinstance(create_data, dict):
                        # Many2one with children — create with full child values
                        new_record = self.env[comodel].create(create_data)
                        raw_final_vals[field_name] = new_record.id
                    else:
                        # Simple many2one — name_create
                        new_id = self.env[comodel].name_create(
                            str(create_data).strip()
                        )[0]
                        raw_final_vals[field_name] = new_id
            except Exception as e:
                _logger.warning(
                    "[cyllo_digitization] Create for %s='%s' failed: %s",
                    field_name, create_data, e
                )

        # 1b. Handle many2many tag creation flags
        for field_name, tags_to_create in tag_create_flags.items():
            field_schema = schema.get(field_name, {})
            comodel = field_schema.get('relation')
            if not comodel or comodel not in self.env or not tags_to_create:
                continue
            if field_name not in raw_final_vals or not isinstance(raw_final_vals[field_name], list):
                raw_final_vals[field_name] = []
            for tag_text in tags_to_create:
                if not tag_text or not str(tag_text).strip():
                    continue
                try:
                    with self.env.cr.savepoint():
                        new_id = self.env[comodel].name_create(str(tag_text).strip())[0]
                        if new_id not in raw_final_vals[field_name]:
                            raw_final_vals[field_name].append(new_id)
                except Exception as e:
                    _logger.warning(
                        "[cyllo_digitization] Tag create for %s='%s' failed: %s",
                        field_name, tag_text, e
                    )

        # 2. Process one2many: apply line-level create flags, sanitize lines, and convert to command tuples
        for field_name, field_schema in schema.items():
            if field_schema.get('type') != 'one2many' or field_name not in raw_final_vals:
                continue
            lines = raw_final_vals[field_name]
            if not isinstance(lines, list):
                continue

            comodel = field_schema.get('relation')
            line_model = self.env[comodel] if comodel and comodel in self.env else None
            children_schema = field_schema.get('children', {})
            command_list = []

            for i, line in enumerate(lines):
                if not isinstance(line, dict):
                    continue
                line_data = dict(line)

                # Apply line-level create flags
                for child_field, child_schema in children_schema.items():
                    flag_key = f"{field_name}.{i}.{child_field}"
                    if flag_key not in line_create_flags:
                        continue
                    child_comodel = child_schema.get('relation')
                    ai_text = line_create_flags[flag_key]
                    if child_comodel and child_comodel in self.env and ai_text:
                        try:
                            with self.env.cr.savepoint():
                                new_id = self.env[child_comodel].name_create(
                                    str(ai_text).strip()
                                )[0]
                                line_data[child_field] = new_id
                        except Exception as e:
                            _logger.warning(
                                "[cyllo_digitization] Line create for %s='%s' failed: %s",
                                flag_key, ai_text, e
                            )

                if line_model is not None:
                    # Strip reverse relation pointing back to parent (e.g. order_id)
                    for f_name, f_def in line_model._fields.items():
                        if f_def.type == 'many2one' and f_def.comodel_name == model_name:
                            line_data.pop(f_name, None)

                    # Clean and type-coerce line fields
                    cleaned_line = {}
                    for k, v in line_data.items():
                        f_def = line_model._fields.get(k)
                        if not f_def:
                            continue
                        if f_def.type == 'many2one':
                            if v and str(v).isdigit() and int(v) > 0:
                                cleaned_line[k] = int(v)
                            elif isinstance(v, int) and v > 0:
                                cleaned_line[k] = v
                            # Falsy M2O is intentionally omitted so defaults/computes work
                        elif f_def.type in ('integer', 'float', 'monetary'):
                            if v is not None and v != "":
                                try:
                                    cleaned_line[k] = float(v) if f_def.type != 'integer' else int(v)
                                except (ValueError, TypeError):
                                    pass
                        elif f_def.type == 'boolean':
                            cleaned_line[k] = bool(v)
                        elif f_def.type == 'many2many':
                            if isinstance(v, list):
                                m2m_ids = [int(x) for x in v if str(x).isdigit() and int(x) > 0]
                                if m2m_ids:
                                    cleaned_line[k] = [(6, 0, m2m_ids)]
                        elif v is not None and v is not False and str(v).strip() != "":
                            cleaned_line[k] = v

                    # Model-specific line helpers: e.g. product_template_id -> product_id & uom
                    if 'product_template_id' in cleaned_line and 'product.template' in self.env:
                        tmpl_id = cleaned_line.get('product_template_id')
                        if tmpl_id:
                            try:
                                tmpl = self.env['product.template'].browse(int(tmpl_id))
                                if tmpl.exists():
                                    var = tmpl.product_variant_id or (tmpl.product_variant_ids and tmpl.product_variant_ids[0])
                                    if var and ('product_id' not in cleaned_line or not cleaned_line['product_id']):
                                        cleaned_line['product_id'] = var.id
                            except Exception:
                                pass

                    # Auto-fill UoM & Name if product_id is present
                    if 'product_id' in cleaned_line and cleaned_line['product_id'] and 'product.product' in self.env:
                        try:
                            prod = self.env['product.product'].browse(int(cleaned_line['product_id']))
                            if prod.exists():
                                for uom_f in ('product_uom', 'product_uom_id'):
                                    if uom_f in line_model._fields and not cleaned_line.get(uom_f) and prod.uom_id:
                                        cleaned_line[uom_f] = prod.uom_id.id
                                if 'name' in line_model._fields and not cleaned_line.get('name'):
                                    cleaned_line['name'] = prod.display_name or prod.name or 'Line'
                        except Exception:
                            pass

                    command_list.append((0, 0, cleaned_line))
                else:
                    command_list.append((0, 0, line_data))

            raw_final_vals[field_name] = command_list

        # 3. Convert many2many ID lists to command tuples
        for field_name, field_schema in schema.items():
            if field_schema.get('type') != 'many2many' or field_name not in raw_final_vals:
                continue
            val = raw_final_vals[field_name]
            if isinstance(val, list):
                ids = [int(x) for x in val if str(x).isdigit() and int(x) > 0]
                if ids:
                    raw_final_vals[field_name] = [(6, 0, ids)]
                else:
                    raw_final_vals.pop(field_name, None)

        # 4. Clean and sanitize top-level final_vals
        final_vals = {}
        for field_name, val in raw_final_vals.items():
            f_def = target_model._fields.get(field_name)
            if not f_def:
                continue

            ftype = f_def.type

            if ftype in ('one2many', 'many2many'):
                if isinstance(val, list) and val:
                    final_vals[field_name] = val
                continue

            if ftype == 'many2one':
                if val:
                    if str(val).isdigit() and int(val) > 0:
                        final_vals[field_name] = int(val)
                    elif isinstance(val, int) and val > 0:
                        final_vals[field_name] = val
                # Falsy M2O is intentionally omitted so model defaults and computes run cleanly
                continue

            if ftype == 'selection':
                if val is not None and val is not False and val != '':
                    final_vals[field_name] = val
                continue

            if ftype in ('integer', 'float', 'monetary'):
                if val is not None and val != "":
                    try:
                        final_vals[field_name] = float(val) if ftype != 'integer' else int(val)
                    except (ValueError, TypeError):
                        pass
                continue

            if ftype == 'boolean':
                final_vals[field_name] = bool(val)
                continue

            if ftype in ('date', 'datetime'):
                if val and str(val).strip():
                    final_vals[field_name] = str(val).strip()
                continue

            if val is not None and val is not False and str(val).strip() != "":
                final_vals[field_name] = val

        # For auto-sequenced models (e.g. sale.order, purchase.order), Odoo automatically generates
        # the record name/sequence. Never override 'name' with an extracted or placeholder string.
        if self._is_auto_sequence_model(model_name):
            # Omit 'name' from final_vals so target_model.create() runs its native sequence logic
            final_vals.pop('name', None)

        # Multi-company: ensure target record's company matches config if specified
        if self.company_id and 'company_id' in target_model._fields:
            final_vals.setdefault('company_id', self.company_id.id)

        # For account.move, ensure move_type is populated and invoice fields are mapped
        if model_name == 'account.move' and 'move_type' not in final_vals:
            move_type = self.env.context.get('default_move_type') or self.env.context.get('move_type')
            if not move_type:
                cfg_text = ((self.name or '') + ' ' + (self.model_description or '')).lower()
                if any(w in cfg_text for w in ('bill', 'vendor', 'supplier', 'purchase')):
                    move_type = 'in_invoice'
                elif any(w in cfg_text for w in ('credit note', 'refund')):
                    move_type = 'out_refund'
                else:
                    move_type = 'out_invoice'
            final_vals['move_type'] = move_type

            if move_type != 'entry':
                if 'line_ids' in final_vals and 'invoice_line_ids' not in final_vals:
                    final_vals['invoice_line_ids'] = final_vals.pop('line_ids')
                if 'date' in final_vals and 'invoice_date' not in final_vals:
                    final_vals['invoice_date'] = final_vals.pop('date')

        # Inactive currency validation
        if final_vals.get('currency_id'):
            cur = self.env['res.currency'].sudo().with_context(active_test=False).browse(final_vals['currency_id'])
            if cur.exists() and not cur.active:
                raise UserError(_(
                    "The 'currency_id' field's currency '%s' is not enabled in the database. "
                    "Please activate it under Accounting > Configuration > Currencies to proceed."
                ) % (cur.name or 'unknown'))

        # Check 'cancel' mode: block record creation if any field configured with 'cancel' is missing or not matched
        for path, fconf in configs.items():
            if not isinstance(fconf, dict) or fconf.get('record_creation_mode') != 'cancel':
                continue

            parts = path.split('.')
            if len(parts) == 1:
                fname = parts[0]
                fschema = schema.get(fname, {})
                ftype = fschema.get('type')
                flabel = fschema.get('label') or fname

                if ftype == 'many2one':
                    val = final_vals.get(fname)
                    comodel = fschema.get('relation')
                    has_record = False
                    if val and comodel and comodel in self.env:
                        try:
                            val_id = int(val) if str(val).isdigit() else 0
                            if val_id > 0 and self.env[comodel].browse(val_id).exists():
                                has_record = True
                        except Exception:
                            has_record = False
                    if not has_record:
                        return {
                            'status': 'error',
                            'message': _("Record creation is blocked because '%s' was not found or matched in the database.", flabel),
                        }

                elif ftype == 'many2many':
                    val = final_vals.get(fname)
                    has_records = False
                    if isinstance(val, list) and val:
                        for cmd in val:
                            if isinstance(cmd, (list, tuple)) and len(cmd) == 3 and cmd[0] == 6 and cmd[2]:
                                has_records = True
                                break
                    if not has_records:
                        return {
                            'status': 'error',
                            'message': _("Record creation is blocked because '%s' was not found or matched in the database.", flabel),
                        }

            elif len(parts) == 2:
                parent_name, child_name = parts[0], parts[1]
                pschema = schema.get(parent_name, {})
                if pschema.get('type') == 'one2many':
                    cschema = pschema.get('children', {}).get(child_name, {})
                    clabel = cschema.get('label') or child_name
                    child_comodel = cschema.get('relation')
                    o2m_cmds = final_vals.get(parent_name, [])
                    if isinstance(o2m_cmds, list):
                        for idx, cmd in enumerate(o2m_cmds):
                            if isinstance(cmd, (list, tuple)) and len(cmd) == 3 and cmd[0] == 0 and isinstance(cmd[2], dict):
                                line_vals = cmd[2]
                                val = line_vals.get(child_name)
                                has_record = False
                                if val and child_comodel and child_comodel in self.env:
                                    try:
                                        val_id = int(val) if str(val).isdigit() else 0
                                        if val_id > 0 and self.env[child_comodel].browse(val_id).exists():
                                            has_record = True
                                    except Exception:
                                        has_record = False
                                if not has_record:
                                    return {
                                        'status': 'error',
                                        'message': _("Record creation is blocked because '%s' on item #%s was not found or matched in the database.", clabel, idx + 1),
                                    }

        # 5. Create the record inside an isolated savepoint
        target_company = self.company_id or self.env.company
        try:
            with self.env.cr.savepoint():
                record = target_model.with_company(target_company).create(final_vals)
        except Exception as e:
            _logger.error("[cyllo_digitization] Record creation failed: %s", e, exc_info=True)
            msg = str(e)
            if hasattr(e, 'pgerror') and e.pgerror:
                msg = e.pgerror.strip()
            elif e.args and isinstance(e.args[0], str):
                msg = e.args[0]
            if "DETAIL:" in msg:
                msg = msg.split("DETAIL:")[0].strip()
            if "CONTEXT:" in msg:
                msg = msg.split("CONTEXT:")[0].strip()
            return {'status': 'error', 'message': msg}

        # 6. Attach source document to the newly created record
        file_data = kwargs.get('file_data')
        file_name = kwargs.get('file_name')
        file_type = kwargs.get('file_type')
        attachment_id = False
        if file_data and file_name and record:
            try:
                with self.env.cr.savepoint():
                    ext_lower = str(file_name).lower() if file_name else ''
                    mimetype = file_type or (
                        'application/pdf' if ext_lower.endswith('.pdf')
                        else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if ext_lower.endswith(('.xlsx', '.xlsm'))
                        else 'application/vnd.ms-excel' if ext_lower.endswith('.xls')
                        else 'text/csv' if ext_lower.endswith('.csv')
                        else 'text/html' if ext_lower.endswith(('.html', '.htm'))
                        else 'image/jpeg'
                    )
                    attachment = self.env['ir.attachment'].sudo().create({
                        'name': file_name,
                        'datas': file_data,
                        'res_model': model_name,
                        'res_id': record.id,
                        'mimetype': mimetype,
                    })
                    attachment_id = attachment.id
                    if hasattr(record, 'message_post'):
                        record.message_post(
                            body=_("Digitized source document: %s") % file_name,
                            attachment_ids=[attachment.id],
                        )
            except Exception as e:
                _logger.warning(
                    "[cyllo_digitization] Failed to attach source document to %s (ID %s): %s",
                    model_name, record.id, e
                )

        _logger.info(
            "[cyllo_digitization] Created %s record: %s (ID %s)",
            model_name, record.display_name, record.id
        )
        return {
            'status': 'created',
            'record_id': record.id,
            'record_name': record.display_name,
            'model_name': model_name,
            'attachment_id': attachment_id,
        }

    def _build_auto_create_flags(self, field_meta):
        """Construct create_flags, line_create_flags, and tag_create_flags
        for fields configured with record_creation_mode == 'auto' that remain unresolved."""
        configs = self.field_configs if isinstance(self.field_configs, dict) else {}
        create_flags = {}
        line_create_flags = {}
        tag_create_flags = {}

        for fname, meta in field_meta.items():
            if not isinstance(meta, dict):
                continue
            ftype = meta.get('type')
            fconf = configs.get(fname, {}) if isinstance(configs, dict) else {}
            mode = fconf.get('record_creation_mode', 'ignore')
            if mode == 'manual':
                mode = 'ignore'

            if ftype == 'many2one' and mode == 'auto' and meta.get('status') == 'unresolved':
                if meta.get('has_children') and meta.get('child_values'):
                    create_flags[fname] = meta.get('child_values')
                elif meta.get('ai_text') or meta.get('ai_value'):
                    create_flags[fname] = meta.get('ai_text') or meta.get('ai_value')

            elif ftype == 'many2many' and mode == 'auto':
                unresolved_tags = []
                for t in meta.get('tags', []):
                    if isinstance(t, dict) and t.get('status') == 'unresolved':
                        name = t.get('name') or t.get('ai_value')
                        if name:
                            unresolved_tags.append(str(name).strip())
                if unresolved_tags:
                    tag_create_flags[fname] = unresolved_tags

            elif ftype == 'one2many':
                lines = meta.get('lines', [])
                for i, line_dict in enumerate(lines):
                    if not isinstance(line_dict, dict):
                        continue
                    for child_field, child_meta in line_dict.items():
                        if not isinstance(child_meta, dict):
                            continue
                        child_path = f"{fname}.{child_field}"
                        cconf = configs.get(child_path, {}) if isinstance(configs, dict) else {}
                        cmode = cconf.get('record_creation_mode', 'ignore')
                        if cmode == 'manual':
                            cmode = 'ignore'
                        if child_meta.get('type') == 'many2one' and cmode == 'auto' and child_meta.get('status') == 'unresolved':
                            val = child_meta.get('ai_text') or child_meta.get('ai_value')
                            if val:
                                line_create_flags[f"{fname}.{i}.{child_field}"] = val

        return create_flags, line_create_flags, tag_create_flags

    def _process_incoming_email_digitization(self, msg_dict):
        """Process an incoming email for digitization on this configuration.
        Extracts content from attachments and/or email body, runs AI digitization,
        resolves relational records, creates the record, attaches source files,
        and posts audit messages to chatter.
        """
        self.ensure_one()
        if self.company_id:
            self = self.with_company(self.company_id)
        _logger.info("[cyllo_digitization] Processing incoming email for config '%s' (ID: %s)", self.name, self.id)

        subject = msg_dict.get('subject') or _('(No Subject)')
        email_from = msg_dict.get('email_from') or msg_dict.get('from') or ''
        body_html = msg_dict.get('body') or ''
        raw_attachments = msg_dict.get('attachments') or []
        preference = self.email_source_preference or 'all'

        # 1. Normalize and extract attachments
        extracted_attachments = []
        for att in raw_attachments:
            fname = None
            content = None
            if hasattr(att, 'fname') and hasattr(att, 'content'):
                fname = att.fname
                content = att.content
            elif isinstance(att, (tuple, list)) and len(att) >= 2:
                fname = att[0]
                content = att[1]
            elif isinstance(att, dict):
                fname = att.get('name') or att.get('fname')
                content = att.get('datas') or att.get('content')
                if isinstance(content, str):
                    try:
                        content = base64.b64decode(content)
                    except Exception:
                        content = content.encode('utf-8')
            if fname and content:
                if isinstance(content, str):
                    content = content.encode('utf-8')
                extracted_attachments.append((fname, content))

        supported_exts = ('pdf', 'xlsx', 'xls', 'csv', 'png', 'jpg', 'jpeg', 'webp', 'tiff', 'bmp')
        valid_attachments = [
            (fn, fc) for (fn, fc) in extracted_attachments
            if '.' in fn and fn.lower().split('.')[-1] in supported_exts
        ]

        markdown_sections = []
        primary_attachment = None

        # 2. Extract from attachments if allowed
        if preference in ('all', 'attachments_only') and valid_attachments:
            for fname, file_bytes in valid_attachments:
                ext = fname.lower().split('.')[-1]
                att_text = ""
                try:
                    if ext == 'pdf':
                        att_text = self._process_pdf_file(file_bytes)
                    elif ext in ('xlsx', 'xls'):
                        att_text = self._process_excel_file(file_bytes)
                    elif ext == 'csv':
                        att_text = self._process_csv_file(file_bytes)
                    else:
                        att_text = self._process_image_file(file_bytes)
                except Exception as e:
                    _logger.warning("[cyllo_digitization] Failed to process attachment %s: %s", fname, e)

                if att_text and att_text.strip():
                    markdown_sections.append(f"### Attachment: {fname}\n\n{att_text.strip()}")
                    if not primary_attachment:
                        primary_attachment = (fname, file_bytes)

        # 3. Extract from body if allowed (or fallback if no valid attachments found)
        if preference in ('all', 'body_only') or (preference == 'attachments_only' and not markdown_sections):
            if body_html:
                body_plain = html2plaintext(body_html).strip()
                if body_plain:
                    markdown_sections.append(
                        f"### Email Subject:\n{subject}\n\n"
                        f"### Sender:\n{email_from}\n\n"
                        f"### Email Body:\n{body_plain}"
                    )

        if not markdown_sections:
            error_msg = _(
                "Incoming email from %(sender)s (Subject: '%(subject)s') could not be digitized: "
                "No readable content or supported attachments found.",
                sender=email_from or 'Unknown', subject=subject
            )
            _logger.warning("[cyllo_digitization] %s", error_msg)
            if hasattr(self, 'message_post'):
                self.message_post(body=error_msg)
            return False

        combined_text = "\n\n---\n\n".join(markdown_sections)

        # 4. AI Digitization
        client = LLMClient(self.env)
        if not client.is_configured():
            error_msg = _("Incoming email digitization failed: Cyllo AI is not configured.")
            _logger.error("[cyllo_digitization] %s", error_msg)
            if hasattr(self, 'message_post'):
                self.message_post(body=error_msg)
            return False

        schema_json = self._prepare_model_fields()
        messages = [
            {"role": "system", "content": self._prepare_system_prompt()},
            {"role": "user", "content": self._prepare_user_prompt(
                schema_json=schema_json,
                markdown_text=combined_text
            )}
        ]
        try:
            raw_response = client.complete(messages, timeout=60)
        except Exception as e:
            error_msg = _("Incoming email LLM extraction error: %s", e)
            _logger.error("[cyllo_digitization] %s", error_msg)
            if hasattr(self, 'message_post'):
                self.message_post(body=error_msg)
            return False

        extracted_data = self._clean_raw_response(raw_response)
        if not extracted_data:
            error_msg = _("Incoming email digitization failed: LLM returned no structured data.")
            _logger.warning("[cyllo_digitization] %s", error_msg)
            if hasattr(self, 'message_post'):
                self.message_post(body=error_msg)
            return False

        # 5. Resolve relational values
        schema = json.loads(schema_json)
        resolved_vals, field_meta = self._resolve_extracted_data(
            self.model_name, extracted_data, schema
        )

        # Auto-match sender partner if model has partner_id
        partner = False
        if msg_dict.get('author_id'):
            partner = self.env['res.partner'].browse(msg_dict['author_id'])
        elif email_from:
            emails = email_split(email_from)
            if emails:
                partner = self.env['res.partner'].search([('email', '=ilike', emails[0])], limit=1)

        if partner and partner.exists():
            for fname, fmeta in schema.items():
                if fmeta.get('relation') == 'res.partner' and not resolved_vals.get(fname):
                    resolved_vals[fname] = partner.id
                    if fname in field_meta:
                        field_meta[fname]['resolved_id'] = partner.id
                        field_meta[fname]['resolved_display'] = partner.display_name
                        field_meta[fname]['status'] = 'matched'
                    break

        # 6. Build auto-create flags
        create_flags, line_create_flags, tag_create_flags = self._build_auto_create_flags(field_meta)

        # 7. Prepare primary file for attachment on created record
        file_data = None
        file_name = None
        file_type = None
        if primary_attachment:
            file_name, file_bytes = primary_attachment
            file_data = base64.b64encode(file_bytes).decode('ascii')
        elif body_html:
            file_name = f"email_{self.id}_{fields.Datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
            file_data = base64.b64encode(body_html.encode('utf-8')).decode('ascii')
            file_type = 'text/html'

        # 8. Create the final record
        result = self.create_record(
            config_id=self.id,
            final_vals=resolved_vals,
            create_flags=create_flags,
            line_create_flags=line_create_flags,
            tag_create_flags=tag_create_flags,
            file_data=file_data,
            file_name=file_name,
            file_type=file_type,
        )

        if result.get('status') != 'created':
            error_msg = _(
                "Failed to create record from email (Subject: '%(subject)s'): %(reason)s",
                subject=subject,
                reason=result.get('message', 'Unknown error')
            )
            _logger.error("[cyllo_digitization] %s", error_msg)
            if hasattr(self, 'message_post'):
                self.message_post(body=error_msg)
            return False

        created_record_id = result.get('record_id')
        created_record = self.env[self.model_name].browse(created_record_id)

        # Attach any extra valid attachments to the created record
        if hasattr(created_record, 'message_post'):
            for fname, fbytes in valid_attachments:
                if primary_attachment and fname == primary_attachment[0]:
                    continue
                try:
                    att_rec = self.env['ir.attachment'].sudo().create({
                        'name': fname,
                        'datas': base64.b64encode(fbytes).decode('ascii'),
                        'res_model': self.model_name,
                        'res_id': created_record_id,
                    })
                    created_record.message_post(
                        body=_("Email attachment: %s") % fname,
                        attachment_ids=[att_rec.id]
                    )
                except Exception as e:
                    _logger.warning("[cyllo_digitization] Failed to attach extra attachment %s: %s", fname, e)

            # Log audit note on the created record
            log_note = _(
                "Digitized from email received from <b>%(sender)s</b>.<br/>"
                "<b>Subject:</b> %(subject)s<br/>"
                "<b>Digitization Configuration:</b> %(config)s",
                sender=email_from or 'Unknown',
                subject=subject,
                config=self.display_name
            )
            created_record.message_post(body=log_note)

        # Log confirmation on this configuration's chatter
        if hasattr(self, 'message_post'):
            config_log = _(
                "Successfully created %(model)s record <a href='#' data-oe-model='%(model)s' data-oe-id='%(rec_id)s'>%(rec_name)s</a> "
                "from email received from %(sender)s (Subject: '%(subject)s').",
                model=self.model_name,
                rec_id=created_record_id,
                rec_name=result.get('record_name', ''),
                sender=email_from or 'Unknown',
                subject=subject
            )
            self.message_post(body=config_log)

        return created_record

    @api.model
    def message_new(self, msg_dict, custom_values=None):
        """Called when an email arrives at the alias without an existing thread."""
        custom_values = custom_values or {}
        config_id = custom_values.get('config_id')
        config = self.browse(config_id) if config_id else False

        if not config or not config.exists():
            config = self.search([('use_email_alias', '=', True)], limit=1)

        if config:
            config._process_incoming_email_digitization(msg_dict)
            return config
        return super().message_new(msg_dict, custom_values=custom_values)

    def message_update(self, msg_dict, update_vals=None):
        """Called when an email arrives directly routed to this config thread."""
        for rec in self:
            rec._process_incoming_email_digitization(msg_dict)
        return super().message_update(msg_dict, update_vals=update_vals)

