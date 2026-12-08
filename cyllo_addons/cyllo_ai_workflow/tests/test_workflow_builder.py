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
"""Tests for building workflows from the Cyllo AI chat (cyllo_ai_workflow)."""
import json
import unittest
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from odoo.addons.cyllo_ai.core.orchestrator import Orchestrator
from odoo.addons.cyllo_ai.core.profiles import DEFAULT_PROFILE
from odoo.addons.cyllo_ai.core.tools.base import ToolContext
from odoo.addons.cyllo_ai_workflow.tools.workflow import BuildWorkflowTool

LLM_PATH = 'odoo.addons.cyllo_ai_workflow.models.cyllo_ai_workflow_builder.LLMClient'
INVOICE_RULE = {
    "object": "res.partner", "trigger": "On Write",
    "conditions": [{"field": "customer_rank", "operator": ">", "value": 0}],
    "actions": [
        {"type": "Mail", "label": "Notify", "subject": "Customer updated", "body": "Check it.",
         "recipient_role": "assigned_user"},
        {"type": "Activity", "label": "Follow up", "activity_type_name": "Call",
         "summary": "Call back", "assignee_role": "assigned_user", "deadline": ""},
    ],
}


@tagged('post_install', '-at_install')
class TestWorkflowBuilder(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not cls.env['cyllo.ai.workflow.builder']._is_available():
            raise unittest.SkipTest('the Workflow Automation app is not installed')
        cls.Builder = cls.env['cyllo.ai.workflow.builder']

    def _generate(self, reply, context=None):
        with patch(LLM_PATH) as client:
            client.return_value.complete.return_value = (
                reply if isinstance(reply, str) else '```json\n%s\n```' % json.dumps(reply))
            result = self.Builder.generate('build it', context or {})
            prompt = client.return_value.complete.call_args[0][0][0]['content']
        return result, prompt

    def test_valid_request_becomes_a_checked_workflow(self):
        result, _prompt = self._generate(INVOICE_RULE)
        self.assertEqual(result['mode'], 'create')
        self.assertEqual(result['object'], 'res.partner')
        self.assertEqual([a['type'] for a in result['actions']], ['Mail', 'Activity'])
        self.assertEqual(result['actions'][1]['activity_type_name'], 'Call')

    def test_card_and_refusals_follow_the_user_language(self):
        self.env['res.lang']._activate_lang('fr_FR')
        builder = self.Builder.with_context(lang='fr_FR')
        summary = builder.summarize(dict(INVOICE_RULE), 'create')
        self.assertIn('est supérieur à', summary['conditions'][0])
        self.assertIn("À : L'utilisateur responsable de l'enregistrement", summary['actions'][0]['details'])
        with patch(LLM_PATH) as client:
            client.return_value.complete.return_value = json.dumps({'unsupported': 'webhook'})
            with self.assertRaisesRegex(UserError, "Impossible de créer ceci depuis le chat : l'appel d'un webhook"):
                builder.generate('call our webhook when a contact changes', {})

    def _task_priority_rule(self, value, in_condition=False):
        """A task workflow setting (or checking) priority to ``value``."""
        rule = {"object": "project.task", "trigger": "On Create", "conditions": [],
                "actions": [{"type": "Write", "label": "Priority", "field": "priority", "value": value}]}
        if in_condition:
            rule['conditions'] = [{"field": "priority", "operator": "=", "value": value}]
            rule['actions'] = [{"type": "Warning", "label": "Check", "warning_type": "notification",
                                "notification_type": "info", "notification_title": "Task",
                                "message": "High priority task", "sticky": False}]
        return json.dumps(rule)

    def test_wrong_selection_value_is_retried_with_the_real_options(self):
        """An option the field does not have ("2" for a task's High priority)
        is sent back to the AI once with the real options, then accepted."""
        if 'project.task' not in self.env:
            self.skipTest('the Project app is not installed')
        for in_condition in (False, True):
            with self.subTest(in_condition=in_condition), patch(LLM_PATH) as client:
                client.return_value.complete.side_effect = [
                    self._task_priority_rule("2", in_condition), self._task_priority_rule("High", in_condition)]
                result = self.Builder.generate('When a task is created, set its priority to High', {})
                calls = client.return_value.complete.call_args_list
                self.assertEqual(len(calls), 2)
                retry = calls[1][0][0][-1]['content']
                self.assertIn('"0" = "Low"', retry)
                self.assertIn('"1" = "High"', retry)
                self.assertIn("'2'", retry)
                if in_condition:
                    self.assertEqual(result['conditions'][0]['value'], '1')
                else:
                    self.assertEqual(result['actions'][0]['value'], '1')

    def test_wrong_selection_value_twice_is_refused(self):
        """When the retry still uses a missing option, the user gets the error."""
        if 'project.task' not in self.env:
            self.skipTest('the Project app is not installed')
        with patch(LLM_PATH) as client:
            client.return_value.complete.side_effect = [self._task_priority_rule("2"), self._task_priority_rule("3")]
            with self.assertRaisesRegex(UserError, "has no option '3'; use one of: Low, High"):
                self.Builder.generate('When a task is created, set its priority to High', {})
            self.assertEqual(client.return_value.complete.call_count, 2)

    def test_prompt_labels_task_priority(self):
        """The AI is told which task priority key means High."""
        _result, prompt = self._generate(dict(INVOICE_RULE))
        self.assertIn('project.task: stage_id, priority(0=Low|1=High)', prompt)

    def test_unknown_or_technical_models_are_refused(self):
        for model in ('not.a.model', 'ir.config_parameter', 'res.users'):
            with self.assertRaises(UserError):
                self._generate(dict(INVOICE_RULE, object=model))

    def test_unknown_fields_and_operators_are_refused(self):
        with self.assertRaises(UserError):
            self._generate(dict(INVOICE_RULE, conditions=[
                {"field": "no_such_field", "operator": "=", "value": 1}]))
        with self.assertRaises(UserError):
            self._generate(dict(INVOICE_RULE, conditions=[
                {"field": "customer_rank", "operator": "in", "value": 1}]))

    def test_code_and_unknown_actions_are_refused(self):
        with self.assertRaises(UserError):
            self._generate(dict(INVOICE_RULE, actions=[{"type": "Code", "code": "env.cr.execute('x')"}]))
        with self.assertRaises(UserError):
            self._generate(dict(INVOICE_RULE, actions=[
                {"type": "Write", "label": "x", "field": "display_name", "value": "x"}]))

    def test_update_mode_keeps_the_open_workflow(self):
        context = {'has_workflow': True, 'object': 'res.partner', 'trigger': 'On Create',
                   'existing_actions': ['Mail']}
        result, prompt = self._generate(
            {"object": "crm.lead", "trigger": "On Unlink", "conditions": [],
             "actions": [INVOICE_RULE['actions'][1]]}, context)
        self.assertEqual(result['mode'], 'update')
        self.assertEqual((result['object'], result['trigger']), ('res.partner', 'On Create'))
        self.assertIn('Actions already on the workflow: Mail', prompt)

    def test_canvas_problem_is_reported_without_calling_the_ai(self):
        with patch(LLM_PATH) as client:
            with self.assertRaises(UserError):
                self.Builder.generate('add a mail', {'has_workflow': True, 'error': 'Too complex'})
            client.return_value.complete.assert_not_called()

    def test_tool_prepares_a_new_workflow_away_from_the_builder(self):
        with patch(LLM_PATH) as client:
            client.return_value.complete.return_value = json.dumps(INVOICE_RULE)
            out = BuildWorkflowTool().run(ToolContext(env=self.env), request='build it')
        self.assertEqual(out['apply_workflow']['operation'], 'create')
        self.assertTrue(out['apply_workflow']['open_builder'])
        self.assertEqual(out['apply_workflow']['summary']['name'], 'Contact: Notify, Follow up')
        removal = BuildWorkflowTool().run(ToolContext(env=self.env), request='remove the mail',
                                          operation='remove_action', action_type='Mail')
        self.assertIn('error', removal)

    def test_tool_returns_a_directive_for_the_canvas(self):
        with patch(LLM_PATH) as client:
            client.return_value.complete.return_value = json.dumps(INVOICE_RULE)
            out = BuildWorkflowTool().run(
                ToolContext(env=self.env, ui_context={'workflow': {'has_workflow': False}}),
                request='build it')
        self.assertEqual(out['apply_workflow']['operation'], 'create')
        self.assertEqual(out['apply_workflow']['workflow']['object'], 'res.partner')
        self.assertNotIn('mode', out['apply_workflow']['workflow'])
        self.assertEqual(out['apply_workflow']['summary']['mode'], 'create')
        self.assertFalse(out['apply_workflow']['open_builder'])
        self.assertIn('Confirm', out['message'])
        removal = BuildWorkflowTool().run(
            ToolContext(env=self.env, ui_context={'workflow': {'has_workflow': True}}),
            request='remove the mail', operation='remove_action', action_type='Mail')
        self.assertEqual(removal['apply_workflow'], {
            'operation': 'remove_action', 'action_type': 'Mail',
            'summary': {'mode': 'remove_action', 'action_type': 'Mail'}})

    def test_summary_shows_readable_details_for_confirmation(self):
        result, _prompt = self._generate(dict(INVOICE_RULE, conditions=[
            {"field": "customer_rank", "operator": ">", "value": 0},
            {"field": "type", "operator": "=", "value": "invoice"},
            {"field": "country_id.code", "operator": "=", "value": "BE"},
        ], actions=INVOICE_RULE['actions'] + [
            {"type": "Write", "label": "Mark", "field": "is_company", "value": True}]))
        summary = self.Builder.summarize(result, result['mode'])
        partner = self.env['res.partner']
        country = self.env['res.country']
        self.assertEqual(summary['model'], self.env['ir.model']._get('res.partner').name)
        self.assertEqual(summary['trigger'], 'On Write')
        invoice_label = dict(partner._fields['type']._description_selection(self.env))['invoice']
        self.assertEqual(summary['conditions'], [
            f"{partner._fields['customer_rank'].string} is greater than 0",
            f"{partner._fields['type'].string} is {invoice_label}",
            f"{partner._fields['country_id'].string} > {country._fields['code'].string} is BE",
        ])
        mail, activity, write = summary['actions']
        self.assertEqual((mail['type'], mail['label']), ('Mail', 'Notify'))
        self.assertIn('Subject: Customer updated', mail['details'])
        self.assertIn('Type: Call', activity['details'])
        self.assertIn('Due: the day the workflow runs', activity['details'])
        self.assertEqual(write['details'], [f"Sets {partner._fields['is_company'].string} to Yes"])

    def test_directive_goes_to_the_screen_and_only_an_ack_to_the_ai(self):
        ack, directive = Orchestrator._split_apply_workflow(
            {'message': 'Adding', 'apply_workflow': {'operation': 'create'}})
        self.assertEqual(ack, {'message': 'Adding'})
        self.assertEqual(directive, {'operation': 'create'})
        error = {'error': 'x', 'apply_workflow': {'operation': 'create'}}
        self.assertEqual(Orchestrator._split_apply_workflow(error), (error, None))

    def test_tool_is_offered_to_the_agent(self):
        names = {tool.name for tool in self.env['chatbot.agent']._ai_build_registry(DEFAULT_PROFILE).tools()}
        self.assertIn('build_workflow', names)

    def _generate_for(self, request, reply):
        with patch(LLM_PATH) as client:
            client.return_value.complete.return_value = json.dumps(reply)
            return self.Builder.generate(request, {})

    def test_condition_and_write_values_are_shaped_for_the_nodes(self):
        belgium = self.env.ref('base.be')
        result, _prompt = self._generate(dict(INVOICE_RULE, conditions=[
            {"field": "country_id", "operator": "=", "value": "belgium"},
            {"field": "user_id", "operator": "!=", "value": None},
            {"field": "email", "operator": "=", "value": ""},
            {"field": "is_company", "operator": "=", "value": True},
            {"field": "customer_rank", "operator": ">", "value": "5"},
        ], actions=[{"type": "Write", "label": "Type", "field": "type", "value": "Invoice Address"}]))
        self.assertEqual(result['conditions'], [
            {'field': 'country_id', 'operator': '=', 'value': belgium.id},
            {'field': 'user_id', 'operator': 'set', 'value': False},
            {'field': 'email', 'operator': 'not_set', 'value': False},
            {'field': 'is_company', 'operator': '!=', 'value': False},
            {'field': 'customer_rank', 'operator': '>', 'value': 5},
        ])
        self.assertEqual(result['actions'][0]['value'], 'invoice')
        summary = self.Builder.summarize(result)
        self.assertIn(belgium.display_name, summary['conditions'][0])

    def test_values_the_nodes_cannot_run_are_refused(self):
        refused = [
            [{"field": "customer_rank", "operator": ">", "value": "reordering_min_qty"}],
            [{"field": "create_date", "operator": "<=", "value": "now-7d"}],
            [{"field": "type", "operator": "=", "value": "approved"}],
            [{"field": "type", "operator": "=", "value": None}],
            [{"field": "country_id", "operator": "=", "value": "No Such Country"}],
            [{"field": "country_id", "operator": ">", "value": "Belgium"}],
        ]
        for conditions in refused:
            with self.assertRaises(UserError, msg=conditions):
                self._generate(dict(INVOICE_RULE, conditions=conditions))
        for action in ({"type": "Write", "label": "x", "field": "user_id", "value": "Nobody Named Like This"},
                       {"type": "Write", "label": "x", "field": "country_id.name", "value": "x"},
                       {"type": "Reuse Automation", "label": "x", "reuse_automation_name": "No Such Reusable"}):
            with self.assertRaises(UserError, msg=action):
                self._generate(dict(INVOICE_RULE, actions=[action]))

    def test_message_placeholders_become_field_references(self):
        result, _prompt = self._generate(dict(INVOICE_RULE, conditions=[], actions=[
            {"type": "Mail", "label": "m", "subject": "Hi {name}", "body": "Dear {name} of {{object.country_id}} {nothing}",
             "recipient_role": "partner"},
            {"type": "SMS", "label": "s", "message": "Ref {ref} {broken", "recipient_role": "partner"},
            {"type": "Warning", "label": "w", "message": 'Say "hello" it\'s {name}'},
        ]))
        mail, sms, warning = result['actions']
        self.assertEqual(mail['subject'], 'Hi')
        self.assertEqual(mail['body'], 'Dear {{ current_record.name }} of {{ current_record.country_id.display_name }}')
        self.assertEqual(sms['message'], 'Ref {{ current_record.ref }} broken')
        self.assertNotIn('"', warning['message'])
        self.assertNotIn("'", warning['message'])

    def test_unsupported_requests_are_refused_and_differences_noted(self):
        with self.assertRaises(UserError) as error:
            self._generate({"unsupported": "calling a webhook"})
        self.assertIn('calling a webhook', str(error.exception))
        with self.assertRaises(UserError):
            self._generate_for('When a contact is created, email accounts@example.com', INVOICE_RULE)
        with self.assertRaises(UserError) as fixed:
            self._generate_for('When a contact is created, email accounts@example.com', {"unsupported": "webhook"})
        self.assertIn('fixed address', str(fixed.exception))
        with patch(LLM_PATH) as client:
            client.return_value.complete.side_effect = [
                json.dumps({"unsupported": "create_records"}), json.dumps(INVOICE_RULE)]
            result = self.Builder.generate('When a contact changes, create a To-Do activity for the salesperson', {})
        self.assertEqual([a['type'] for a in result['actions']], ['Mail', 'Activity'])
        with patch(LLM_PATH) as client:
            client.return_value.complete.return_value = json.dumps({"unsupported": "create_records"})
            with self.assertRaises(UserError):
                self.Builder.generate('Before a purchase order is deleted, create an audit log record', {})
            self.assertEqual(client.return_value.complete.call_count, 1)
        result = self._generate_for('When a contact changes, remind me in 3 days', INVOICE_RULE)
        self.assertEqual(len(result['notes']), 1)
        self.assertEqual(self.Builder.summarize(result)['notes'], result['notes'])

    def test_tool_refuses_users_without_workflow_rights_and_missing_nodes(self):
        user = self.env['res.users'].create({
            'name': 'No workflow rights', 'login': 'no_workflow_rights',
            'groups_id': [(6, 0, [self.env.ref('base.group_user').id])]})
        with patch(LLM_PATH) as client:
            out = BuildWorkflowTool().run(ToolContext(env=self.env(user=user)), request='build it')
            client.return_value.complete.assert_not_called()
        self.assertIn('admin rights', out['error'])
        removal = BuildWorkflowTool().run(
            ToolContext(env=self.env, ui_context={'workflow': {'has_workflow': True, 'existing_actions': ['Mail']}}),
            request='remove the activity', operation='remove_action', action_type='Activity')
        self.assertIn('no Activity node', removal['error'])
        in_condition = BuildWorkflowTool().run(
            ToolContext(env=self.env, ui_context={'workflow': {
                'has_workflow': True, 'error': 'Steps are inside a Condition.', 'existing_actions': ['SMS']}}),
            request='remove the webhook', operation='remove_action', action_type='Webhook')
        self.assertIn('no Webhook node', in_condition['error'])

    def test_open_builder_is_described_to_the_agent(self):
        from odoo.addons.cyllo_ai.core.context.fragments import UIContextFragment
        body = UIContextFragment(self.env, {'workflow': {
            'has_workflow': True, 'object': 'res.partner', 'existing_actions': ['Mail']}}).body()
        self.assertIn('workflow builder open', body)
        self.assertIn('steps: Mail', body)
        self.assertIn('build_workflow', body)
        self.assertNotIn('workflow builder', UIContextFragment(self.env, {'model': 'res.partner'}).body())
