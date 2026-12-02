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
import importlib
import io
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import zipfile
import copy
from datetime import date

from lxml import etree

from odoo import api, models, tools, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Field types that carry relational targets — we attempt XML-ID resolution
# for many2one; many2many are exported as literal IDs with a warning.
_RELATIONAL_TTYPES = {'many2one', 'many2many', 'one2many'}

# The namespace Cyllo Studio anchors the views it creates under. It is not a
# real module — nothing on disk is called this — which is why its ids have to
# be rewritten on the way out of a database.
_STUDIO_PSEUDO_MODULE = 'cy_studio'

# Where the exporter anchors a record that had no XML ID of its own.
_EXPORT_PSEUDO_MODULE = '__export__'

# Module name Studio stamps on the ir.model.data row of a report it creates,
# so that ir.actions.report.report_name resolves through env.ref()
# (see ir_actions_report.action_create_blank_report).
_STUDIO_REPORT_MODULE = 'cyllo_studio_custom'

# A single xpath step that identifies its node by position: "field[14]".
_POSITIONAL_STEP = re.compile(r'^([A-Za-z_][\w.-]*)\[(\d+)\]$')


class _RollbackArch(Exception):
    """Carries an arch out of a savepoint that must always be rolled back."""

    def __init__(self, arch):
        super().__init__('rollback')
        self.arch = arch

# Models whose records we never try to inline (they are owned by other modules
# and will always exist on the target database).
_SKIP_INLINE_MODELS = {
    'res.groups', 'res.users', 'ir.model', 'ir.model.fields',
    'ir.ui.view', 'ir.actions.act_window',
    'account.account', 'account.journal', 'account.tax', 'account.tax.group',
    'account.fiscal.position', 'product.uom', 'product.uom.category',
    'res.currency', 'res.country', 'res.country.state', 'res.bank',
}


class CylloStudioExport(models.TransientModel):
    """
    Cyllo Studio Module Export / Import helper.

    This transient model is used only as a service object — no records are
    stored beyond the current transaction.  The controller calls
    ``build_module_zip`` directly; there is no Odoo wizard form view.
    """

    _name = 'cyllo.studio.export'
    _description = 'Cyllo Studio Module Export Helper'

    # ------------------------------------------------------------------ #
    #   Internal helpers                                                   #
    # ------------------------------------------------------------------ #

    @api.model
    def _get_xml_id(self, record):
        """
        Return the most specific XML ID for *record* (preferring
        the addon's own ID over ``base.*``), or ``None`` if none exists.
        """
        if not record:
            return None
        xmlid = record.get_external_id().get(record.id)
        return xmlid or None

    @api.model
    @tools.ormcache()
    def _installed_module_names(self):
        """
        Names of every module installed on this database.  Cached on the
        registry — installing or upgrading a module clears it.
        """
        return frozenset(
            self.env['ir.module.module'].sudo()
                .search([('state', '=', 'installed')]).mapped('name')
        )

    @api.model
    def _safe_xml_id(self, xml_id):
        """
        Make *xml_id* safe to write into a generated data file.

        Odoo's data loader (``convert.py::_test_xml_id``) refuses any
        ``module.name`` reference whose module is not installed on the target
        database, and refuses more than one dot in the id.  Studio views are
        anchored under the pseudo-module ``cy_studio`` and auto-generated ids
        under ``__export__`` — neither is a real module, so such ids are
        flattened into the generated module's own namespace
        (``cy_studio.sale_order_form_view_x`` →
        ``cy_studio_sale_order_form_view_x``).  The same flattening is applied
        to ``id=""`` and to every ``ref=""``, so cross-references between the
        exported records keep pointing at each other.
        """
        if not xml_id or '.' not in xml_id:
            return xml_id
        module, name = xml_id.split('.', 1)
        if module in self._installed_module_names():
            # Real module: keep the reference as-is, but a second dot in the
            # name part would still be rejected by the loader.
            return xml_id if '.' not in name else f'{module}.{name.replace(".", "_")}'
        return f'{module}_{name}'.replace('.', '_')

    @api.model
    def _reference_arch(self, view):
        """
        The arch *view* is applied against: the root view combined with every
        inherited view Odoo applies before it.

        Obtained by deactivating *view* and everything ordered after it inside
        a savepoint that is always rolled back — this reuses Odoo's own
        inheritance machinery instead of reimplementing its ordering.
        """
        root = view.inherit_id
        while root.inherit_id:
            root = root.inherit_id
        if not root:
            return None

        key = (view.priority, view.id)
        later = root._get_inheriting_views().filtered(
            lambda v: v.id != root.id and (v.priority, v.id) >= key
        )
        try:
            # savepoint() flushes everything pending BEFORE opening, so only
            # the deactivation below is inside it and gets rolled back.
            with self.env.cr.savepoint():
                later.write({'active': False})
                self.env.flush_all()
                self.env.registry.clear_cache()
                arch = copy.deepcopy(root._get_combined_arch())
                raise _RollbackArch(arch)
        finally:
            # The rollback undid the write in the database but not in the ORM
            # cache — drop it, or the rest of the export reads views as archived.
            self.env.invalidate_all()
            self.env.registry.clear_cache()

    @api.model
    def _portable_xpath_expr(self, expr, tree, warnings, view):
        """
        Rewrite the positional predicates of *expr* into name-based ones.

        Studio records where a user clicked, so it emits paths like
        ``//form/sheet/group/group[2]/field[14]``.  That index counts the
        nodes of the *combined* parent view on the database it was recorded
        on: install the module somewhere with one more module contributing a
        field to that group and the xpath silently points at the wrong node,
        or fails to match at all ("Element cannot be located in parent view").
        ``field[@name='medium_id']`` survives all of that.

        A step is only rewritten when the node carries a ``name`` and no
        sibling of the same tag shares it — otherwise the index is the only
        thing that identifies it and is kept.
        """
        if '[' not in expr:
            return expr
        if expr.startswith('//'):
            prefix, rest = '//', expr[2:]
        elif expr.startswith('/'):
            prefix, rest = '/', expr[1:]
        else:
            return expr

        done = []
        for step in rest.split('/'):
            match = _POSITIONAL_STEP.match(step)
            if not match or not done:
                # A leading positional step ("//field[3]") means "every third
                # field of its parent" — not a single node; leave it alone.
                done.append(step)
                continue
            tag, index = match.group(1), int(match.group(2))
            parents = tree.xpath(prefix + '/'.join(done))
            if len(parents) != 1:
                done.append(step)
                continue
            siblings = parents[0].findall(tag)
            if index > len(siblings):
                done.append(step)
                continue
            name = siblings[index - 1].get('name')
            if name and sum(1 for s in siblings if s.get('name') == name) == 1:
                done.append(f"{tag}[@name='{name}']")
            else:
                done.append(step)

        new_expr = prefix + '/'.join(done)
        if new_expr != expr:
            warnings.append(
                f'Rewrote xpath "{expr}" to "{new_expr}" in view '
                f'"{view.name}" ({view.id}): the original targets a position '
                f'in the parent view, which does not survive a different set '
                f'of installed modules on the target database.'
            )
        return new_expr

    @api.model
    def _portable_arch(self, view, warnings):
        """
        Return *view*'s arch with every positional xpath made name-based where
        possible.  Falls back to the arch as stored if anything about the view
        cannot be resolved — a faithful copy beats a half-rewritten one.
        """
        arch = view.arch
        if not view.inherit_id or 'xpath' not in (arch or ''):
            return arch

        try:
            spec_tree = etree.fromstring(arch.encode())
        except etree.XMLSyntaxError:
            return arch

        specs = spec_tree.xpath('//xpath[@expr]')
        if not specs:
            return arch

        try:
            tree = self._reference_arch(view)
        except _RollbackArch as rollback:
            tree = rollback.arch
        except Exception as err:          # pragma: no cover - defensive
            warnings.append(
                f'Could not resolve the parent view of "{view.name}" ({view.id}); '
                f'its xpaths are exported as recorded ({err}). They may not '
                f'match on a database with a different set of modules.'
            )
            return arch
        if tree is None:
            return arch

        View = self.env['ir.ui.view']
        for spec in specs:
            spec.set('expr', self._portable_xpath_expr(
                spec.get('expr'), tree, warnings, view))
            # Apply the spec so the next one resolves against the tree as it
            # will actually be when that spec runs.
            try:
                tree = View.apply_inheritance_specs(tree, copy.deepcopy(spec))
            except Exception as err:
                warnings.append(
                    f'Could not replay xpath "{spec.get("expr")}" of view '
                    f'"{view.name}" ({view.id}) while making it portable '
                    f'({err}); the remaining xpaths are exported as recorded.'
                )
                break

        return etree.tostring(spec_tree, encoding='unicode')

    @api.model
    def _strip_excluded_fields_from_arch(self, arch, exclude_fields, warnings, view):
        """
        Remove all references to excluded fields from *arch*.

        Two cases are handled:

        1. **``<xpath>`` blocks targeting an excluded field** — inherited Studio
           views record each change as an ``<xpath expr="...">`` spec.  When the
           expr's final step is ``field[@name='x_foo']`` the whole ``<xpath>``
           block is removed; it exists only to place/configure that field and
           would raise "Element cannot be located in parent view" if the field
           definition is absent.

        2. **Plain ``<field name="..."/>`` nodes** — flat (non-inherited) Studio
           views embed ``<field>`` nodes directly in the arch; those are removed
           too.

        :param arch: XML arch string to process.
        :param exclude_fields: set of field names to strip.
        :param warnings: list to which human-readable notices are appended.
        :param view: the ``ir.ui.view`` record being exported (for the warning
            message).
        :returns: cleaned XML arch string.
        """
        if not arch or not exclude_fields:
            return arch
        try:
            tree = etree.fromstring(arch.encode())
        except etree.XMLSyntaxError:
            return arch

        removed = set()

        # Matches the last xpath step when it targets a field by name predicate,
        # e.g. ...]/field[@name='x_studio_foo']  (single or double quotes)
        _last_field_re = re.compile(
            r'''/field\[@name=(?P<q>['\"])([^'\"]+)(?P=q)\]\s*$'''
        )

        # ---- Pass 1: <xpath> blocks that target an excluded field ----
        for node in list(tree.xpath('//xpath[@expr]')):
            m = _last_field_re.search(node.get('expr', ''))
            if m and m.group(2) in exclude_fields:
                removed.add(m.group(2))
                parent = node.getparent()
                if parent is not None:
                    parent.remove(node)

        # ---- Pass 2: plain <field name="..."/> nodes ----
        for node in list(tree.xpath('//field[@name]')):
            if node.get('name') in exclude_fields:
                removed.add(node.get('name'))
                parent = node.getparent()
                if parent is not None:
                    parent.remove(node)

        if removed:
            warnings.append(
                'Removed excluded field(s) {} from view "{}" ({}) — their '
                'definitions are not exported, so the view could not place '
                'them.'.format(', '.join(sorted(removed)), view.name, view.id)
            )
        return etree.tostring(tree, encoding='unicode')

    @api.model
    def _is_module_owned(self, record):
        """
        True when *record* is data shipped by an installed module (its XML ID
        lives in that module's namespace) rather than data the user created.

        Such records — the ``sale.sale_order_16`` style demo records, for
        instance — are re-created by their own module on every database, and
        the relational ids they carry (demo partners, demo UTM sources, …)
        only exist where that module's demo data was loaded.  Exporting them
        is what makes a generated module fail to install on a clean database.
        """
        xml_id = self._get_xml_id(record)
        if not xml_id or '.' not in xml_id:
            return False
        return xml_id.split('.', 1)[0] in self._installed_module_names()

    @api.model
    def _warn_external_dependency(self, record, field_name, target_xml_id,
                                  warnings, required=False):
        """
        Record a warning for a reference the target database must already
        satisfy — a strict ``ref=""`` that will abort the install if missing.
        """
        kind = 'REQUIRED' if required else 'REFERENCE'
        msg = (
            f'{kind} {record._name}.{field_name} → "{target_xml_id}": this '
            f'external ID must exist on the target database or the module '
            f'will fail to install.'
        )
        if msg not in warnings:
            warnings.append(msg)

    # Prefix shared by every module auto-generated by this exporter.
    _EXPORT_MODULE_PREFIX = 'cyllo_export_'

    @api.model
    def _module_slug(self, model_names):
        """
        Derive a stable, filesystem-safe module name for the given list of
        model technical names.

        The result always starts with ``cyllo_export_`` (required by
        :meth:`build_module_zip`'s ``is_studio_app`` detection which
        checks that every ``ir.model.data`` row is owned by ``__export__``
        or a ``cyllo_export_*`` module).  A ``_multi`` suffix is appended
        when more than one model is exported together.

        :param model_names: list of technical model names (e.g.
            ``['x_cyllo_property']``)
        :returns: module name string
        """
        first = (model_names[0] if model_names else 'unknown').lower()
        slug = self._EXPORT_MODULE_PREFIX + re.sub(r'[^a-z0-9]', '_', first)
        if len(model_names) > 1:
            slug += '_multi'
        return slug

    @api.model
    def _auto_depends(self, model_name):
        """
        Return a sorted list of module names that own the model definition
        itself — these become the generated manifest's ``depends``.
        ``cyllo_studio`` itself is always included.

        **Why only the model-owner, not every field-owner?**
        Scanning all ``ir.model.fields`` for the model drags in every addon
        that ever contributed a field (accounting, stock, CRM …) plus any
        previously-generated export module whose ``adopt_customisations``
        hook re-homed a Studio field into *its* namespace.  That creates a
        circular dependency: export A declares it depends on export B
        (because B owns some Studio fields on the model), and B already
        depends on A.  The model-owner module is the only *structural*
        dependency for the view arch and field definitions; everything else
        is a runtime concern that the target database already provides.
        Previously-generated ``cyllo_export_*`` modules are also explicitly
        excluded from the final list for the same reason.
        """
        mods = {'cyllo_studio'}
        IrModelData = self.env['ir.model.data'].sudo()

        # Module owning the model definition — the one structural dependency.
        model_rec = self.env['ir.model'].sudo().search(
            [('model', '=', model_name)], limit=1
        )
        if model_rec:
            data = IrModelData.search(
                [('model', '=', 'ir.model'), ('res_id', '=', model_rec.id)],
                limit=1,
            )
            if data:
                mods.add(data.module)

            approval_rules = self.env.get('cyllo.studio.approval.rule')
            if approval_rules is not None:
                if approval_rules.sudo().search([('model_id', '=', model_rec.id)], limit=1):
                    mods.add('cyllo_approval')

        installed = self._installed_module_names()
        return sorted(
            m for m in mods
            if (m in installed or m == 'cyllo_studio')
            and not m.startswith(self._EXPORT_MODULE_PREFIX)
        )

    @api.model
    def _collect_ref_modules(self, sections):
        """
        Return the set of module names that are genuinely referenced by the
        records in *sections* — the sources are:

        * Every record's own external ID (e.g.
          ``sale_stock.access_sale_order_stock_worker`` → ``sale_stock``).
        * ``model_id`` and ``group_id`` many2one refs on
          ``ir.model.access`` records.
        * ``model_id`` and ``groups`` (many2many) refs on ``ir.rule``
          records.
        * ``inherit_id`` refs on ``ir.ui.view`` records.

        These are the module namespaces that will appear as
        ``ref="module.name"`` or ``id="module.name"`` in the rendered XML,
        so they must be listed in ``depends`` for a fresh-database install
        to succeed.

        Only modules that are actually installed and are not themselves a
        generated export module are returned.
        """
        mods = set()
        installed = self._installed_module_names()

        def _add(xml_id):
            """Extract and record the module prefix of *xml_id* if valid."""
            if not xml_id or '.' not in xml_id:
                return
            module = xml_id.split('.', 1)[0]
            if module in installed and not module.startswith(self._EXPORT_MODULE_PREFIX):
                mods.add(module)

        for _comment, records, _fields, _is_data in sections:
            if not records:
                continue
            model = records._name

            for rec in records:
                # Own external ID — e.g. sale_stock.access_sale_order_stock_worker
                # → adds sale_stock.
                _add(self._get_xml_id(rec))

                if model == 'ir.model.access':
                    # group_id: the security group's owning module.
                    # (e.g. account.group_account_invoice → account)
                    # NOTE: model_id is intentionally skipped here.
                    # ir.model records are "tagged" by every module that
                    # extends the model, so _get_xml_id(rec.model_id) can
                    # return a random module (e.g. cyllo_appointment instead
                    # of sale) and would pollute depends with unrelated modules.
                    # The model owner is already added by _auto_depends().
                    if rec.group_id:
                        _add(self._get_xml_id(rec.group_id))

                elif model == 'ir.rule':
                    # Same reason: skip model_id, only collect group modules.
                    for grp in rec.groups:
                        _add(self._get_xml_id(grp))

                elif model == 'ir.ui.view':
                    # inherit_id: the parent view's owning module — needed
                    # because the arch references it at install time.
                    # This fires correctly for report-override views (Custom_*)
                    # just as it does for form/list/kanban override views.
                    if rec.inherit_id:
                        _add(self._get_xml_id(rec.inherit_id))

                    if rec.arch and rec.model and rec.model in self.env:
                        try:
                            tree = etree.fromstring(rec.arch.encode())
                            for btn in tree.xpath('//button[@type="object"][@name]'):
                                method_name = btn.get('name')
                                model_class = self.env[rec.model].__class__
                                method = getattr(model_class, method_name, None)
                                if method and hasattr(method, '__module__'):
                                    mod_parts = method.__module__.split('.')
                                    if len(mod_parts) >= 3 and mod_parts[0] == 'odoo' and mod_parts[1] == 'addons':
                                        module_name = mod_parts[2]
                                        if module_name in installed and not module_name.startswith(self._EXPORT_MODULE_PREFIX):
                                            mods.add(module_name)
                        except Exception:
                            pass
                elif model == 'ir.ui.menu':
                    for grp in rec.groups_id:
                        _add(self._get_xml_id(grp))
                elif model == 'cyllo.studio.approval.rule':
                    if rec.method and rec.model_id and rec.model_id.model in self.env:
                        try:
                            model_class = self.env[rec.model_id.model].__class__
                            method = getattr(model_class, rec.method, None)
                            if method and hasattr(method, '__module__'):
                                mod_parts = method.__module__.split('.')
                                if len(mod_parts) >= 3 and mod_parts[0] == 'odoo' and mod_parts[1] == 'addons':
                                    module_name = mod_parts[2]
                                    if module_name in installed and not module_name.startswith(self._EXPORT_MODULE_PREFIX):
                                        mods.add(module_name)
                        except Exception:
                            pass
                elif model == 'ir.model.fields':
                    for grp in rec.groups:
                        _add(self._get_xml_id(grp))
                    if rec.relation:
                        rel_model = self.env['ir.model'].sudo().search([('model', '=', rec.relation)], limit=1)
                        if rel_model:
                            data = self.env['ir.model.data'].sudo().search(
                                [('model', '=', 'ir.model'), ('res_id', '=', rel_model.id)], limit=1)
                            if data and data.module in installed and not data.module.startswith(self._EXPORT_MODULE_PREFIX):
                                mods.add(data.module)
                elif model == 'ir.actions.report':
                    # paperformat_id: the module that defines this paper format
                    # must be in depends; there is no other mechanism that adds it.
                    # (binding_model_id / model_id are intentionally skipped here,
                    # same reasoning as ir.model.access.model_id — the model owner
                    # is already provided by _auto_depends().)
                    if rec.paperformat_id:
                        _add(self._get_xml_id(rec.paperformat_id))

        return mods

    @api.model
    def _collect_studio_customisations(self, model_name):
        """
        Gather all Studio-created artefacts for *model_name*.

        Returns a dict:
            views    : ir.ui.view recordset  (is_studio=True for model)
            fields   : ir.model.fields       (state='manual' for model)
            access   : ir.model.access       (all rules for model)
            rules    : ir.rule               (all rules for model)
        """
        IrModel = self.env['ir.model'].sudo()
        model_rec = IrModel.search([('model', '=', model_name)], limit=1)

        views = self.env['ir.ui.view'].sudo().search([
            ('model', '=', model_name),
            ('is_studio', '=', True),
        ])

        fields = self.env['ir.model.fields'].sudo().search([
            ('model', '=', model_name),
            ('state', '=', 'manual'),
        ])

        access = self.env['ir.model.access'].sudo().search([
            ('model_id', '=', model_rec.id),
        ]) if model_rec else self.env['ir.model.access'].sudo()

        rules = self.env['ir.rule'].sudo().search([
            ('model_id', '=', model_rec.id),
        ]) if model_rec else self.env['ir.rule'].sudo()

        approval_rules = self.env['cyllo.studio.approval.rule'].sudo().search([
            ('model_id', '=', model_rec.id),
        ]) if model_rec else self.env['cyllo.studio.approval.rule'].sudo()

        if model_rec and model_rec.state == 'manual':
            root_views = self.env['ir.ui.view'].sudo().search([
                ('model', '=', model_name),
                ('inherit_id', '=', False),
            ])
            views |= root_views

            # Also collect views that have no external XML ID outside the
            # Studio/export pseudo-modules (i.e. entirely Studio-owned views,
            # even those where is_studio=False such as auto-generated base views).
            all_model_views = self.env['ir.ui.view'].sudo().search([
                ('model', '=', model_name),
            ])
            for view_record in all_model_views:
                if view_record in views:
                    continue
                view_xml_id = self._get_xml_id(view_record)
                if not view_xml_id:
                    views |= view_record
                    continue
                module_prefix = view_xml_id.split('.', 1)[0]
                if module_prefix in (_STUDIO_PSEUDO_MODULE, _EXPORT_PSEUDO_MODULE) or module_prefix.startswith(self._EXPORT_MODULE_PREFIX):
                    views |= view_record

        def depth(view_record):
            depth_count = 0
            current_parent = view_record.inherit_id
            seen = set()
            while current_parent and current_parent.id not in seen:
                seen.add(current_parent.id)
                depth_count += 1
                current_parent = current_parent.inherit_id
            return depth_count

        views = views.sorted(key=lambda view_record: (depth(view_record), view_record.priority, view_record.id))

        return {
            'views': views,
            'fields': fields,
            'access': access,
            'rules': rules,
            'approval_rules': approval_rules,
            'model_rec': model_rec,
        }

    @api.model
    def _collect_studio_reports(self, model_name, warnings):
        """
        Gather Studio report artefacts for *model_name*.

        Returns a dict:
            new_reports  : ir.actions.report recordset — reports whose
                           ``report_name`` starts with ``'cyllo_studio_custom.'``
                           (brand-new reports created by the Studio blank-report
                           dialog).  These have NO ir.model.data row; one is
                           auto-generated here (module=__export__) so that
                           ``_get_xml_id()`` / ``_safe_xml_id()`` resolve them.
            custom_views : ir.ui.view recordset — Custom_<report_name> extension
                           views (type=qweb, mode=extension, priority=99) that
                           override an existing report belonging to another
                           installed module.  These also have NO ir.model.data
                           row; one is auto-generated here too.

        Only non-empty results are returned; callers should check the recordsets
        before adding sections to the export.
        """
        IrModelData = self.env['ir.model.data'].sudo()

        # --- Case 1: brand-new Studio-created reports -------------------------
        # ir.actions.report records where model = model_name and report_name
        # starts with 'cyllo_studio_custom.' — these were created by
        # action_create_blank_report() in ir_actions_report.py.
        all_reports_for_model = self.env['ir.actions.report'].sudo().search([
            ('model', '=', model_name),
        ])

        new_reports = all_reports_for_model.filtered(
            lambda r: (r.report_name or '').startswith('cyllo_studio_custom.')
        )

        # Auto-generate ir.model.data rows for new reports that have none.
        # Pattern mirrors the "auto-generate XML ID for ir.model" block in
        # build_module_zip (~line 986-999 in the original file).
        for report in new_reports:
            existing = IrModelData.search([
                ('model', '=', 'ir.actions.report'),
                ('res_id', '=', report.id),
            ], limit=1)
            if not existing:
                # Derive a stable slug from the report_name, e.g.
                # 'cyllo_studio_custom.studio_report_1234_5678' →
                # 'report_cyllo_studio_custom_studio_report_1234_5678'
                slug = re.sub(r'[^a-z0-9]+', '_',
                              ('report_' + (report.report_name or str(report.id))).lower()
                              ).strip('_')
                # Ensure uniqueness in ir.model.data
                candidate = slug
                counter = 1
                while IrModelData.search_count([
                    ('module', '=', _EXPORT_PSEUDO_MODULE),
                    ('name', '=', candidate),
                ]) > 0:
                    counter += 1
                    candidate = f'{slug}_{counter}'
                slug = candidate

                IrModelData.create({
                    'module': _EXPORT_PSEUDO_MODULE,
                    'name': slug,
                    'model': 'ir.actions.report',
                    'res_id': report.id,
                    'noupdate': False,
                })
                warnings.append(
                    f'Auto-generated XML ID "{_EXPORT_PSEUDO_MODULE}.{slug}" '
                    f'for ir.actions.report({report.id}) "{report.name}" — '
                    f'report action had no existing ir.model.data row.'
                )

        # --- Case 2: edited existing reports (Custom_ override views) ----------
        # For every report for this model (both Studio-created and standard),
        # check whether a Custom_<report_name> qweb extension view exists.
        custom_views = self.env['ir.ui.view'].sudo().browse([])
        for report in all_reports_for_model:
            # Resolve the base view via env.ref(report.report_name)
            base_view = self.env.ref(report.report_name, raise_if_not_found=False)
            if not base_view or not base_view.exists():
                continue
            custom_key = f'Custom_{report.report_name}'
            override = self.env['ir.ui.view'].sudo().search([
                ('key', '=', custom_key),
                ('inherit_id', '=', base_view.id),
            ], limit=1)
            if override:
                custom_views |= override

        for report in new_reports:
            # Main template
            base_view = self.env['ir.ui.view'].sudo().search([('key', '=', report.report_name)], limit=1)
            if base_view:
                custom_views |= base_view
            
            # Document template
            doc_view = self.env['ir.ui.view'].sudo().search([('key', '=', f'{report.report_name}_document')], limit=1)
            if doc_view:
                custom_views |= doc_view


        # Auto-generate ir.model.data rows for Custom_ views that have none.
        for view in custom_views:
            existing = IrModelData.search([
                ('model', '=', 'ir.ui.view'),
                ('res_id', '=', view.id),
            ], limit=1)
            if not existing:
                # Slug from the key, e.g. 'Custom_sale.order' →
                # 'custom_sale_order'
                slug = re.sub(r'[^a-z0-9]+', '_',
                              (view.key or str(view.id)).lower()
                              ).strip('_')
                candidate = slug
                counter = 1
                while IrModelData.search_count([
                    ('module', '=', _EXPORT_PSEUDO_MODULE),
                    ('name', '=', candidate),
                ]) > 0:
                    counter += 1
                    candidate = f'{slug}_{counter}'
                slug = candidate

                IrModelData.create({
                    'module': _EXPORT_PSEUDO_MODULE,
                    'name': slug,
                    'model': 'ir.ui.view',
                    'res_id': view.id,
                    'noupdate': False,
                })
                warnings.append(
                    f'Auto-generated XML ID "{_EXPORT_PSEUDO_MODULE}.{slug}" '
                    f'for ir.ui.view({view.id}) "{view.name}" (Custom report '
                    f'override) — view had no existing ir.model.data row.'
                )

        return {
            'new_reports': new_reports,
            'custom_views': custom_views.sorted(key=lambda v: bool(v.inherit_id)),
        }

    @api.model
    def _collect_email_templates(self, model_name):
        """Return user-created email templates attached to *model_name*."""
        return self.env['mail.template'].sudo().search([
            ('model_id.model', '=', model_name),
        ]).filtered(lambda template: not self._is_module_owned(template))

    @api.model
    def _field_value_to_xml(self, record, field_name, warnings, lenient_refs=False,
                            id_overrides=None, exclude_fields=None):
        """
        Render a single field value as an XML string fragment suitable for
        insertion inside a ``<record>`` element.

        Returns a string like ``<field name="x">value</field>`` or ``""`` if
        the field should be skipped (relational with no XML ID).
        Appends human-readable warnings to *warnings* list for skipped values.

        With *lenient_refs* the relational references are emitted as
        ``ref(..., raise_if_not_found=False)`` so that a target database which
        does not have the referenced record (typically demo data) still
        installs the module instead of aborting on "External ID not found".
        Required many2one fields keep a strict ``ref=""`` — silently writing
        an empty value there would only trade one hard error for another.
        """
        field_def = record._fields.get(field_name)
        if not field_def:
            return ''

        id_overrides = id_overrides if id_overrides is not None else {}

        def ref_id(rel_rec, xml_id):
            # A record that is itself part of this export may have been
            # renamed to avoid an id collision — resolve it by identity, not
            # by its (possibly now reused) flattened id.
            return id_overrides.get(
                (rel_rec._name, rel_rec.id)) or self._safe_xml_id(xml_id)

        value = record[field_name]
        ttype = field_def.type

        # ---- Special case for model_id on Custom Fields, Access, and Rules ----
        if record._name in ('ir.model.fields', 'ir.model.access', 'ir.rule') and field_name == 'model_id':
            return f'<field name="model_id" search="[(\'model\', \'=\', \'{value.model}\')]"/>\n'

        # ---- Special case for view arch ----
        if field_name == 'arch':
            if not value:
                return ''
            if record._name == 'ir.ui.view':
                value = self._portable_arch(record, warnings)
                if exclude_fields:
                    value = self._strip_excluded_fields_from_arch(
                        value, exclude_fields, warnings, record)
            return f'<field name="arch" type="xml">\n{value}\n</field>\n'

        # ---- Simple scalar types ----
        if ttype in ('char', 'text', 'html'):
            if not value:
                return ''
            safe = str(value).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
            return f'<field name="{field_name}">{safe}</field>\n'

        if ttype in ('integer', 'float', 'monetary'):
            return f'<field name="{field_name}">{value}</field>\n'

        if ttype == 'boolean':
            return f'<field name="{field_name}" eval="{bool(value)}"/>\n'

        if ttype in ('date', 'datetime'):
            if not value:
                return ''
            if ttype == 'datetime':
                formatted = value.strftime(tools.DEFAULT_SERVER_DATETIME_FORMAT)
            else:
                formatted = value.strftime(tools.DEFAULT_SERVER_DATE_FORMAT)
            return f'<field name="{field_name}">{formatted}</field>\n'

        if ttype == 'selection':
            if value is False or value is None:
                return ''
            safe = str(value).replace('&', '&amp;')
            return f'<field name="{field_name}">{safe}</field>\n'

        if ttype == 'binary':
            # Skip binary blobs (avatars etc.) — too large, not Studio metadata.
            return ''

        # ---- Relational types ----
        if ttype == 'reference':
            if not value:
                return ''
            xml_id = self._get_xml_id(value)
            if xml_id:
                safe_id = ref_id(value, xml_id)
                eval_str = f"'{value._name},%d' % ref('{safe_id}')"
                return f'<field name="{field_name}" eval="{eval_str}"/>\n'
            return ''

        if ttype == 'many2one':
            if not value:
                return ''
            xml_id = self._get_xml_id(value)
            if xml_id:
                safe_id = ref_id(value, xml_id)
                if lenient_refs and not field_def.required:
                    return (
                        f'<field name="{field_name}" '
                        f'eval="ref(\'{safe_id}\', raise_if_not_found=False)"/>\n'
                    )
                if lenient_refs:
                    self._warn_external_dependency(
                        record, field_name, safe_id, warnings, required=True)
                return f'<field name="{field_name}" ref="{safe_id}"/>\n'
            else:
                warnings.append(
                    f'SKIPPED many2one {record._name}.{field_name} → '
                    f'{value._name}({value.id}) resolved to "{xml_id}" but it does not '
                    f'exist / is unverifiable; field omitted from record '
                    f'{self._get_xml_id(record) or record.id}.'
                )
                return ''

        if ttype == 'many2many':
            if not value:
                return ''
            refs = []
            for rel_rec in value:
                xml_id = self._get_xml_id(rel_rec)
                if xml_id:
                    safe_id = ref_id(rel_rec, xml_id)
                    if lenient_refs:
                        refs.append(f"ref('{safe_id}', raise_if_not_found=False)")
                    else:
                        refs.append(f"ref('{safe_id}')")
                else:
                    warnings.append(
                        f'SKIPPED many2many entry {record._name}.{field_name} → '
                        f'{rel_rec._name}({rel_rec.id}) has no XML ID; '
                        f'entry omitted from record {self._get_xml_id(record) or record.id}.'
                    )
            if not refs:
                return ''
            if lenient_refs:
                # Drop the ids that could not be resolved on the target database.
                eval_str = ('[(6, 0, [i for i in ['
                            + ', '.join(refs) + '] if i])]')
            else:
                eval_str = '[(6, 0, [' + ', '.join(refs) + '])]'
            return f'<field name="{field_name}" eval="{eval_str}"/>\n'

        # one2many — always skip; child records need their own top-level entries
        return ''

    @api.model
    @api.model
    def _assign_record_ids(self, records, target_module, seen_ids, id_overrides,
                           warnings, aliases=None):
        """
        Decide the ``id=""`` every record in *records* will carry, before any
        XML is rendered.

        Two different records can end up wanting the same id: a pseudo-module
        id is flattened into the generated module's namespace
        (``cy_studio.foo`` → ``cy_studio_foo``), and a record that already
        lives in that namespace may literally be called ``cy_studio_foo`` —
        which is exactly what happens when a module is exported, imported, and
        exported again.  Two ``<record>`` elements sharing an id do not raise:
        the second silently overwrites the first, so one of the two
        customisations is lost and any positional xpath written against the
        pair stops matching.

        *seen_ids* (effective ``module.name`` ids already taken) and
        *id_overrides* (flattened id → final id) are shared across the whole
        export, so the renaming stays consistent for ``ref=""`` too.
        """
        for rec in records:
            xml_id = self._get_xml_id(rec)
            if not xml_id:
                # Generate an XML ID and save it in the database so the record
                # can be updated (instead of duplicated) if imported back into the same DB.
                module_name = _EXPORT_PSEUDO_MODULE
                if rec._name in ('ir.model', 'ir.actions.act_window', 'ir.ui.menu', 'ir.ui.view', 'cyllo.studio.approval.rule'):
                    module_name = target_module
                    
                name_part = f'{rec._name.replace(".", "_")}_{rec.id}'
                xml_id = f'{module_name}.{name_part}'

                # Create the ir.model.data record to anchor this record
                self.env['ir.model.data'].sudo().create({
                    'module': module_name,
                    'name': name_part,
                    'model': rec._name,
                    'res_id': rec.id,
                })

                warnings.append(
                    f'Auto-generated and saved XML ID "{xml_id}" for {rec._name}({rec.id}) '
                    f'— record had no existing XML ID.'
                )

            # Keep the module prefix for ids owned by a real (installed) module:
            # that makes Odoo update the existing record instead of creating a
            # duplicate, which would violate SQL constraints (like unique
            # account codes).  Ids owned by a pseudo-module (cy_studio,
            # __export__) are flattened — the loader rejects references to
            # modules that are not installed on the target database.
            portable = self._is_portable_customisation(rec)
            if xml_id and xml_id.startswith(f'{target_module}.'):
                flat_id = self._local_name(xml_id)
            else:
                flat_id = (self._local_name(xml_id) if portable
                           else self._safe_xml_id(xml_id))
            final_id = flat_id
            suffix = 1
            while self._qualify_xml_id(final_id, target_module) in seen_ids:
                suffix += 1
                final_id = f'{flat_id}_{suffix}'
            if final_id != flat_id:
                warnings.append(
                    f'Renamed XML ID "{flat_id}" to "{final_id}" for '
                    f'{rec._name}({rec.id}): another exported record already '
                    f'uses "{flat_id}" in this module. Both records are kept, '
                    f'but check whether they are really two separate '
                    f'customisations.'
                )
            seen_ids.add(self._qualify_xml_id(final_id, target_module))
            id_overrides[(rec._name, rec.id)] = final_id
            if aliases is not None and portable:
                # Remember what already-present record this one corresponds to,
                # so the generated module can adopt it instead of creating a
                # second copy — or failing outright (see adopt_customisations).
                if rec._name == 'ir.ui.view':
                    aliases['views'][xml_id] = final_id
                else:
                    aliases['fields'][final_id] = (rec.model, rec.name)

    @api.model
    def _is_portable_customisation(self, record):
        """
        True for the records this tool exists to move between databases: a
        Studio view and a Studio field.

        They are always re-homed into the generated module's own namespace.
        Leaving one in the namespace of whichever module happens to own it on
        the source database means writing a record into *another* module's
        namespace, which breaks as soon as that record moves or is adopted
        ("Cannot update missing record 'other_module.some_view'").
        """
        if record._name == 'ir.ui.view':
            return bool(record.is_studio) or not record.inherit_id
        if record._name == 'ir.model.fields':
            return record.state == 'manual'
        return False

    @api.model
    def _local_name(self, xml_id):
        """
        The name a portable customisation gets inside the generated module.

        Converges on one name however many times a customisation has been
        exported: ``cy_studio.foo`` and ``some_export.cy_studio_foo`` both
        become ``cy_studio_foo``, so an export of an export still recognises
        the record it came from.
        """
        module, name = xml_id.split('.', 1)
        if module in (_STUDIO_PSEUDO_MODULE, _EXPORT_PSEUDO_MODULE):
            return f'{module}_{name}'.replace('.', '_')
        return name.replace('.', '_')

    @api.model
    def _qualify_xml_id(self, xml_id, target_module):
        """
        The id a record really gets once the loader has applied the current
        module as the default namespace — ``foo`` inside module ``bar`` and
        ``bar.foo`` are the same record.
        """
        if not target_module or '.' in xml_id:
            return xml_id
        return f'{target_module}.{xml_id}'

    @api.model
    def _records_to_xml(self, records, export_fields, warnings, lenient_refs=False,
                        id_overrides=None, exclude_fields=None, forcecreate=False):
        """
        Render *records* as ``<record>`` elements.
        Returns XML string (without the outer ``<odoo>`` wrapper).

        When *forcecreate* is True, ``forcecreate="1"`` is emitted so that the
        record is silently skipped on upgrade if it already exists (suitable for
        user-data rows that must not be overwritten).  For Studio customisation
        records (views, fields, access rights, menus …) leave *forcecreate*
        False so that the arch / field list / sequence is updated on re-import.

        *id_overrides* is the map built by :meth:`_assign_record_ids`; ids are
        never decided here, so a rename made for a later record is already
        known when an earlier record references it.
        """
        id_overrides = id_overrides if id_overrides is not None else {}
        fc_attr = ' forcecreate="1"' if forcecreate else ''
        lines = []
        for rec in records:
            rec_id_attr = id_overrides.get(
                (rec._name, rec.id)) or self._safe_xml_id(self._get_xml_id(rec))
            lines.append(
                f'    <record id="{rec_id_attr}" model="{rec._name}"{fc_attr}>\n'
            )
            for fname in export_fields:
                frag = self._field_value_to_xml(
                    rec, fname, warnings, lenient_refs=lenient_refs,
                    id_overrides=id_overrides, exclude_fields=exclude_fields)
                if frag:
                    lines.append('        ' + frag.strip() + '\n')
            lines.append('    </record>\n\n')
        return ''.join(lines)


    @api.model
    def _adoption_call(self, module_slug, aliases):
        """
        A ``<function>`` element placed ahead of the records in a data file,
        handing :meth:`adopt_customisations` what this file is about to load.

        It has to be a function call in the data file rather than a
        ``pre_init_hook``: hooks only run on a fresh install, and the case that
        breaks — a target that already carries the customisation — is just as
        likely to be reached by upgrading an already-installed module.
        """
        if not any(aliases.values()):
            return ''
        # Ordered by the name each record will end up with: a copy that had to
        # be renamed (…_2) must be resolved after the original, or it would
        # claim the record the original is about to adopt.
        payload = {
            'views': dict(sorted(aliases['views'].items(), key=lambda kv: kv[1])),
            'fields': dict(sorted(aliases['fields'].items())),
        }
        return (
            f'    <function model="cyllo.studio.export" name="adopt_customisations">\n'
            f'        <value eval="\'{module_slug}\'"/>\n'
            f'        <value eval="{payload}"/>\n'
            f'    </function>\n\n'
        )

    # Header attributes that Studio writes onto the form view it renders from
    # rather than onto a Studio view of its own.
    _BASE_VIEW_HEADER_ATTRS = ('button_limit',)

    @api.model
    def _collect_base_view_attributes(self, model_name):
        """
        Studio settings stored on a module-owned form view instead of on a
        Studio view — today the statusbar button limit, which
        ``/cyllo_studio/set_button_limit`` writes into the ``<header>`` of the
        view the form is rendered from (``sale.view_order_form`` and the like).

        ``_collect_studio_customisations`` only picks up ``is_studio`` views, so
        such a view is never part of the export and the attribute would be lost.
        Return ``{view_xml_id: {attribute: value}}`` to re-apply on the target.
        """
        result = {}
        views = self.env['ir.ui.view'].sudo().search([
            ('model', '=', model_name),
            ('type', '=', 'form'),
            ('inherit_id', '=', False),
        ])
        for view in views:
            try:
                root = etree.fromstring((view.arch or '').encode())
            except etree.XMLSyntaxError:
                continue
            header = root.find('.//header')
            if header is None:
                continue
            attrs = {k: v for k, v in header.attrib.items()
                     if k in self._BASE_VIEW_HEADER_ATTRS}
            xml_id = self._get_xml_id(view) if attrs else None
            if xml_id:
                result[xml_id] = attrs
        return result

    @api.model
    def _base_view_attributes_call(self, header_attrs):
        """``<function>`` element re-applying :meth:`_collect_base_view_attributes`."""
        if not header_attrs:
            return ''
        return (
            f'    <function model="cyllo.studio.export" '
            f'name="apply_base_view_attributes">\n'
            f'        <value eval="{header_attrs}"/>\n'
            f'    </function>\n\n'
        )

    @api.model
    def apply_base_view_attributes(self, header_attrs):
        """
        Set *header_attrs* on the ``<header>`` of each view, as the Studio
        editor itself does.  The views belong to other modules, so this writes
        their arch in place: nothing here is owned by the exported module and
        uninstalling it does not take the attribute back out.
        """
        for xml_id, attrs in (header_attrs or {}).items():
            view = self.env.ref(xml_id, raise_if_not_found=False)
            if not view or view._name != 'ir.ui.view':
                _logger.warning(
                    'Cyllo Studio Import: %s not found, skipping header '
                    'attributes %s', xml_id, attrs)
                continue
            try:
                root = etree.fromstring((view.arch or '').encode())
            except etree.XMLSyntaxError:
                continue
            header = root.find('.//header')
            if header is None:
                _logger.warning(
                    'Cyllo Studio Import: %s has no <header>, skipping header '
                    'attributes %s', xml_id, attrs)
                continue
            changed = False
            for name, value in attrs.items():
                if header.get(name) != str(value):
                    header.set(name, str(value))
                    changed = True
            if changed:
                view.sudo().write({
                    'arch': etree.tostring(root, encoding='unicode'),
                })

    @api.model
    def _report_alias_call(self, module_slug):
        """
        A ``<function>`` element placed *after* the records of a data file —
        the views it works on have to exist first.
        """
        return (
            f'    <function model="cyllo.studio.export" '
            f'name="ensure_studio_report_aliases">\n'
            f'        <value eval="\'{module_slug}\'"/>\n'
            f'    </function>\n\n'
        )

    @api.model
    def ensure_studio_report_aliases(self, module):
        """
        Give every Studio report view imported by *module* the
        ``cyllo_studio_custom.<key>`` XML ID it was created with.

        A Studio report is addressed by its ``report_name``, which is that XML
        ID (``ir_actions_report.get_custom_report_page`` and the report engine
        both reach it through ``env.ref``).  On import the view arrives owned by
        the exported module instead, so the ID the report points at does not
        exist on the target and opening the report raises::

            ValueError: External ID not found in the system:
            cyllo_studio_custom.studio_report_<id>_0

        The alias is a second ir.model.data row on the same view, matching what
        the Studio report dialog writes on the source database.
        """
        IrData = self.env['ir.model.data'].sudo()
        owned = IrData.search([
            ('module', '=', module),
            ('model', '=', 'ir.ui.view'),
        ])
        views = self.env['ir.ui.view'].sudo().browse(owned.mapped('res_id')).exists()
        prefix = _STUDIO_REPORT_MODULE + '.'
        for view in views:
            if not (view.key or '').startswith(prefix):
                continue
            alias_name = view.key.split('.', 1)[1]
            alias = IrData.search([
                ('module', '=', _STUDIO_REPORT_MODULE),
                ('name', '=', alias_name),
            ], limit=1)
            if alias:
                if alias.model != 'ir.ui.view' or alias.res_id != view.id:
                    _logger.info(
                        '%s: re-pointing %s.%s at ir.ui.view(%s)',
                        module, _STUDIO_REPORT_MODULE, alias_name, view.id)
                    alias.write({'model': 'ir.ui.view', 'res_id': view.id})
                continue
            IrData.create({
                'module': _STUDIO_REPORT_MODULE,
                'name': alias_name,
                'model': 'ir.ui.view',
                'res_id': view.id,
                'noupdate': True,
            })

    @api.model
    def _claim_xmlid(self, data_row, module, new_name):
        """Re-point an existing ir.model.data row at *module*.*new_name*."""
        if not data_row:
            return False
        if data_row.module == module and data_row.name == new_name:
            return True
        taken = self.env['ir.model.data'].sudo().search_count(
            [('module', '=', module), ('name', '=', new_name)])
        if taken:
            # Leave both records alone rather than breaking unique(module, name).
            _logger.info(
                '%s: not adopting %s.%s, %s.%s already exists',
                module, data_row.module, data_row.name, module, new_name)
            return False
        _logger.info(
            '%s: adopted %s.%s as %s.%s',
            module, data_row.module, data_row.name, module, new_name)
        data_row.write({'module': module, 'name': new_name, 'noupdate': False})
        return True

    @api.model
    def adopt_customisations(self, module, aliases):
        """
        Let an imported module take over customisations the database already
        has, instead of duplicating them or failing on them.

        Called from the generated data file, before its records are loaded.

        * **Views.** A Studio view lives under the ``cy_studio`` pseudo-module,
          and the export has to move it into the importing module's namespace.
          Without this, installing an export on the database it came from
          creates a *second* view doing the same thing, and every round-trip
          adds one more.
        * **Fields.** A Studio field is a real column behind a
          ``UNIQUE (model, name)`` constraint. If the target already has
          ``x_studio_foo`` — the user built it there, or an earlier export
          under a different module name installed it — creating it again
          aborts the install with "duplicate key value violates unique
          constraint ir_model_fields_name_unique". Fields are therefore
          matched by ``(model, name)``: the column is what collides, whatever
          XML ID it happens to carry.

        A record adopted here is owned by the importing module, so uninstalling
        that module removes it — for a field, the column and its data. Only
        ``manual`` fields are ever adopted; a base field is left alone.
        """
        Data = self.env['ir.model.data'].sudo()
        View = self.env['ir.ui.view'].sudo()

        # Track adopted view IDs so we can clean up their cy_studio children.
        adopted_view_ids = []

        for original, new_name in (aliases.get('views') or {}).items():
            src_module, name = original.split('.', 1)
            existing = Data.search(
                [('module', '=', src_module), ('name', '=', name),
                 ('model', '=', 'ir.ui.view')], limit=1)
            if not existing:
                # An earlier export of the same Studio view, under whatever
                # module name it was installed as.
                existing = Data.search(
                    [('name', '=', new_name), ('model', '=', 'ir.ui.view')],
                    limit=1)
            if self._claim_xmlid(existing, module, new_name) and existing:
                adopted_view_ids.append(existing.res_id)
            elif existing:
                adopted_view_ids.append(existing.res_id)

        if adopted_view_ids:
            _pseudo_modules = (_STUDIO_PSEUDO_MODULE, _EXPORT_PSEUDO_MODULE)
            stale_data = Data.search([
                ('model', '=', 'ir.ui.view'),
                ('module', 'in', list(_pseudo_modules)),
            ])
            stale_view_ids = stale_data.mapped('res_id')
            if stale_view_ids:
                stale_children = View.search([
                    ('id', 'in', stale_view_ids),
                    ('inherit_id', 'in', adopted_view_ids),
                    ('is_studio', '=', True),
                ])
                for child in stale_children:
                    try:
                        child.write({'arch_db': '<data/>'})
                        _logger.info(
                            '%s: cleared stale cy_studio child view %s(%s) '
                            'inheriting from adopted view(%s)',
                            module, child.name, child.id, child.inherit_id.id)
                    except Exception:
                        _logger.warning(
                            '%s: could not clear stale child view %s(%s)',
                            module, child.name, child.id, exc_info=True)

        for new_name, (model, field_name) in (aliases.get('fields') or {}).items():
            field = self.env['ir.model.fields'].sudo().search(
                [('model', '=', model), ('name', '=', field_name)], limit=1)
            if not field:
                continue
            if field.state != 'manual':
                _logger.warning(
                    '%s: %s.%s is a base field, not adopting it',
                    module, model, field_name)
                continue
            existing = Data.search(
                [('model', '=', 'ir.model.fields'), ('res_id', '=', field.id)],
                limit=1)
            if existing:
                self._claim_xmlid(existing, module, new_name)
            elif not Data.search_count(
                    [('module', '=', module), ('name', '=', new_name)]):
                # The field exists but nothing owns it: anchor it here so the
                # data file updates it instead of hitting the constraint.
                Data.create({
                    'module': module, 'name': new_name,
                    'model': 'ir.model.fields', 'res_id': field.id,
                })
                _logger.info(
                    '%s: anchored existing field %s.%s as %s.%s',
                    module, model, field_name, module, new_name)

    # ------------------------------------------------------------------ #
    #   Studio App Registry                                               #
    # ------------------------------------------------------------------ #

    def _rehome_studio_records(self, slug, model_names):
        IrModuleData = self.env['ir.model.data'].sudo()
        _REHOME_MODULES = {_STUDIO_PSEUDO_MODULE, _EXPORT_PSEUDO_MODULE}

        def _ensure_xmlid(record, name_part):
            existing_correct = IrModuleData.search([
                ('module', '=', slug),
                ('name', '=', name_part),
                ('model', '=', record._name),
                ('res_id', '=', record.id),
            ], limit=1)
            if existing_correct:
                return

            existing = IrModuleData.search([
                ('model', '=', record._name),
                ('res_id', '=', record.id),
                ('module', 'in', list(_REHOME_MODULES)),
            ], limit=1)
            if existing:
                slot_taken = IrModuleData.search_count([
                    ('module', '=', slug), ('name', '=', name_part)
                ])
                if not slot_taken:
                    existing.write({
                        'module': slug,
                        'name': name_part,
                        'noupdate': False,
                    })
                    return
            else:
                any_row = IrModuleData.search([
                    ('model', '=', record._name),
                    ('res_id', '=', record.id),
                    ('module', '=', slug),
                ], limit=1)
                if any_row:
                    return

            try:
                IrModuleData.create({
                    'module': slug,
                    'name': name_part,
                    'model': record._name,
                    'res_id': record.id,
                    'noupdate': False,
                })
            except Exception:
                _logger.warning(
                    'Cyllo Studio: could not create ir.model.data %s.%s for %s(%s)',
                    slug, name_part, record._name, record.id, exc_info=True
                )

        for model_name in model_names:
            model_rec = self.env['ir.model'].sudo().search([('model', '=', model_name)], limit=1)
            if not model_rec:
                continue

            _ensure_xmlid(model_rec, f'ir_model_{model_rec.id}')

            views = self.env['ir.ui.view'].sudo().search([
                ('model', '=', model_name),
                ('is_studio', '=', True),
            ])
            if model_rec.state == 'manual':
                root_views = self.env['ir.ui.view'].sudo().search([
                    ('model', '=', model_name),
                    ('inherit_id', '=', False),
                ])
                views |= root_views
            for view in views:
                _ensure_xmlid(view, f'ir_ui_view_{view.id}')

            manual_fields = self.env['ir.model.fields'].sudo().search([
                ('model_id', '=', model_rec.id),
                ('state', '=', 'manual'),
            ])
            for field in manual_fields:
                _ensure_xmlid(field, f'ir_model_fields_{field.id}')

            actions = self.env['ir.actions.act_window'].sudo().search([
                ('res_model', '=', model_name),
            ])
            for action in actions:
                _ensure_xmlid(action, f'ir_actions_act_window_{action.id}')

            all_menus = self.env['ir.ui.menu'].sudo()
            if actions:
                menu_recs = self.env['ir.ui.menu'].sudo().search([
                    ('action', 'in', [f'ir.actions.act_window,{a.id}' for a in actions])
                ])
                for menu in menu_recs:
                    current = menu
                    while current:
                        all_menus |= current
                        current = current.parent_id
            for menu in all_menus:
                _ensure_xmlid(menu, f'ir_ui_menu_{menu.id}')

            access_recs = self.env['ir.model.access'].sudo().search([
                ('model_id', '=', model_rec.id),
            ])
            for acc in access_recs:
                _ensure_xmlid(acc, f'ir_model_access_{acc.id}')

            rules = self.env['ir.rule'].sudo().search([
                ('model_id', '=', model_rec.id),
            ])
            for rule in rules:
                _ensure_xmlid(rule, f'ir_rule_{rule.id}')

            reports = self.env['ir.actions.report'].sudo().search([
                ('model', '=', model_name),
            ])
            for report in reports:
                _ensure_xmlid(report, f'ir_actions_report_{report.id}')

    def sync_studio_app_folder(self, module=None, slug=None, model_names=None):
        if module:
            slug = module.name
            IrData = self.env['ir.model.data'].sudo()
            owned_model_data = IrData.search([
                ('module', '=', slug),
                ('model', '=', 'ir.model'),
            ])
            model_ids = owned_model_data.mapped('res_id')
            model_recs = self.env['ir.model'].sudo().browse(model_ids)
            model_names = model_recs.mapped('model')

            if not model_names:
                view_data = IrData.search([('module', '=', slug), ('model', '=', 'ir.ui.view')])
                if view_data:
                    views = self.env['ir.ui.view'].sudo().browse(view_data.mapped('res_id'))
                    model_names.extend(views.mapped('model'))

                field_data = IrData.search([('module', '=', slug), ('model', '=', 'ir.model.fields')])
                if field_data:
                    fields = self.env['ir.model.fields'].sudo().browse(field_data.mapped('res_id'))
                    model_names.extend(fields.mapped('model'))

                model_names = list(set([m for m in model_names if m]))

                # Sort so the model that matches the slug comes first
                def _slug_match(m):
                    return slug.startswith(self._EXPORT_MODULE_PREFIX + __import__('re').sub(r'[^a-z0-9]', '_', m.lower()))

                model_names.sort(key=lambda m: not _slug_match(m))

        if slug != self._module_slug(model_names):
            raise UserError(_("Module name mismatch: expected %s, got %s") % (self._module_slug(model_names), slug))

        self._rehome_studio_records(slug, model_names)

        export_configs = [{'model': m, 'exclude_fields': []} for m in model_names]
        zip_data, filename, warnings = self.build_module_zip(export_configs)

        zip_bytes = base64.b64decode(zip_data)
        self._extract_module_zip(zip_bytes)

        if module:
            Attachment = self.env['ir.attachment'].sudo()
            attachment = Attachment.search([
                ('res_model', '=', 'ir.module.module'),
                ('res_id', '=', module.id),
                ('name', '=', f'{slug}.zip')
            ], limit=1)
            if attachment:
                attachment.write({'datas': zip_data})
            else:
                Attachment.create({
                    'name': f'{slug}.zip',
                    'res_model': 'ir.module.module',
                    'res_id': module.id,
                    'datas': zip_data,
                    'type': 'binary',
                })
        return zip_data

    @api.model
    def register_studio_app(self, app_name, model_names):
        """
        Ensure a ``ir.module.module`` row exists (state=installed) for the
        Studio-created app identified by *model_names*, and anchor every
        key record of the app under that module in ``ir.model.data``.
        Then sync the module zip to the addons_path.
        """
        slug = self._module_slug(model_names)
        IrModule = self.env['ir.module.module'].sudo()

        try:
            zip_data = self.sync_studio_app_folder(slug=slug, model_names=model_names)
        except Exception as e:
            _logger.exception("Cyllo Studio: sync_studio_app_folder failed for %s", slug)
            raise UserError(_("Failed to create the application on disk: %s") % str(e))

        IrModule.update_list()

        module_rec = IrModule.search([('name', '=', slug)], limit=1)
        if not module_rec:
            raise UserError(_("Module %s was not found after update_list().") % slug)

        Attachment = self.env['ir.attachment'].sudo()
        attachment = Attachment.search([
            ('res_model', '=', 'ir.module.module'),
            ('res_id', '=', module_rec.id),
            ('name', '=', f'{slug}.zip')
        ], limit=1)
        if attachment:
            attachment.write({'datas': zip_data})
        else:
            Attachment.create({
                'name': f'{slug}.zip',
                'res_model': 'ir.module.module',
                'res_id': module_rec.id,
                'datas': zip_data,
                'type': 'binary',
            })

        try:
            self._rehome_studio_records(slug, model_names)
        except Exception as e:
            raise UserError(_("Failed to rehome studio records: %s") % str(e))

        from odoo.modules.module import load_manifest
        manifest = load_manifest(slug)
        if manifest:
            module_rec._update_from_terp(manifest)
            module_rec.write({
                'state': 'installed',
                'latest_version': manifest.get('version', '17.0.1.0.0'),
            })
            self.env.cr.commit()

    # ------------------------------------------------------------------ #
    #   Public API                                                         #
    # ------------------------------------------------------------------ #

    @api.model
    def build_module_zip(self, export_configs):
        """
        Build and return a zip archive of an Cyllo module containing all
        Cyllo Studio customisations and data records for multiple models.
        
        `export_configs` should be a list of dictionaries:
        [{'model': 'sale.order', 'exclude_fields': ['access_token', ...]}, ...]

        Returns:
            tuple(str, str, list):
                - base64-encoded zip bytes
                - suggested filename
                - list of warning strings
        """
        if not export_configs:
            raise UserError(_('No models specified for export.'))

        warnings = []
        all_depends = set(['cyllo_studio'])
        data_file_contents = {}
        data_file_list = []
        
        is_application = False
        app_name = None

        module_slug = self._module_slug([c['model'] for c in export_configs])
        today = date.today().strftime('%Y%m%d')
        filename = f'{module_slug}_{today}.zip'

        # Two passes: every record's final XML ID is decided first, so that a
        # rename made to break an id collision is already known when an
        # earlier record renders a ref="" pointing at it.
        seen_ids = set()
        id_overrides = {}
        plan = []

        for config in export_configs:
            model_name = config.get('model')
            exclude_fields = set(config.get('exclude_fields', []))

            data = self._collect_studio_customisations(model_name)
            if not data.get('approval_rules'):
                exclude_fields.update([
                    'x_approval_request_ids', 'x_is_state_approval', 'x_approval_comment',
                    'x_current_approver_id', 'x_current_group_id', 'x_approval_level_info',
                    'x_approval_request_count'
                ])
            
            is_studio_app = False
            actions = self.env['ir.actions.act_window'].sudo()
            menus = self.env['ir.ui.menu'].sudo()

            if data['model_rec'] and data['model_rec'].state == 'manual':
                data_records = self.env['ir.model.data'].sudo().search([
                    ('model', '=', 'ir.model'),
                    ('res_id', '=', data['model_rec'].id)
                ])
                if not any(d.module != _EXPORT_PSEUDO_MODULE and not d.module.startswith(self._EXPORT_MODULE_PREFIX) for d in data_records):
                    is_studio_app = True
                    is_application = True

                    actions = self.env['ir.actions.act_window'].sudo().search([
                        ('res_model', '=', model_name),
                    ])

                    if actions:
                        menu_recs = self.env['ir.ui.menu'].sudo().search([
                            ('action', 'in', [f'ir.actions.act_window,{a.id}' for a in actions])
                        ])
                        all_menus = self.env['ir.ui.menu'].sudo()
                        for menu in menu_recs:
                            current = menu
                            while current:
                                all_menus |= current
                                current = current.parent_id

                        def get_depth(menu_record):
                            depth = 0
                            parent = menu_record.parent_id
                            while parent:
                                depth += 1
                                parent = parent.parent_id
                            return depth

                        menus = all_menus.sorted(key=get_depth)

                        if not app_name and menus:
                            root_menus = menus.filtered(lambda m: not m.parent_id)
                            if root_menus:
                                app_name = root_menus[0].name

            model_depends = self._auto_depends(model_name)
            all_depends.update(model_depends)

            # (comment, recordset, exported fields, is_data_section)
            sections = []

            # Model
            if is_studio_app and data.get('model_rec'):
                sections.append((
                    'Model', data['model_rec'],
                    ['name', 'model', 'state', 'transient', 'description'],
                    False
                ))

            # ir.model.fields — emitted BEFORE the views. Creating an
            # ir.model.fields record re-sets up the registry and adds the
            # column, so a Studio field must exist by the time a view that
            # places it is validated ("Field x_studio_... does not exist").
            if data['fields']:
                custom_fields = data['fields'].filtered(lambda f: f.name not in exclude_fields)
                if custom_fields:
                    sections.append((
                        'Custom Fields', custom_fields,
                        ['name', 'field_description', 'ttype', 'model', 'model_id',
                         'required', 'readonly', 'store', 'index', 'copied',
                         'selection', 'relation', 'relation_field',
                         'on_delete', 'domain', 'groups'],
                        False,
                    ))

            # Actions
            if is_studio_app and actions:
                collected_view_types = set(data['views'].mapped('type'))
                for action_rec in actions:
                    current_modes = set(action_rec.view_mode.split(','))
                    missing_modes = collected_view_types - current_modes
                    if missing_modes:
                        # Write the corrected view_mode back so the field
                        # value read by _field_value_to_xml picks it up.
                        all_modes = sorted(current_modes | missing_modes,
                                           key=lambda m: ['list', 'tree', 'form', 'kanban',
                                                          'calendar', 'pivot', 'graph',
                                                          'activity', 'search'].index(m)
                                           if m in ['list', 'tree', 'form', 'kanban',
                                                    'calendar', 'pivot', 'graph',
                                                    'activity', 'search'] else 99)
                        action_rec.sudo().write({'view_mode': ','.join(all_modes)})

                sections.append((
                    'Actions', actions,
                    ['name', 'res_model', 'view_mode', 'domain', 'context', 'help'],
                    False,
                ))

            # ir.ui.view
            if data['views']:
                for view in data['views'].filtered(lambda v: not v.inherit_id):
                    view.sudo().write({'priority': 1})

                sections.append((
                    'Studio Views', data['views'],
                    ['name', 'model', 'type', 'arch', 'priority', 'active',
                     'inherit_id', 'mode', 'is_studio'],
                    False,
                ))

            report_data = self._collect_studio_reports(model_name, warnings)

            if report_data['new_reports']:
                sections.append((
                    'Custom Reports', report_data['new_reports'],
                    ['name', 'model', 'report_type', 'report_name',
                     'report_file', 'binding_model_id', 'binding_type',
                     'attachment_use', 'print_report_name', 'paperformat_id'],
                    False,
                ))

            if report_data['custom_views']:
                sections.append((
                    'Custom Report Views', report_data['custom_views'],
                    ['name', 'key', 'type', 'mode', 'inherit_id',
                     'priority', 'arch', 'active'],
                    False,
                ))

            # Email templates are configuration attached to a model, not
            # ordinary business records. Export only user-created templates
            # for the selected model and keep their definitions updatable.
            if config.get('include_email_templates', True):
                templates = self._collect_email_templates(model_name)
                if templates:
                    all_depends.add('mail')
                    template_fields = [
                        'name', 'description', 'active', 'model_id', 'subject',
                        'email_from', 'use_default_to', 'email_to', 'partner_to',
                        'email_cc', 'reply_to', 'body_html', 'scheduled_date',
                        'auto_delete',
                    ]
                    sections.append((
                        'Email Templates', templates, template_fields, False,
                    ))

            # Menus
            if is_studio_app and menus:
                sections.append((
                    'Menus', menus,
                    ['name', 'parent_id', 'action', 'sequence', 'active', 'web_icon', 'groups_id', 'is_studio'],
                    False,
                ))

            # ir.model.access
            if data['access']:
                sections.append((
                    'Access Rights', data['access'],
                    ['name', 'model_id', 'group_id', 'active',
                     'perm_read', 'perm_write', 'perm_create', 'perm_unlink'],
                    False,
                ))

            # ir.rule
            if data['rules']:
                sections.append((
                    'Record Rules', data['rules'],
                    ['name', 'model_id', 'groups', 'domain_force', 'active',
                     'perm_read', 'perm_write', 'perm_create', 'perm_unlink'],
                    False,
                ))

            # cyllo.studio.approval.rule
            if data['approval_rules']:
                sections.append((
                    'Studio Approval Rules', data['approval_rules'],
                    ['model_id', 'method', 'approver_group_ids', 'domain', 'sequence', 'active'],
                    False,
                ))

            # Data Records
            if model_name not in _SKIP_INLINE_MODELS:
                try:
                    all_records = self.env[model_name].sudo().search([])
                    owned_by_module = all_records.filtered(self._is_module_owned)
                    records = all_records - owned_by_module
                    if owned_by_module:
                        warnings.append(
                            f'Skipped {len(owned_by_module)} {model_name} record(s) '
                            f'that belong to an installed module (demo or seed data, '
                            f'e.g. "{self._get_xml_id(owned_by_module[0])}"). They are '
                            f'provided by that module on the target database; '
                            f're-exporting them would reference ids that a database '
                            f'without demo data does not have.'
                        )
                    if records:
                        export_fields = []
                        for fname, f in self.env[model_name]._fields.items():
                            if fname in exclude_fields:
                                continue
                            if fname in ('id', 'create_uid', 'create_date', 'write_uid', 'write_date'):
                                continue
                            # Exclude non-stored fields (they don't exist in DB and can't be imported)
                            if not f.store:
                                continue
                            # Exclude computed fields that are read-only (no inverse)
                            if f.compute and not f.inverse:
                                continue
                            export_fields.append(fname)

                        sections.append(
                            ('Data Records', records, export_fields, True))
                except Exception as e:
                    warnings.append(f"Failed to export data records for {model_name}: {str(e)}")
            else:
                # TODO: In the future, a natural-key match (e.g. searching by code+company_id) 
                # could be implemented here to decide between creating a new record vs skipping 
                # for these master-data models. For now, we skip them entirely to prevent 
                # unique-constraint violations on target databases.
                warnings.append(
                    f'Skipped data-record export for {model_name}: this model is '
                    f'seeded independently on every target database and is not '
                    f'safe to export as literal records.'
                )
            all_depends.update(self._collect_ref_modules(sections))

            plan.append((model_name, sections, {'views': {}, 'fields': {}}, exclude_fields))

        # ---- Pass 1: settle every XML ID ----
        for _model_name, sections, aliases, _exclude_fields in plan:
            for _comment, records, _fields, _is_data in sections:
                self._assign_record_ids(
                    records, module_slug, seen_ids, id_overrides, warnings,
                    aliases=None if _is_data else aliases)

        adopted = sum(len(a['views']) + len(a['fields']) for _m, _s, a, _ex in plan)
        if adopted:
            warnings.append(
                f'{adopted} Studio customisation(s) will be adopted on the target '
                f'database if they already exist there, rather than duplicated — '
                f'a Studio field cannot be created twice (unique model+name). '
                f'An adopted record then belongs to this module, so uninstalling '
                f'it removes that record; for a field, the column and its data.'
            )

        # ---- Pass 2: render ----
        split_schema = len(plan) > 1
        schema_models = []
        schema_fields = []
        schema_o2m_fields = []
        schema_aliases = {'views': {}, 'fields': {}}
        for model_name, sections, aliases, exclude_fields in plan:
            custom_sections = []
            data_sections = []
            if split_schema:
                schema_aliases['fields'].update(aliases['fields'])
                aliases = {'views': aliases['views'], 'fields': {}}
            for comment, records, fields, is_data in sections:
                def _render(recs):
                    return (
                            f'    <!-- {comment} for {model_name} -->\n'
                            + self._records_to_xml(
                        recs, fields, warnings,
                        lenient_refs=is_data, id_overrides=id_overrides,
                        exclude_fields=exclude_fields, forcecreate=is_data)
                    )
                if split_schema and comment == 'Model':
                    schema_models.append(_render(records))
                    continue
                if split_schema and comment == 'Custom Fields':
                    plain_fields = records.filtered(lambda f: f.ttype != 'one2many')
                    o2m_fields = records - plain_fields
                    if plain_fields:
                        schema_fields.append(_render(plain_fields))
                    if o2m_fields:
                        schema_o2m_fields.append(_render(o2m_fields))
                    continue
                (data_sections if is_data else custom_sections).append(_render(records))

            header_attrs = self._collect_base_view_attributes(model_name)
            attrs_call = self._base_view_attributes_call(header_attrs)
            all_depends.update(x.split('.', 1)[0] for x in header_attrs)
            for view_xml_id, attrs in header_attrs.items():
                warnings.append(
                    f'{", ".join(sorted(attrs))} of "{view_xml_id}" is stored on '
                    f'a view owned by another module, so it is re-applied by a '
                    f'function call instead of being exported as a record: the '
                    f'target keeps it after this module is uninstalled, and '
                    f'clearing it on this database will not clear it there.'
                )

            if custom_sections or data_sections or attrs_call:
                body = ''
                if custom_sections or attrs_call:
                    body += ('    <data>\n'
                             + self._adoption_call(module_slug, aliases)
                             + attrs_call
                             + ''.join(custom_sections)
                             + self._report_alias_call(module_slug)
                             + '    </data>\n\n')
                if data_sections:
                    # noupdate: data records are seeded once and then left to
                    # the target database — a re-import must not overwrite
                    # whatever happened to them there.
                    body += ('    <data noupdate="1">\n'
                             + ''.join(data_sections)
                             + '    </data>\n\n')
                data_xml = (
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<odoo>\n\n'
                    + body
                    + '</odoo>\n'
                )
                data_filename = model_name.replace('.', '_') + '.xml'
                data_file_contents[data_filename] = data_xml
                data_file_list.append(f'data/{data_filename}')
        if split_schema and (schema_models or schema_fields or schema_o2m_fields):
            data_file_contents['00_schema.xml'] = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<odoo>\n\n'
                '    <data>\n'
                + self._adoption_call(module_slug, schema_aliases)
                + ''.join(schema_models + schema_fields + schema_o2m_fields)
                + '    </data>\n\n'
                '</odoo>\n'
            )
            data_file_list.insert(0, 'data/00_schema.xml')

        all_depends.discard(module_slug)
        all_depends = {
            m for m in all_depends
            if not m.startswith(self._EXPORT_MODULE_PREFIX)
        }
        depends_repr = repr(sorted(all_depends))
        data_files_repr = repr(data_file_list).replace("'", '"')
        if not app_name:
            first_model = export_configs[0].get('model', 'Unknown Model') if export_configs else 'Unknown Model'
            app_name = f'Cyllo Studio Export — {first_model} {"and others" if len(export_configs) > 1 else ""}'

        manifest_src = (
            f'# -*- coding: utf-8 -*-\n'
            f'# Auto-generated by Cyllo Studio Export on {today}\n'
            f'{{\n'
            f'    "name": "{app_name}",\n'
            f'    "version": "17.0.1.0.0",\n'
            f'    "category": "Studio",\n'
            f'    "summary": "Studio customisations and data export",\n'
            f'    "author": "Cyllo",\n'
            f'    "depends": {depends_repr},\n'
            f'    "data": {data_files_repr},\n'
            + (
            f'    "installable": True,\n'
            f'    "auto_install": False,\n'
            f'    "application": {is_application},\n'
            f'    "license": "LGPL-3",\n'
            f'}}\n'
            )
        )

        init_src = '# -*- coding: utf-8 -*-\n# Auto-generated by Cyllo Studio Export\n'

        def _check_refs(data_file_list, data_file_contents, warnings):
            defined_ids = set()
            for fname in data_file_list:
                basename = fname.split('data/')[-1]
                content = data_file_contents[basename]
                try:
                    tree = etree.fromstring(content.encode('utf-8'))
                    for element in tree.iter():
                        if element.get('id'):
                            defined_ids.add(element.get('id'))
                        ref_val = element.get('ref')
                        if ref_val and '.' not in ref_val and ref_val not in defined_ids:
                            warnings.append(f"REF NOT DEFINED BEFORE USE: {ref_val} in {fname}:{element.sourceline}")
                        eval_val = element.get('eval')
                        if eval_val:
                            import re
                            for m in re.finditer(r"ref\(['\"]([^'\"]+)['\"]\)", eval_val):
                                r_val = m.group(1)
                                if '.' not in r_val and r_val not in defined_ids:
                                    warnings.append(f"REF NOT DEFINED BEFORE USE: {r_val} in {fname}:{element.sourceline}")
                except Exception:
                    pass

        _check_refs(data_file_list, data_file_contents, warnings)

        warnings_txt = '\n'.join(warnings) if warnings else 'No warnings — all relational fields resolved successfully.\n'

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(f'{module_slug}/__manifest__.py', manifest_src)
            zf.writestr(f'{module_slug}/__init__.py', init_src)
            for fname, fcontent in data_file_contents.items():
                zf.writestr(f'{module_slug}/data/{fname}', fcontent)
            zf.writestr(f'{module_slug}/warnings.txt', warnings_txt)

        zip_bytes = buf.getvalue()
        zip_b64 = base64.b64encode(zip_bytes).decode('ascii')

        _logger.info('Cyllo Studio Export: exported %d models → %s', len(export_configs), filename)
        return zip_b64, filename, warnings

    def _extract_module_zip(self, zip_bytes):
        addons_paths = [
            p.strip()
            for p in (tools.config.get('addons_path') or '').split(',')
            if p.strip()
        ]
        target_root = None
        for ap in addons_paths:
            if os.path.isdir(ap) and os.access(ap, os.W_OK):
                target_root = ap
                break

        if not target_root:
            raise UserError(_('No writable addons path found. Tried: %s') % ', '.join(addons_paths))

        try:
            buf = io.BytesIO(zip_bytes)
            with zipfile.ZipFile(buf, 'r') as zf:
                names = zf.namelist()
                if not names:
                    raise UserError(_('The uploaded zip file is empty.'))
                module_name = names[0].split('/')[0]
                if not module_name:
                    raise UserError(_('Could not determine module name from zip structure.'))

                if not re.fullmatch(r'[a-zA-Z0-9_]+', module_name):
                    raise UserError(_(f'Invalid module name "{module_name}" in zip file.'))

                dest_path = os.path.join(target_root, module_name)
                if os.path.isdir(dest_path):
                    shutil.rmtree(dest_path)

                zf.extractall(target_root)
                self._purge_module_caches(module_name)
                return module_name
        except zipfile.BadZipFile:
            raise UserError(_('The uploaded file is not a valid zip archive.'))

    @api.model
    def _purge_module_caches(self, module_name):
        """
        Forget everything the running process remembers about *module_name*.

        Odoo assumes a module's source never changes while the server is up, so
        it caches it permanently. Re-importing a Studio export breaks that
        assumption: :meth:`_extract_module_zip` deletes the old directory and
        writes a new one, and without this purge the install that follows runs
        against a mix of the old and the new module.

        Two caches have to go:

        * ``odoo.modules.module._get_manifest_cached`` is an unbounded
          ``lru_cache`` that nothing in Odoo ever invalidates. A manifest read
          before the re-import keeps winning afterwards, so the loader acts on
          keys the new manifest no longer declares. A ``pre_init_hook`` left
          over from an earlier version is the visible symptom::

              AttributeError: module 'odoo.addons.<name>' has no attribute
              'pre_init_hook'

          and a dropped data file or dependency fails the same way.

        * ``load_openerp_module`` returns early when ``odoo.addons.<name>`` is
          already in ``sys.modules``, so the previous Python code stays loaded
          no matter what is on disk. Its models are also still listed in
          ``MetaModel.module_to_models``, which has to be reset as well or the
          re-import would register each of them twice.
        """
        import odoo
        from odoo.models import MetaModel
        from odoo.modules import module as odoo_module

        try:
            odoo_module._get_manifest_cached.cache_clear()
        except AttributeError:  # private API, guard against it moving
            _logger.warning(
                'Cyllo Studio Import: no manifest cache to clear; %s may be '
                'installed from a stale manifest', module_name)

        qualname = 'odoo.addons.%s' % module_name
        MetaModel.module_to_models.pop(module_name, None)
        for name in [n for n in sys.modules
                     if n == qualname or n.startswith(qualname + '.')]:
            del sys.modules[name]
        if hasattr(odoo.addons, module_name):
            delattr(odoo.addons, module_name)

        # The directory was just replaced; let the import system re-stat it.
        importlib.invalidate_caches()

    @api.model
    def install_module_zip(self, zip_bytes):
        """
        Install an Odoo module delivered as raw *zip_bytes*.

        Writes the zip to the first writable entry in ``addons_path``,
        triggers a module list update, then installs the module.

        Returns:
            dict with keys ``ok`` (bool), ``message`` (str),
            ``module_name`` (str or None).
        """
        try:
            module_name = self._extract_module_zip(zip_bytes)
        except Exception as exc:
            _logger.exception('Cyllo Studio Import: extraction failed')
            return {
                'ok': False,
                'message': str(exc),
                'module_name': None,
            }

        # ---- Update module list so Odoo sees the new module ----
        try:
            self.env['ir.module.module'].sudo().update_list()
        except Exception as exc:
            _logger.exception('Cyllo Studio Import: update_list failed')
            return {
                'ok': False,
                'message': _(f'Module list update failed: {exc}'),
                'module_name': module_name,
            }

        # ---- Locate and install the module ----
        module_rec = self.env['ir.module.module'].sudo().search(
            [('name', '=', module_name)], limit=1
        )
        if not module_rec:
            return {
                'ok': False,
                'message': _(
                    f'Module "{module_name}" was extracted but could not be found '
                    f'in the module list. Check that the zip structure is correct '
                    f'(top-level folder must match the module name).'
                ),
                'module_name': module_name,
            }

        try:
            from odoo.modules.module import load_manifest as _load_manifest
            terp = _load_manifest(module_name)
            if terp:
                module_rec.sudo()._update_from_terp(terp)
                self.env.cr.commit()  # persist the corrected dep rows before install
        except Exception as exc:
            _logger.warning(
                'Cyllo Studio Import: could not refresh dependency rows for '
                '%s (%s); proceeding anyway', module_name, exc)

        try:
            if module_rec.state == 'installed':
                module_rec.with_context(
                    cyllo_studio_skip_folder_sync=True
                ).button_immediate_upgrade()
                action = 'upgraded'
            else:
                module_rec.button_immediate_install()
                action = 'installed'
        except Exception as exc:
            _logger.exception('Cyllo Studio Import: module install failed')
            return {
                'ok': False,
                'message': _(f'Module install failed: {exc}'),
                'module_name': module_name,
            }

        try:
            self.ensure_studio_report_aliases(module_name)
        except Exception:
            _logger.exception(
                'Cyllo Studio Import: could not restore the '
                'cyllo_studio_custom XML IDs of %s', module_name)

        return {
            'ok': True,
            'message': _(f'Module "{module_name}" {action} successfully.'),
            'module_name': module_name,
        }
