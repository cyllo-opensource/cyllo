# -*- coding: utf-8 -*-
from odoo.tests.common import TransactionCase


class TestStudioExportEmailTemplates(TransactionCase):

    def test_collect_email_templates_for_selected_model_only(self):
        template_model = self.env['mail.template']
        partner_model = self.env['ir.model']._get('res.partner')
        company_model = self.env['ir.model']._get('res.company')

        partner_template = template_model.create({
            'name': 'Export test partner template',
            'model_id': partner_model.id,
            'subject': 'Partner subject',
            'body_html': '<p>Partner body</p>',
        })
        template_model.create({
            'name': 'Export test company template',
            'model_id': company_model.id,
            'subject': 'Company subject',
            'body_html': '<p>Company body</p>',
        })

        result = self.env['cyllo.studio.export']._collect_email_templates('res.partner')
        self.assertIn(partner_template, result)
        self.assertEqual(result.mapped('model_id.model'), ['res.partner'] * len(result))
