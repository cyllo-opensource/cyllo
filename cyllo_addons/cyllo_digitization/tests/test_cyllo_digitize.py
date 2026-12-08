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
from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase


class TestCylloDigitize(TransactionCase):
    """Unit tests for cyllo.digitize configuration and behavior."""

    def setUp(self):
        super().setUp()
        self.partner_model = self.env['ir.model']._get('res.partner')
        self.digitize_model = self.env['cyllo.digitize']

    def test_model_allowed(self):
        """Test model restriction blacklist and system prefix checks."""
        self.assertTrue(self.digitize_model._is_model_allowed('res.partner'))
        self.assertTrue(self.digitize_model._is_model_allowed('sale.order'))
        self.assertFalse(self.digitize_model._is_model_allowed('cyllo.digitize'))
        self.assertFalse(self.digitize_model._is_model_allowed('ir.model'))
        self.assertFalse(self.digitize_model._is_model_allowed('base.automation'))

    def test_config_creation(self):
        """Test creating a valid digitization configuration."""
        config = self.digitize_model.create({
            'name': 'Test Contact Digitization',
            'model_id': self.partner_model.id,
            'model_description': 'Test contact model description.',
            'field_paths': ['name', 'email', 'mobile'],
        })
        self.assertEqual(config.model_name, 'res.partner')
        self.assertTrue(config.active)

    def test_disallowed_model_constraint(self):
        """Test that disallowed models trigger validation error."""
        excluded_model = self.env['ir.model']._get('res.company')
        if excluded_model:
            with self.assertRaises(ValidationError):
                self.digitize_model.create({
                    'name': 'Invalid Model Config',
                    'model_id': excluded_model.id,
                    'model_description': 'Should fail.',
                })

    def test_schema_json_generation(self):
        """Test schema preparation generates valid JSON string."""
        config = self.digitize_model.create({
            'name': 'Contact Schema Test',
            'model_id': self.partner_model.id,
            'model_description': 'Contact schema testing.',
            'field_paths': ['name', 'email'],
        })
        schema_json = config._prepare_model_fields()
        self.assertIn('"name"', schema_json)
        self.assertIn('"email"', schema_json)
