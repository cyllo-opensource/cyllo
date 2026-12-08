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
"""Workflow builder for the Workflow Automation app, driven by the Cyllo AI chat.

Turns a plain-language description into a structured workflow: a model, a
trigger, conditions and actions chosen from a fixed list. It never writes
code. The workflow builder screen turns the structure into nodes, and each
node's code is only generated when a person opens and confirms it there.

Part of cyllo_ai_workflow, installed automatically with Cyllo AI and the
Workflow Automation app.
"""
import json
import re

from odoo import _, _lt, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.cyllo_ai.core.llm_client import LLMClient

TRIGGERS = ('On Create', 'On Write', 'On Unlink')
ACTION_TYPES = ('Warning', 'Mail', 'SMS', 'Activity', 'Write', 'Reuse Automation')
OPERATORS = ('=', '!=', '>', '<', '>=', '<=')
ACTIVITY_TYPES = ('Email', 'Call', 'Meeting', 'To-Do', 'Upload Document')
RECIPIENT_ROLES = ('current_user', 'assigned_user', 'customer', 'partner', 'employee')
ASSIGNEE_ROLES = ('current_user', 'assigned_user')
WARNING_ERRORS = ('UserError', 'ValidationError', 'AccessError')
NOTIFICATION_TYPES = ('success', 'info', 'warning', 'danger')
BLOCKED_MODEL_PREFIXES = ('ir.', 'base.', 'bus.', 'work.', 'node.', 'res.users', 'res.groups',
                          'cyllo.ai.', 'chatbot.')
BLANK_CHECK_TYPES = ('many2one', 'many2many', 'one2many', 'char', 'text', 'html')
SMS_CHARS = 160
TEXT_CHARS = 2000
EMAIL_RE = re.compile(r'[\w.+-]+@[\w-]+\.[\w.-]+')
PHONE_RE = re.compile(r'\+?\d[\d\s().-]{6,}\d')
RELATIVE_DEADLINE_RE = re.compile(r'\b(in|after|within|next)\s+(\d+|a|one|two|three|few)\s+'
                                  r'(hours?|days?|weeks?|months?)\b', re.I)
NOTIFY_ME_RE = re.compile(r'\b(notify|alert|remind|tell|email|mail|text|message)\s+me\b|'
                          r'\blet me know\b|\b(i|we)\s+(want|would like|need)\s+to\s+be\s+(notified|alerted|informed)\b',
                          re.I)
UNSUPPORTED = {
    'webhook': _lt("calling a webhook, URL or external system"),
    'create_records': _lt("creating, duplicating or deleting records"),
    'time_based': _lt("running at set times or after a waiting period"),
    'error_handling': _lt("error handling such as 'if it fails'"),
    'loop': _lt("looping over lines"),
    'whatsapp': _lt("WhatsApp messages"),
    'open_screen': _lt("opening a screen or a list"),
    'while_editing': _lt("running while a form is being edited, before it is saved"),
    'users': _lt("workflows on user accounts"),
    'multiple_triggers': _lt("more than one trigger in one workflow (build one workflow per trigger)"),
    'or_conditions': _lt("conditions joined with OR (build one workflow per condition)"),
    'field_from_field': _lt("setting a field from another field's value"),
}
RECHECK_PROMPT = (
    "You marked this request unsupported, but none of the listed unsupported cases apply. "
    "Build the workflow JSON now.")
ACTIVITY_RE = re.compile(r'\b(activit(y|ies)|to-?dos?|calls?|meetings?|reminders?|follow[- ]?ups?)\b', re.I)
ACTIVITY_RECHECK_PROMPT = (
    "Creating or scheduling an activity, To-Do, call, meeting or reminder is the supported Activity "
    "action, not record creation. Build the workflow JSON now, unless the request also needs another "
    "listed unsupported case; then return only that case's code.")
SELECTION_RECHECK_PROMPT = (
    "{error} The field \"{field}\" only accepts these options (technical key = label): {options}. "
    "Rebuild the workflow JSON now, using one of these keys or labels for \"{field}\".")
SUPPORTED_TEXT = _lt(
    "Workflows built from the chat run when a record is created, updated or deleted, can check "
    "conditions that must all match, and can show a warning or notification, send an email or SMS "
    "to someone linked to the record, schedule an activity, set a field, or run a reusable workflow")
PLACEHOLDER_RE = re.compile(
    r'\{\{?\s*(?:object\.|record\.|current_record\.)?([a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)*)\s*\}?\}')
OPERATOR_LABELS = {'=': _lt("is"), '!=': _lt("is not"), '>': _lt("is greater than"), '<': _lt("is less than"),
                   '>=': _lt("is at least"), '<=': _lt("is at most"), 'set': _lt("is set"),
                   'not_set': _lt("is not set"), 'in': _lt("includes"), 'not in': _lt("does not include")}
ROLE_LABELS = {
    'current_user': _lt("The user who made the change"),
    'assigned_user': _lt("The responsible user of the record"),
    'customer': _lt("The customer of the record"),
    'partner': _lt("The contact of the record"),
    'employee': _lt("The employee of the record"),
}

class SelectionOptionError(UserError):
    """A selection value the AI chose that the field does not have."""

    def __init__(self, message, field_label='', options_text=''):
        """Keep the field label and its ``"key" = "label"`` options for a retry."""
        super().__init__(message)
        self.field_label = field_label
        self.options_text = options_text


WORKFLOW_PROMPT = """You are a Cyllo 17 workflow automation expert. Convert the user's \
request into a single raw JSON object.

RULES:
1. Return RAW JSON only: no markdown, no explanation, no preamble.
2. Top-level keys: "object", "trigger", "conditions", "actions", and optionally "notes".
3. Strings in double quotes, numbers unquoted, booleans true/false.
4. When unsure, pick the most reasonable default.
5. NEVER replace a step you cannot build with a different one. Only if the request needs one of
   these, return ONLY {"unsupported": "<code>"} (several codes separated by commas):
   webhook = calling a webhook / URL / API / external system
   create_records = creating, duplicating or deleting records (audit logs, copies, project tasks,
                    quotations); scheduling an activity, call, meeting or to-do is NOT this
   time_based = the workflow itself runs at set times or after a waiting period (every day, at 9 AM,
                weekly, "not confirmed within 7 days"); scheduling an activity, call or to-do is NOT this
   error_handling = "if it fails", try/catch
   loop = looping over lines
   whatsapp = WhatsApp
   open_screen = opening a screen or list
   while_editing = running while a form is being edited, before it is saved
   users = user accounts (res.users)
   multiple_triggers = more than one trigger, e.g. "created or deleted"
   or_conditions = conditions joined with OR
   field_from_field = setting a field from another field's value
   Anything else, including record values in an email or SMS text, IS supported: build it.
   Roles are NOT unsupported: the customer, vendor, contact, salesperson, sales manager, buyer,
   accountant, owner, responsible or assigned user, employee, "me" or the current user all map to a
   recipient_role / assignee_role (manager, salesperson, buyer, accountant = assigned_user).
   Never return "unsupported" because of who receives an email or SMS: always pick the closest
   recipient_role (their own email address or phone number on the record is used automatically).
   An activity deadline such as "in 3 days" is NOT unsupported either: build the Activity with
   "deadline": "" and explain it in "notes".
6. "notes": a list of short sentences for anything the user asked that the workflow will do
   differently (e.g. a relative deadline such as "in 3 days" that cannot be set).

"object": the Cyllo technical model name, e.g.
  Sales Order=sale.order | Purchase Order=purchase.order | Invoice/Bill=account.move
  Contact/Partner=res.partner | Product=product.template | Product Variant=product.product
  Employee=hr.employee | CRM Lead=crm.lead | Project Task=project.task
  Stock Picking=stock.picking | Manufacturing Order=mrp.production | Expense=hr.expense
  Leave/Time Off=hr.leave | Payslip=hr.payslip | Helpdesk Ticket=helpdesk.ticket

"trigger": exactly one of "On Create" | "On Write" | "On Unlink"
  posted/confirmed/validated/approved/done = On Write
  created/new/added/submitted = On Create
  deleted/removed = On Unlink
  ambiguous = On Write

"conditions": array ([] if none). Each item:
  {"field": "<field or dotted.path>", "operator": "="|"!="|">"|"<"|">="|"<=", "value": <str|num|bool>}
  Use field names of the object, or a dotted path through a relation, e.g. "order_line.discount".
  Common fields:
    sale.order: state(draft|sent|sale|done|cancel), amount_total, partner_id; lines: order_line.product_uom_qty, .price_unit, .discount
    purchase.order: state(draft|sent|purchase|done|cancel), amount_total
    account.move: state(draft|posted|cancel), amount_total, payment_state, move_type
    crm.lead: expected_revenue, stage_id, probability, priority(0=Low|1=Medium|2=High|3=Very High)
    hr.leave: state(draft|confirm|validate1|validate|refuse), number_of_days
    project.task: stage_id, priority(0=Low|1=High)
    res.partner: country_id, category_id, customer_rank, supplier_rank, is_company
  Selection fields use technical keys ("posted", not "Posted") or their label ("High"); use "=", never "==".
  Relational fields (stage_id, country_id, user_id...) take the record's name, e.g. "Won", "India".
  "is empty" = {"operator":"=","value":null}; "is not empty" = {"operator":"!=","value":null}.
  To put a record value in a Mail body or SMS message, write the field name in braces, e.g. {name}.
  Mail subjects, activity summaries and warnings are fixed text: never put braces in them.

"actions": array with at least one item, using these exact types:
  Warning (error): {"type":"Warning","label":"...","warning_type":"error","warning":"UserError"|"ValidationError"|"AccessError","message":"..."}
  Warning (notification): {"type":"Warning","label":"...","warning_type":"notification","notification_type":"success"|"info"|"warning"|"danger","notification_title":"...","message":"...","sticky":true|false}
  Mail: {"type":"Mail","label":"...","subject":"...","body":"...","recipient_role":"current_user"|"assigned_user"|"customer"|"partner"|"employee"}
  SMS: {"type":"SMS","label":"...","message":"<max 160 chars>","recipient_role":"current_user"|"assigned_user"|"customer"|"partner"|"employee"}
  Activity: {"type":"Activity","label":"...","activity_type_name":"Email"|"Call"|"Meeting"|"To-Do"|"Upload Document","summary":"...","assignee_role":"current_user"|"assigned_user","deadline":"YYYY-MM-DD or empty"}
  Write: {"type":"Write","label":"...","field":"<technical field of the object>","value":<str|num|bool>}
  Reuse Automation (only when the user names an existing reusable workflow): {"type":"Reuse Automation","label":"...","reuse_automation_name":"<exact name>"}

EXAMPLE:
Request: Send an email when an invoice is posted and the amount is over 2000
{"object":"account.move","trigger":"On Write","conditions":[{"field":"state","operator":"=","value":"posted"},{"field":"amount_total","operator":">","value":2000}],"actions":[{"type":"Mail","label":"High Value Invoice Alert","subject":"Invoice posted above 2000","body":"An invoice above 2000 was posted. Please review.","recipient_role":"assigned_user"}]}"""

UPDATE_PROMPT = """

CURRENT WORKFLOW:
- The user is adding to an EXISTING workflow; do not create a new one.
- Keep the object exactly "{object}" and the trigger exactly "{trigger}".
- Actions already on the workflow: {actions}.
- Return only the NEW action(s) the user asks for; do not repeat existing ones.
- Keep "conditions" as [] unless the user explicitly asks for a new condition."""

REUSABLE_PROMPT = """

CURRENT WORKFLOW:
- The user is creating a GENERIC REUSABLE workflow that does not depend on one model.
- Use an empty string for "object" and set "conditions" to [] unless asked for."""


class CylloAiWorkflowBuilder(models.AbstractModel):
    _name = 'cyllo.ai.workflow.builder'
    _description = 'Cyllo AI Workflow Builder'

    @api.model
    def _is_available(self):
        """True when the Workflow Automation app is installed."""
        return 'work.auto' in self.env

    @api.model
    def generate(self, request, workflow_context=None):
        """Build a validated workflow structure from a plain-language request.

        :param workflow_context: what the builder screen has open:
            ``{has_workflow, object, trigger, existing_actions, reusable}``.
        :return: ``{mode, object, trigger, conditions, actions}`` where mode is
            ``create``, ``update`` (append actions) or ``reusable_create``.
        :raise UserError: with a message the user (or the agent) can act on.
        """
        if not self._is_available():
            raise UserError(_("Building workflows needs the Workflow Automation app."))
        request = str(request or '').strip()
        if not request:
            raise UserError(_("Describe the workflow you want to build."))
        context = workflow_context if isinstance(workflow_context, dict) else {}
        if context.get('error'):
            raise UserError(context['error'])
        mode = self._mode(context)
        prompt = WORKFLOW_PROMPT
        if mode == 'update':
            prompt += UPDATE_PROMPT.format(
                object=context.get('object') or '', trigger=context.get('trigger') or '',
                actions=', '.join(context.get('existing_actions') or []) or 'none')
        elif mode == 'reusable_create':
            prompt += REUSABLE_PROMPT
        messages = [{'role': 'system', 'content': prompt}, {'role': 'user', 'content': request}]
        raw = self._complete(messages)
        data = self._parse(raw)
        if data.get('unsupported') and not self._unsupported_reasons(data['unsupported']):
            raw = self._complete(messages + [{'role': 'assistant', 'content': raw},
                                             {'role': 'user', 'content': RECHECK_PROMPT}])
            data = self._parse(raw)
        elif self._activity_marked_as_record(request, data):
            raw = self._complete(messages + [{'role': 'assistant', 'content': raw},
                                             {'role': 'user', 'content': ACTIVITY_RECHECK_PROMPT}])
            data = self._parse(raw)
        try:
            return self._build(request, data, mode, context)
        except SelectionOptionError as error:
            raw = self._complete(messages + [
                {'role': 'assistant', 'content': raw},
                {'role': 'user', 'content': SELECTION_RECHECK_PROMPT.format(
                    error=error.args[0], field=error.field_label, options=error.options_text)}])
            return self._build(request, self._parse(raw), mode, context)

    def _build(self, request, data, mode, context):
        """Check the parsed AI reply and turn it into the workflow structure."""
        self._check_request(request, data)
        if data.get('unsupported'):
            reasons = self._unsupported_reasons(data['unsupported']) or [self._text(data['unsupported'])]
            raise UserError(_("This cannot be built from the chat: %(reason)s. %(supported)s.",
                              reason='; '.join(reasons).rstrip('.'), supported=str(SUPPORTED_TEXT)))
        if mode == 'update':
            data['object'] = context.get('object') or ''
            data['trigger'] = context.get('trigger') or ''
            data.setdefault('conditions', [])
        elif mode == 'reusable_create':
            data['object'] = ''
            data.setdefault('conditions', [])
        workflow = self._validate(data, mode)
        workflow['notes'] = self._notes(request, data, workflow)
        workflow['mode'] = mode
        return workflow

    def _complete(self, messages):
        """The AI's raw reply to ``messages``, with service failures as a UserError."""
        try:
            return LLMClient(self.env).complete(messages)
        except UserError:
            raise
        except Exception as error:
            raise UserError(_("The AI service returned an error: %s", error)) from error

    @staticmethod
    def _activity_marked_as_record(request, data):
        """True when the AI refused an activity request ("create a To-Do") as
        record creation; scheduling an activity is supported."""
        codes = re.findall(r'[a-z_]+', str(data.get('unsupported') or '').lower())
        return 'create_records' in codes and bool(ACTIVITY_RE.search(request))

    def _unsupported_reasons(self, value):
        """Readable reasons, in the user's language, for the unsupported codes
        the AI returned."""
        codes = re.findall(r'[a-z_]+', str(value).lower())
        reasons = []
        for code in dict.fromkeys(codes):
            if code in UNSUPPORTED:
                reasons.append(str(UNSUPPORTED[code]))
        return reasons

    def _check_request(self, request, data):
        """Refuse requests the builder would silently build differently."""
        actions = data.get('actions') if isinstance(data.get('actions'), list) else []
        kinds = {action.get('type') for action in actions if isinstance(action, dict)}
        if data.get('unsupported'):
            kinds |= {'Mail', 'SMS'}
        address = EMAIL_RE.search(request) if 'Mail' in kinds else None
        if not address and 'SMS' in kinds:
            address = next((match for match in PHONE_RE.finditer(request)
                            if len(re.sub(r'\D', '', match.group(0))) >= 9), None)
        if address:
            raise UserError(_(
                "Sending to a fixed address (%(address)s) is not supported. A workflow email or SMS goes to "
                "the customer, the contact, the employee or the responsible user of the record, or to the "
                "person who makes the change.", address=address.group(0)))

    def _notes(self, request, data, workflow):
        """What the workflow will do differently from the request, shown on the card."""
        notes = [self._text(note)[:300] for note in data.get('notes') or []
                 if isinstance(note, str) and note.strip()] if isinstance(data.get('notes'), list) else []
        actions = workflow['actions']
        if RELATIVE_DEADLINE_RE.search(request) and any(
                action['type'] == 'Activity' and not action.get('deadline') for action in actions):
            notes.append(_("The activity will be due on the day the workflow runs; a deadline such as "
                           "\"in 3 days\" cannot be set from the chat."))
        if NOTIFY_ME_RE.search(request) and any(
                action.get('recipient_role') == 'current_user' or action.get('assignee_role') == 'current_user'
                or action.get('warning_type') == 'notification' for action in actions):
            notes.append(_("This goes to the person who makes the change, which may not be you."))
        unique = []
        for note in notes:
            if note not in unique:
                unique.append(note)
        return unique[:5]

    @staticmethod
    def _mode(context):
        """What to do with the canvas: start a workflow, extend it, or a
        generic reusable one."""
        if context.get('has_workflow'):
            return 'update'
        if context.get('reusable'):
            return 'reusable_create'
        return 'create'

    @staticmethod
    def _parse(raw):
        """Parse the model's JSON, tolerating code fences or extra prose."""
        text = re.sub(r'^```[a-zA-Z]*\s*|\s*```$', '', (raw or '').strip().lstrip('﻿'))
        match = re.search(r'\{.*\}', text, re.S)
        try:
            data = json.loads(match.group(0) if match else text)
        except (TypeError, ValueError) as error:
            raise UserError(_("The AI reply could not be read. Please rephrase the request.")) from error
        if not isinstance(data, dict):
            raise UserError(_("The AI reply could not be read. Please rephrase the request."))
        return data

    def _validate(self, data, mode):
        """Check the structure against the allowed lists and the database schema."""
        model_name = str(data.get('object') or '').strip()
        trigger = data.get('trigger')
        if trigger not in TRIGGERS:
            raise UserError(_("Unknown trigger %(trigger)r; use one of: %(allowed)s.",
                              trigger=trigger, allowed=', '.join(TRIGGERS)))
        Model = None
        if mode != 'reusable_create':
            Model = self._model(model_name)
        conditions = data.get('conditions') if isinstance(data.get('conditions'), list) else []
        clean_conditions = [self._condition(item, Model) for item in conditions]
        actions = data.get('actions')
        if not isinstance(actions, list) or not actions:
            raise UserError(_("No action was found. Say what should happen, e.g. send an "
                              "email or schedule an activity."))
        return {
            'object': model_name if Model is not None else '',
            'trigger': trigger,
            'conditions': clean_conditions,
            'actions': [self._action(item, Model) for item in actions],
        }

    def _model(self, model_name):
        """The target model, if it exists, is a regular business model and the
        user may read it."""
        if not model_name or model_name not in self.env:
            raise UserError(_("The model %r is not available in this database.", model_name))
        Model = self.env[model_name]
        if Model._abstract or Model._transient or model_name.startswith(BLOCKED_MODEL_PREFIXES):
            raise UserError(_("Workflows cannot be built on %r.", model_name))
        if not Model.check_access_rights('read', raise_exception=False):
            raise UserError(_("You do not have access to %r.", model_name))
        return Model

    def _condition(self, item, Model):
        """One validated condition ``{field, operator, value}``."""
        if not isinstance(item, dict):
            raise UserError(_("A condition could not be read."))
        path = str(item.get('field') or '').strip()
        operator = '=' if item.get('operator') == '==' else item.get('operator')
        value = item.get('value')
        if operator not in OPERATORS:
            raise UserError(_("Unsupported operator %r in a condition.", operator))
        if isinstance(value, (dict, list)):
            raise UserError(_("Condition values must be plain values."))
        if Model is not None:
            field = self._field_path(Model, path)
            operator, value = self._condition_value(field, operator, value)
        return {'field': path, 'operator': operator, 'value': value}

    def _condition_value(self, field, operator, value):
        """The operator and value the Condition node compares for ``field``.

        Blank values become "is set" checks, record names become ids and
        selection labels become their keys.
        """
        if value is None or value == '' or (value is False and field.type != 'boolean'):
            if operator not in ('=', '!='):
                raise UserError(_("%s can only be checked for being empty or not.", field.string))
            if field.type not in BLANK_CHECK_TYPES:
                raise UserError(_("Checking whether %s is empty is not supported in a workflow condition.",
                                  field.string))
            return ('not_set' if operator == '=' else 'set'), False
        if field.type == 'boolean':
            if operator not in ('=', '!='):
                raise UserError(_("%s can only be compared with 'is' or 'is not'.", field.string))
            if self._typed_value(field, value):
                return ('!=' if operator == '=' else '='), False
            return operator, False
        if field.type in ('many2one', 'many2many', 'one2many'):
            if operator not in ('=', '!='):
                raise UserError(_("%s can only be compared with 'is' or 'is not'.", field.string))
            record_id = self._record_id(field, value)
            if field.type == 'many2one':
                return operator, record_id
            return ('in' if operator == '=' else 'not in'), [record_id]
        return operator, self._typed_value(field, value)

    def _typed_value(self, field, value):
        """``value`` converted to the type of a scalar ``field``."""
        if field.type == 'selection':
            return self._selection_key(field, value)
        if field.type == 'boolean':
            text = str(value).strip().lower()
            if value is True or text in ('true', 'yes', '1'):
                return True
            if value is False or text in ('false', 'no', '0'):
                return False
            raise UserError(_("%(field)s must be yes or no, not %(value)r.", field=field.string, value=value))
        if field.type in ('integer', 'float', 'monetary'):
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise UserError(_("%(field)s must be compared with a number, not %(value)r.",
                                  field=field.string, value=value)) from None
            return int(number) if field.type == 'integer' or number.is_integer() else number
        if field.type in ('date', 'datetime'):
            try:
                if field.type == 'date':
                    parsed = fields.Date.to_string(fields.Date.to_date(value))
                else:
                    parsed = fields.Datetime.to_string(fields.Datetime.to_datetime(value))
            except (TypeError, ValueError):
                parsed = None
            if not parsed:
                raise UserError(_("%(field)s must be compared with a fixed date such as 2026-01-31, not "
                                  "%(value)r; relative dates like \"7 days ago\" are not supported.",
                                  field=field.string, value=value))
            return parsed
        return value

    def _selection_key(self, field, value):
        """The key of the ``field`` option given by its key or its label."""
        options = field._description_selection(self.env)
        text = str(value).strip()
        for key, label in options:
            if text == str(key):
                return key
        for key, label in options:
            if text.lower() in (str(key).lower(), str(label).lower()):
                return key
        raise SelectionOptionError(
            _("%(field)s has no option %(value)r; use one of: %(options)s.",
              field=field.string, value=value, options=', '.join(str(label) for _key, label in options)),
            field_label=field.string,
            options_text=', '.join(f'"{key}" = "{label}"' for key, label in options))

    def _record_id(self, field, value):
        """Id of the record of ``field``'s model given by its id or its name."""
        Comodel = self.env[field.comodel_name]
        model_label = self.env['ir.model']._get(field.comodel_name).name or field.comodel_name
        if not isinstance(value, bool) and str(value).strip().isdigit():
            record = Comodel.browse(int(value)).exists()
            if record:
                return record.id
        elif not isinstance(value, bool):
            text = str(value).strip()
            matches = Comodel.name_search(text, operator='=ilike', limit=5) \
                or Comodel.name_search(text, operator='ilike', limit=5)
            if len(matches) == 1:
                return matches[0][0]
            if matches:
                raise UserError(_("More than one %(model)s matches %(value)r: %(names)s. Use the exact name.",
                                  model=model_label, value=value,
                                  names=', '.join(name for _id, name in matches)))
        raise UserError(_("No %(model)s named %(value)r was found.", model=model_label, value=value))

    def _field_path(self, Model, path):
        """Follow a dotted field path and return the last field."""
        if not path or not re.fullmatch(r'[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)*', path):
            raise UserError(_("Invalid field %r.", path))
        current, field = Model, None
        for index, name in enumerate(path.split('.')):
            field = current._fields.get(name)
            if field is None:
                raise UserError(_("%(model)s has no field %(field)r.",
                                  model=current._name, field=name))
            if index < path.count('.'):
                if not field.relational:
                    raise UserError(_("%r is not a relation and cannot be followed.", name))
                current = self.env[field.comodel_name]
        return field

    def _action(self, item, Model):
        """One validated action from the allowed list."""
        if not isinstance(item, dict) or item.get('type') not in ACTION_TYPES:
            kind = item.get('type') if isinstance(item, dict) else item
            raise UserError(_("Unsupported action %(kind)r; use one of: %(allowed)s.",
                              kind=kind, allowed=', '.join(ACTION_TYPES)))
        kind = item['type']
        action = {'type': kind, 'label': self._text(item.get('label')) or kind}
        if kind == 'Warning':
            if item.get('warning_type') == 'notification':
                action.update({
                    'warning_type': 'notification',
                    'notification_type': item.get('notification_type')
                    if item.get('notification_type') in NOTIFICATION_TYPES else 'info',
                    'notification_title': self._literal_text(item.get('notification_title')) or action['label'],
                    'message': self._literal_text(item.get('message')),
                    'sticky': item.get('sticky') is True,
                })
            else:
                action.update({
                    'warning_type': 'error',
                    'warning': item.get('warning') if item.get('warning') in WARNING_ERRORS else 'UserError',
                    'message': self._literal_text(item.get('message')) or _("Please review this record."),
                })
        elif kind == 'Mail':
            action.update({
                'subject': self._placeholders(self._text(item.get('subject')), None) or action['label'],
                'body': self._placeholders(self._text(item.get('body')), Model),
                'recipient_role': self._choice(item.get('recipient_role'), RECIPIENT_ROLES),
            })
        elif kind == 'SMS':
            action.update({
                'message': self._placeholders(self._text(item.get('message'))[:SMS_CHARS], Model),
                'recipient_role': self._choice(item.get('recipient_role'), RECIPIENT_ROLES),
            })
        elif kind == 'Activity':
            deadline = str(item.get('deadline') or '').strip()
            action.update({
                'activity_type_name': self._choice(item.get('activity_type_name'), ACTIVITY_TYPES,
                                                   default='To-Do'),
                'summary': self._placeholders(self._text(item.get('summary')), None) or action['label'],
                'assignee_role': self._choice(item.get('assignee_role'), ASSIGNEE_ROLES),
                'deadline': deadline if re.fullmatch(r'\d{4}-\d{2}-\d{2}', deadline) else '',
            })
        elif kind == 'Write':
            if Model is None:
                raise UserError(_("A reusable workflow cannot write a field of a specific model."))
            path = str(item.get('field') or '').strip()
            if '.' in path:
                raise UserError(_("A workflow can only set fields of the %s itself, not of its lines or "
                                  "related records.", Model._description or Model._name))
            field = self._field_path(Model, path)
            if field.readonly or field.type in ('binary', 'one2many'):
                raise UserError(_("%s is filled in automatically and cannot be set by a workflow.",
                                  field.string))
            value = item.get('value')
            if isinstance(value, dict):
                raise UserError(_("Write values must be plain values."))
            action.update({'field': field.name, 'value': self._write_value(field, value)})
        elif kind == 'Reuse Automation':
            name = self._text(item.get('reuse_automation_name'))
            if not name:
                raise UserError(_("Name the reusable workflow to run."))
            action['reuse_automation_name'] = self._reusable_name(name)
        return action

    def _reusable_name(self, name):
        """Name of the active reusable workflow the user means, or an error
        listing the ones that exist."""
        Workflow = self.env['work.auto']
        for operator in ('=', '=ilike', 'ilike'):
            found = Workflow.search([('is_reusable', '=', True), ('name', operator, name)], limit=2)
            if len(found) == 1:
                return found.name
        available = Workflow.search([('is_reusable', '=', True)], limit=10).mapped('name')
        if not available:
            raise UserError(_("There is no reusable workflow named %r; no reusable workflows exist yet.", name))
        raise UserError(_("There is no single reusable workflow named %(name)r. Reusable workflows: %(names)s.",
                          name=name, names=', '.join(available)))

    def _placeholders(self, text, Model):
        """Turn ``{name}`` / ``{{object.name}}`` placeholders into the
        ``{{ current_record.name }}`` references the Mail and SMS nodes render.

        Placeholders for fields ``Model`` does not have (or every placeholder
        when ``Model`` is None, e.g. a subject, which is plain text) are
        dropped, and stray braces are removed so the text cannot break the
        generated code.
        """
        parts = []
        position = 0
        for match in PLACEHOLDER_RE.finditer(text or ''):
            parts.append(text[position:match.start()].replace('{', '').replace('}', ''))
            position = match.end()
            path = match.group(1)
            field = None
            if Model is not None:
                try:
                    field = self._field_path(Model, path)
                except UserError:
                    field = None
            if field is None:
                continue
            if field.type == 'many2one':
                path += '.display_name'
            elif field.type in ('many2many', 'one2many'):
                path = "', '.join(current_record.%s.mapped('display_name'))" % path
                parts.append('{{ %s }}' % path)
                continue
            parts.append('{{ current_record.%s }}' % path)
        parts.append((text or '')[position:].replace('{', '').replace('}', ''))
        text = re.sub(r' +([,.;:!?])', r'\1', re.sub(r' {2,}', ' ', ''.join(parts)))
        text = re.sub(r'[:;]+(?=[,.;:!?]|$)', '', text)
        return text.strip(' ,;:')

    def _literal_text(self, value):
        """Text the Warning node puts inside a Python string literal, without
        placeholders, quotes, backslashes or line breaks that would break it."""
        text = self._placeholders(self._text(value), None)
        text = re.sub(r'\s*\n\s*', ' ', text).replace('\\', '/')
        return text.replace('"', '”').replace("'", '’')

    def _write_value(self, field, value):
        """``value`` converted to what a Write node stores in ``field``."""
        blank = value is None or value == '' or value is False
        if field.type == 'many2one':
            return False if blank else self._record_id(field, value)
        if field.type in ('many2many', 'one2many'):
            values = value if isinstance(value, list) else [value]
            return [self._record_id(field, item) for item in values
                    if item is not None and item != '' and item is not False]
        if blank and field.type != 'boolean':
            return False
        if isinstance(value, list):
            raise UserError(_("%s takes a single value.", field.string))
        return self._typed_value(field, value)

    @api.model
    def summarize(self, workflow, mode='create'):
        """Readable details of a workflow, shown to the user for confirmation.

        Uses field labels and selection labels read through the ORM.

        :return: ``{mode, model, trigger, conditions: [str], actions:
            [{type, label, details: [str]}]}``.
        """
        model_name = workflow.get('object') or ''
        Model = self.env[model_name] if model_name in self.env else None
        model_label = ''
        if Model is not None:
            model_label = self.env['ir.model']._get(model_name).name or model_name
        actions = workflow.get('actions') or []
        return {
            'mode': mode,
            'name': '%s: %s' % (model_label or _("Reusable"),
                                ', '.join(action.get('label') or action['type'] for action in actions)),
            'model': model_label or _("Any model (reusable)"),
            'trigger': workflow.get('trigger') or '',
            'conditions': [self._condition_text(item, Model) for item in workflow.get('conditions') or []],
            'actions': [{
                'type': action['type'],
                'label': action.get('label') or action['type'],
                'details': self._action_details(action, Model),
            } for action in actions],
            'notes': list(workflow.get('notes') or []),
        }

    def _condition_text(self, condition, Model):
        """``Customer > Country is Belgium`` style text of one condition."""
        label, field = condition['field'], None
        if Model is not None:
            labels, current = [], Model
            for name in condition['field'].split('.'):
                field = current._fields[name]
                labels.append(field.string or name)
                if field.relational:
                    current = self.env[field.comodel_name]
            label = ' > '.join(labels)
        operator = str(OPERATOR_LABELS.get(condition['operator'], condition['operator']))
        if condition['operator'] in ('set', 'not_set'):
            return f"{label} {operator}"
        return f"{label} {operator} {self._value_text(field, condition['value'])}"

    def _value_text(self, field, value):
        """A condition or write value as the user sees it."""
        if field is not None and field.relational:
            if not value:
                return _("(empty)")
            ids = value if isinstance(value, list) else [value]
            return ', '.join(self.env[field.comodel_name].browse(ids).exists().mapped('display_name'))
        if isinstance(value, bool):
            return _("Yes") if value else _("No")
        if field is not None and field.type == 'selection':
            return dict(field._description_selection(self.env)).get(value, value)
        return str(value)

    def _action_details(self, action, Model):
        """Lines describing what one action will do."""
        kind = action['type']
        role = str(ROLE_LABELS.get(action.get('recipient_role') or action.get('assignee_role'), ''))
        if kind == 'Mail':
            return [_("To: %s", role), _("Subject: %s", action['subject']),
                    _("Message: %s", action['body'] or '-')]
        if kind == 'SMS':
            return [_("To: %s", role), _("Message: %s", action['message'] or '-')]
        if kind == 'Activity':
            return [_("Type: %s", action['activity_type_name']), _("Summary: %s", action['summary']),
                    _("Assigned to: %s", role),
                    _("Due: %s", action['deadline'] or _("the day the workflow runs"))]
        if kind == 'Warning' and action.get('warning_type') == 'notification':
            return [_("Shows a %(kind)s notification: %(title)s",
                      kind=action['notification_type'], title=action['notification_title']),
                    _("Message: %s", action['message'] or '-')]
        if kind == 'Warning':
            return [_("Stops the change with an error (%s)", action['warning']),
                    _("Message: %s", action['message'])]
        if kind == 'Write':
            field = Model._fields[action['field']]
            return [_("Sets %(field)s to %(value)s", field=field.string or field.name,
                      value=self._value_text(field, action['value']))]
        if kind == 'Reuse Automation':
            return [_("Runs the reusable workflow: %s", action['reuse_automation_name'])]
        return []

    @staticmethod
    def _text(value):
        """Plain text, trimmed and shortened."""
        return str(value or '').strip()[:TEXT_CHARS]

    @staticmethod
    def _choice(value, allowed, default=None):
        """``value`` when it is one of ``allowed``, else the default (first)."""
        return value if value in allowed else (default or allowed[0])
