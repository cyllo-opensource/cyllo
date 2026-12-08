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
    "name": "Cyllo AI Workflow",
    "summary": "Build workflow automations by describing them in the Cyllo AI chat.",
    "description": "Turns a plain-language request in the Cyllo AI chat into a "
                   "workflow (model, trigger, conditions and actions), shows it "
                   "on a confirmation card and draws the nodes on the Workflow "
                   "Automation canvas once the user confirms.",
    "version": "1.0",
    "author": "Cyllo",
    "company": "Cyllo",
    "maintainer": "Cyllo",
    "website": "https://www.cyllo.com",
    "category": "Extra Tools",
    "depends": ["cyllo_ai", "cyllo_workflow_automation"],
    "assets": {
        "web.assets_backend": [
            "cyllo_ai_workflow/static/src/workflow_confirm/workflow_confirm.js",
            "cyllo_ai_workflow/static/src/workflow_confirm/workflow_confirm.xml",
            "cyllo_ai_workflow/static/src/workflow_confirm/workflow_confirm.css",
            "cyllo_ai_workflow/static/src/js/ai_workflow_bridge.js",
        ],
    },
    "license": "LGPL-3",
    "installable": True,
    "application": False,
    "auto_install": True,
}
