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
import logging
from odoo import api, fields, models, modules, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

class IrModuleModuleStudio(models.Model):
    _inherit = 'ir.module.module'

    def button_uninstall(self):
        for module in self:
            if module.name.startswith('cyllo_export_'):
                try:
                    self.env['cyllo.studio.export'].sudo().sync_studio_app_folder(module)
                except Exception as e:
                    raise UserError(_("Could not sync Studio app folder before uninstall: %s") % str(e))
        return super().button_uninstall()

    def button_upgrade(self):
        for module in self:
            if not module.name.startswith('cyllo_export_'):
                continue
            if self.env.context.get('cyllo_studio_skip_folder_sync'):
                continue
            self.env['cyllo.studio.export'].sudo().sync_studio_app_folder(module)
        return super().button_upgrade()

    def _prepare_studio_modules(self):
        """Extract studio module ZIP files and refresh the module list before installation."""
        for module in self:
            if not module.name.startswith('cyllo_export_'):
                continue
            if modules.module.get_module_path(module.name):
                continue
            attachment = self.env['ir.attachment'].sudo().search([
                ('res_model', '=', 'ir.module.module'),
                ('res_id', '=', module.id),
                ('name', '=', f'{module.name}.zip')
            ], limit=1)
            if not attachment:
                raise UserError(_("Studio app zip not found to restore the module."))
            self.env['cyllo.studio.export'].sudo()._extract_module_zip(
                base64.b64decode(attachment.datas)
            )
            self.env['ir.module.module'].update_list()

    def button_immediate_install(self):
        """Prepare studio modules before installation to avoid registry class Method Resolution Order errors."""
        self._prepare_studio_modules()
        return super().button_immediate_install()
