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

{
    'name': 'Cyllo Digitization',
    'category': 'Productivity',
    'summary': 'Intelligent document and image digitization for Odoo records',
    'description': (
        "Intelligent document, PDF, Excel, and image digitization "
        "for Cyllo records using AI."
    ),
    'version': "1.0",
    'author': "Cyllo",
    'company': "Cyllo",
    'maintainer': "Cyllo",
    'website': "https://www.cyllo.com",
    'depends': [
        'base',
        'web',
        'mail',
        'sale',
        'account',
        'mrp',
        'purchase',
        'cyllo_base',
        'cyllo_ai',
    ],
    'external_dependencies': {
        'python': [
            'pymupdf',
            'pymupdf4llm',
            'pandas',
            'pytesseract',
            'PIL',
        ],
        'bin': ['tesseract']
    },
    'data': [
        'security/cyllo_digitize_security.xml',
        'security/ir.model.access.csv',
        'data/cyllo_digitize_data.xml',
        'wizard/cyllo_digitize_field_config_views.xml',
        'wizard/cyllo_digitize_field_schema_views.xml',
        'wizard/cyllo_digitize_email_test_views.xml',
        'views/cyllo_digitize_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'cyllo_digitization/static/src/xml/digitize_button.xml',
            'cyllo_digitization/static/src/js/digitize_button.js',
            'cyllo_digitization/static/src/xml/model_field_multi_selector.xml',
            'cyllo_digitization/static/src/js/model_field_multi_selector.js',
            'cyllo_digitization/static/src/xml/keyword_tags_field.xml',
            'cyllo_digitization/static/src/js/keyword_tags_field.js',
            'cyllo_digitization/static/src/css/model_field_multi_selector.css',
            'cyllo_digitization/static/src/xml/digitize_preview.xml',
            'cyllo_digitization/static/src/js/digitize_preview.js',
            'cyllo_digitization/static/src/css/digitize_preview.css',
        ],
    },
    'icon': '/cyllo_digitization/static/description/cyllo_digitization.svg',
    'images': ['static/description/banner.png'],
    'license': 'LGPL-3',
    'installable': True,
    'application': True,
    'auto_install': False,
}
