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
"""Workflow builder tool — builds workflows on the Workflow Automation canvas.

Added to the agent by cyllo_ai_workflow (see its ``chatbot.agent``
``_ai_tool_classes`` override). The result carries an ``apply_workflow``
directive: the chat shows its details on a confirmation card, the builder
screen draws the nodes once the user confirms, and the LLM only gets an ack.
"""
from odoo.exceptions import UserError

from odoo.addons.cyllo_ai.core.tools.base import Tool, ToolContext

REMOVABLE_ACTIONS = ('Warning', 'Mail', 'SMS', 'Activity', 'Write', 'Reuse Automation',
                     'Window', 'Follower', 'Webhook')
ADMIN_GROUP = "cyllo_workflow_automation.group_workflow_automation_admin"
NOT_ADMIN = (
    "The user does not have Workflow Automation admin rights, so they cannot build or change "
    "workflows. Tell them to ask an administrator for the 'Work Auto Admin' access.")
NOT_ON_BUILDER = (
    "The workflow builder is not open. Ask the user to open Workflow Automation, "
    "create or open a workflow, and describe it again in this chat.")


class BuildWorkflowTool(Tool):
    name = "build_workflow"
    label = "Building workflow"
    description = (
        "Build or extend a workflow automation on the Workflow Automation canvas "
        "the user has open, from their plain-language description (e.g. 'when an "
        "invoice is posted above 2000, email the salesperson'). Rules that block a "
        "change ('do not allow creating a contact without an email', 'prevent "
        "deleting invoiced orders') are workflows too: use this tool, never suggest "
        "code or constraints. With the workflow builder open (see 'workflow builder "
        "open' in the context), every described step is for that workflow, "
        "including on an empty reusable workflow ('send an email to the responsible "
        "user') where no record is needed: call this tool, never ask which record. "
        "Pass the user's request in their own words. On an empty canvas it builds the model, "
        "trigger, conditions and actions; on an existing workflow it appends the "
        "new actions. Works from any screen: away from the builder it prepares a "
        "new workflow, which is created and opened when the user confirms. Use "
        "operation 'remove_action' with action_type to delete one action node "
        "(builder screen only). The user sees the details on a confirmation card "
        "and nothing is created or drawn until they confirm. Nodes it adds must "
        "still be opened and confirmed by the user before saving. When the user "
        "changes their mind about a card they have not confirmed yet ('actually, "
        "SMS instead'), call it again with the full corrected request (operation "
        "build); the new card replaces the old one."
    )
    is_read_only = True
    input_schema = {
        "type": "object",
        "properties": {
            "request": {"type": "string",
                        "description": "What the workflow should do, in the user's words."},
            "operation": {"type": "string", "enum": ["build", "remove_action"],
                          "description": "build (default) or remove_action."},
            "action_type": {"type": "string", "enum": list(REMOVABLE_ACTIONS),
                            "description": "For remove_action: the node type to remove."},
        },
        "required": ["request"],
    }

    def run(self, ctx: ToolContext, request, operation="build", action_type=None):
        if not (ctx.env.user._is_superuser() or ctx.env.user.has_group(ADMIN_GROUP)):
            return {"error": NOT_ADMIN}
        workflow = (ctx.ui_context or {}).get("workflow")
        on_builder = isinstance(workflow, dict)
        if not on_builder:
            if operation == "remove_action":
                return {"error": NOT_ON_BUILDER}
            workflow = {}
        if operation == "remove_action":
            if action_type not in REMOVABLE_ACTIONS:
                return {"error": "Say which node type to remove, e.g. Activity or Mail."}
            existing = [str(name) for name in workflow.get("existing_actions") or []]
            if existing and not any(action_type.lower() in name.lower() for name in existing):
                return {"error": (f"This workflow has no {action_type} node; its steps are: "
                                  f"{', '.join(existing)}. Nothing was changed. Tell the user exactly this.")}
        if workflow.get("error"):
            return {"error": f"{workflow['error']} Nothing was changed. Tell the user exactly this; "
                             f"do not suggest other features."}
        if operation == "remove_action":
            return {
                "message": (f"A confirmation card asks the user to remove the {action_type} "
                            f"node. Nothing changes until they press Confirm."),
                "apply_workflow": {"operation": "remove_action", "action_type": action_type,
                                   "summary": {"mode": "remove_action", "action_type": action_type}},
            }
        builder = ctx.env["cyllo.ai.workflow.builder"]
        try:
            spec = builder.generate(request, workflow)
        except UserError as error:
            return {
                "not_built": str(error.args[0] if error.args else error),
                "message": ("This is the final answer for this request. Reply with the not_built text in "
                            "your own short words and stop: call no other tool and show no records."),
            }
        mode = spec.pop("mode")
        summary = builder.summarize(spec, mode)
        spec.pop("notes", None)
        lines = [f"When: {summary['trigger']} on {summary['model']}"]
        lines += [f"Only if: {condition}" for condition in summary["conditions"]]
        lines += [f"{action['type']}: {'; '.join(action['details'])}" for action in summary["actions"]]
        notes = "".join(f"\nNote: {note}" for note in summary["notes"])
        return {
            "message": (
                "A confirmation card shows the user exactly this workflow:\n" + "\n".join(lines) + notes
                + "\nDescribe it to the user exactly as listed (who receives it, when it runs, what it "
                  "does); never promise anything that is not listed, and repeat every Note. Nothing is "
                  "added to the canvas until they press Confirm; after that each new node must be "
                  "opened and confirmed before the workflow can be saved."),
            "apply_workflow": {"operation": mode, "workflow": spec, "request": request,
                               "summary": summary,
                               "open_builder": not on_builder},
        }
