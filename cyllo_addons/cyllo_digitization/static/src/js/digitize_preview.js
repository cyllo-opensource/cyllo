/** @odoo-module **/

import { Component, useState, onWillStart, onWillUpdateProps } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";

/**
 * Searchable Many2one dropdown sub-component.
 *
 * Performs live name_search against the comodel and lets the user either
 * pick an existing record or toggle "Create" for an unresolved AI value.
 */
export class DigitizeMany2One extends Component {
    static template = "cyllo_digitization.DigitizeMany2One";
    static props = {
        comodel: { type: String },
        value: { type: [Number, Boolean, { value: false }], optional: true },
        displayName: { type: [String, { value: null }], optional: true },
        aiText: { type: [String, { value: null }], optional: true },
        status: { type: String, optional: true },
        onChange: { type: Function },
        onCreateToggle: { type: Function, optional: true },
        createEnabled: { type: Boolean, optional: true },
        creationMode: { type: String, optional: true },
    };
    static defaultProps = {
        value: false,
        displayName: null,
        aiText: null,
        status: "empty",
        createEnabled: false,
        creationMode: "manual",
    };

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            searchText: "",
            results: [],
            showDropdown: false,
            loading: false,
            selectedId: this.props.value || false,
            selectedName: this.props.displayName || "",
        });
        this._debounce = null;

        onWillStart(async () => {
            if (this.state.selectedId && !this.state.selectedName && this.props.comodel) {
                try {
                    const res = await this.orm.read(this.props.comodel, [this.state.selectedId], ["display_name"]);
                    if (res && res[0]) {
                        this.state.selectedName = res[0].display_name;
                    }
                } catch (err) {
                    console.warn(
                        "[cyllo_digitization] Failed to fetch display name for:",
                        this.props.comodel,
                        this.state.selectedId,
                        err
                    );
                }
            }
        });

        onWillUpdateProps(async (nextProps) => {
            if (nextProps.value !== undefined && nextProps.value !== this.state.selectedId) {
                this.state.selectedId = nextProps.value || false;
                this.state.selectedName = nextProps.displayName || "";
                if (this.state.selectedId && !this.state.selectedName && nextProps.comodel) {
                    try {
                        const res = await this.orm.read(nextProps.comodel, [this.state.selectedId], ["display_name"]);
                        if (res && res[0]) {
                            this.state.selectedName = res[0].display_name;
                        }
                    } catch (err) {
                        console.warn(
                            "[cyllo_digitization] Failed to fetch display name on update for:",
                            nextProps.comodel,
                            this.state.selectedId,
                            err
                        );
                    }
                }
            } else if (nextProps.displayName && nextProps.displayName !== this.state.selectedName) {
                this.state.selectedName = nextProps.displayName;
            }
        });
    }

    get isUnresolved() {
        return this.props.status === "unresolved";
    }

    get isPartial() {
        return this.props.status === "partial";
    }

    onInputFocus() {
        // Show dropdown on focus with current search text or empty
        this._doSearch(this.state.searchText || "");
    }

    onInputChange(ev) {
        const value = ev.target.value;
        this.state.searchText = value;
        clearTimeout(this._debounce);
        this._debounce = setTimeout(() => this._doSearch(value), 300);
    }

    async _doSearch(text) {
        this.state.loading = true;
        this.state.showDropdown = true;
        try {
            const results = await this.orm.call(
                this.props.comodel,
                "name_search",
                [],
                { name: text || "", limit: 20 }
            );
            this.state.results = results.map(([id, name]) => ({ id, name }));
        } catch (err) {
            console.warn(
                "[cyllo_digitization] name_search failed for comodel:",
                this.props.comodel,
                "query:",
                text,
                err
            );
            this.state.results = [];
        }
        this.state.loading = false;
    }

    selectRecord(rec) {
        this.state.selectedId = rec.id;
        this.state.selectedName = rec.name;
        this.state.searchText = "";
        this.state.showDropdown = false;
        this.props.onChange(rec.id, rec.name);
    }

    clearSelection() {
        this.state.selectedId = false;
        this.state.selectedName = "";
        this.state.searchText = "";
        this.props.onChange(false, "");
    }

    onBlurDropdown() {
        // Delay closing so click on option registers first
        setTimeout(() => {
            this.state.showDropdown = false;
        }, 200);
    }

    onCreateChange(ev) {
        if (this.props.onCreateToggle) {
            this.props.onCreateToggle(ev.target.checked);
        }
    }
}

/**
 * Main preview dialog.
 *
 * Receives the rich payload from the backend `digitize()` method and renders
 * an editable form for user review before creating the record.
 */
export class DigitizePreviewDialog extends Component {
    static template = "cyllo_digitization.DigitizePreviewDialog";
    static components = { Dialog, DigitizeMany2One };
    static props = {
        close: { type: Function },
        data: { type: Object },
        configId: { type: Number },
        onCreated: { type: Function, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.action = useService("action");

        const data = this.props.data;
        this.modelName = data.model_name || "";
        this.modelDescription = data.model_description || "";
        this.duplicate = data.duplicate || { found: false };
        this.fieldMeta = data.field_meta || {};

        // Pre-populate create flags for unresolved fields configured with auto record_creation_mode
        const initialCreateFlags = {};
        for (const [fname, meta] of Object.entries(this.fieldMeta)) {
            if (meta.type === "many2one" && meta.status === "unresolved" && (meta.ai_text || meta.ai_value)) {
                if (meta.record_creation_mode === "auto") {
                    initialCreateFlags[fname] = meta.ai_text || meta.ai_value;
                }
            }
        }

        const initialLineCreateFlags = {};
        for (const [lfname, lmeta] of Object.entries(this.fieldMeta)) {
            if (lmeta.type === "one2many" && lmeta.lines) {
                lmeta.lines.forEach((lineMeta, lineIdx) => {
                    for (const [childField, cellMeta] of Object.entries(lineMeta)) {
                        if (cellMeta.type === "many2one" && cellMeta.status === "unresolved" && (cellMeta.ai_text || cellMeta.ai_value)) {
                            if (cellMeta.record_creation_mode === "auto") {
                                const flagKey = `${lfname}.${lineIdx}.${childField}`;
                                initialLineCreateFlags[flagKey] = cellMeta.ai_text || cellMeta.ai_value;
                            }
                        }
                    }
                });
            }
        }

        const initialTagCreateFlags = {};
        for (const [tfname, tmeta] of Object.entries(this.fieldMeta)) {
            if (tmeta.type === "many2many" && tmeta.tags) {
                tmeta.tags.forEach((tag) => {
                    if (tag.status === "unresolved" && tag.ai_value) {
                        const key = `${tfname}:${tag.ai_value}`;
                        if (tmeta.record_creation_mode === "auto") {
                            initialTagCreateFlags[key] = true;
                        }
                    }
                });
            }
        }

        // Build editable state from resolved_vals + field_meta
        this.state = useState({
            values: { ...(data.resolved_vals || {}) },
            createFlags: initialCreateFlags,
            lineCreateFlags: initialLineCreateFlags,
            tagCreateFlags: initialTagCreateFlags,
            creating: false,
            duplicateDismissed: false,
        });

        // Order fields: regular fields first, then one2many/many2many
        const entries = Object.entries(this.fieldMeta);
        this.regularFields = entries.filter(
            ([, m]) => !["one2many", "many2many"].includes(m.type) || m.has_children === true && m.type === 'many2one'
        );
        this.lineFields = entries.filter(
            ([, m]) => m.type === "one2many"
        );
        this.tagFields = entries.filter(
            ([, m]) => m.type === "many2many" && !m.has_children
        );
    }

    get showDuplicateWarning() {
        return this.duplicate.found && !this.state.duplicateDismissed;
    }

    get dialogTitle() {
        return _t("Record Preview");
    }

    get hasAutoSequence() {
        return Object.values(this.fieldMeta).some((m) => m.is_auto_sequence);
    }

    get blockedReasons() {
        const reasons = [];
        // 1. Check top-level regular fields
        for (const [fname, meta] of Object.entries(this.fieldMeta)) {
            if (meta.record_creation_mode === "cancel") {
                if (meta.type === "many2one") {
                    const val = this.state.values[fname];
                    if (!val || val === false) {
                        reasons.push(
                            _t("Field '%s' is not matched in the database.", meta.label || fname)
                        );
                    }
                } else if (meta.type === "many2many") {
                    const val = this.state.values[fname];
                    const hasValidTags = Array.isArray(val) && val.length > 0;
                    const hasUnresolved = (meta.tags || []).some((t) => t.status === "unresolved");
                    if (!hasValidTags || hasUnresolved) {
                        reasons.push(
                            _t("Field '%s' has missing or unmatched tags.", meta.label || fname)
                        );
                    }
                }
            } else if (meta.type === "one2many") {
                // 2. Check child fields inside one2many lines
                const lines = this.state.values[fname] || [];
                lines.forEach((line, idx) => {
                    const lineMeta = meta.lines?.[idx] || {};
                    for (const [childField, cellMeta] of Object.entries(lineMeta)) {
                        if (cellMeta.record_creation_mode === "cancel") {
                            const val = line[childField];
                            if (!val || val === false) {
                                const clabel = cellMeta.label || meta.children_schema?.[childField]?.label || childField;
                                reasons.push(
                                    _t("Field '%s' on item #%s is not matched in the database.", clabel, idx + 1)
                                );
                            }
                        }
                    }
                });
            }
        }
        return reasons;
    }

    get isCreationBlocked() {
        return this.blockedReasons.length > 0;
    }

    // ── Field value change handlers ──────────────────────────────────

    onScalarChange(fieldName, ev) {
        this.state.values[fieldName] = ev.target.value;
    }

    onNumberChange(fieldName, ev) {
        const val = parseFloat(ev.target.value);
        this.state.values[fieldName] = isNaN(val) ? 0 : val;
    }

    onIntegerChange(fieldName, ev) {
        const val = parseInt(ev.target.value, 10);
        this.state.values[fieldName] = isNaN(val) ? 0 : val;
    }

    onBooleanChange(fieldName, ev) {
        this.state.values[fieldName] = ev.target.checked;
    }

    onSelectionChange(fieldName, ev) {
        this.state.values[fieldName] = ev.target.value || false;
    }

    onMany2oneChange(fieldName, id, _name) {
        this.state.values[fieldName] = id;
        // If user picked a record, clear create flag
        if (id && this.state.createFlags[fieldName]) {
            delete this.state.createFlags[fieldName];
        }
    }

    onMany2oneCreate(fieldName, aiText, checked) {
        if (checked) {
            this.state.createFlags[fieldName] = aiText;
        } else {
            delete this.state.createFlags[fieldName];
        }
    }

    // ── One2many line handlers ────────────────────────────────────────

    onLineCellChange(fieldName, lineIdx, childField, value) {
        const lines = this.state.values[fieldName] || [];
        if (lines[lineIdx]) {
            lines[lineIdx][childField] = value;
        }
    }

    onLineScalarChange(fieldName, lineIdx, childField, ev) {
        this.onLineCellChange(fieldName, lineIdx, childField, ev.target.value);
    }

    onLineNumberChange(fieldName, lineIdx, childField, ev) {
        const val = parseFloat(ev.target.value);
        this.onLineCellChange(fieldName, lineIdx, childField, isNaN(val) ? 0 : val);
    }

    onLineMany2oneChange(fieldName, lineIdx, childField, id, _name) {
        this.onLineCellChange(fieldName, lineIdx, childField, id);
        const flagKey = `${fieldName}.${lineIdx}.${childField}`;
        if (id && this.state.lineCreateFlags[flagKey]) {
            delete this.state.lineCreateFlags[flagKey];
        }
    }

    onLineMany2oneCreate(fieldName, lineIdx, childField, aiText, checked) {
        const flagKey = `${fieldName}.${lineIdx}.${childField}`;
        if (checked) {
            this.state.lineCreateFlags[flagKey] = aiText;
        } else {
            delete this.state.lineCreateFlags[flagKey];
        }
    }

    removeLine(fieldName, lineIdx) {
        const lines = this.state.values[fieldName] || [];
        lines.splice(lineIdx, 1);
        // Also clean up associated line meta
        const meta = this.fieldMeta[fieldName];
        if (meta && meta.lines) {
            meta.lines.splice(lineIdx, 1);
        }
    }

    // ── Many2many tag handlers ───────────────────────────────────────

    onTagCreateToggle(fieldName, tagValue, checked) {
        const key = `${fieldName}:${tagValue}`;
        this.state.tagCreateFlags[key] = checked;
    }

    // ── Duplicate actions ────────────────────────────────────────────

    async openExistingRecord() {
        try {
            await this.action.doAction({
                type: "ir.actions.act_window",
                res_model: this.modelName,
                res_id: this.duplicate.record_id,
                views: [[false, "form"]],
                target: "current",
            });
            this.props.close();
        } catch (err) {
            console.error(
                "[cyllo_digitization] Failed to open existing record:",
                this.modelName,
                this.duplicate.record_id,
                err
            );
        }
    }

    dismissDuplicate() {
        this.state.duplicateDismissed = true;
    }

    // ── Create record ────────────────────────────────────────────────

    async onConfirmCreate() {
        if (this.isCreationBlocked) {
            console.warn(
                "[cyllo_digitization] Record creation blocked because required fields are not matched:",
                this.blockedReasons
            );
            this.notification.add(
                _t("Record creation is blocked because required fields are not matched in the database."),
                { type: "danger" }
            );
            return;
        }
        this.state.creating = true;
        try {
            const tagCreateFlagsPayload = {};
            for (const [key, enabled] of Object.entries(this.state.tagCreateFlags || {})) {
                if (enabled) {
                    const colonIdx = key.indexOf(":");
                    if (colonIdx !== -1) {
                        const fName = key.slice(0, colonIdx);
                        const tagVal = key.slice(colonIdx + 1);
                        if (!tagCreateFlagsPayload[fName]) {
                            tagCreateFlagsPayload[fName] = [];
                        }
                        tagCreateFlagsPayload[fName].push(tagVal);
                    }
                }
            }

            const result = await this.orm.call(
                "cyllo.digitize",
                "create_record",
                [[]],
                {
                    config_id: this.props.configId,
                    final_vals: JSON.parse(JSON.stringify(this.state.values)),
                    create_flags: { ...this.state.createFlags },
                    line_create_flags: { ...this.state.lineCreateFlags },
                    tag_create_flags: tagCreateFlagsPayload,
                    file_name: this.props.data?.file_name,
                    file_data: this.props.data?.file_data,
                    file_type: this.props.data?.file_type,
                }
            );

            if (result.status === "created") {
                this.notification.add(
                    _t("Record created: %s", result.record_name),
                    { type: "success" }
                );
                // Navigate to the new record
                await this.action.doAction({
                    type: "ir.actions.act_window",
                    res_model: result.model_name,
                    res_id: result.record_id,
                    views: [[false, "form"]],
                    target: "current",
                });
                if (this.props.onCreated) {
                    this.props.onCreated(result);
                }
                this.props.close();
            } else {
                console.error(
                    "[cyllo_digitization] Record creation failed on server:",
                    result.message || "Unknown error",
                    result
                );
                this.notification.add(
                    result.message || _t("Failed to create record."),
                    { type: "danger" }
                );
            }
        } catch (err) {
            console.error("[cyllo_digitization] Error creating digitized record:", err);
            const msg = err.data?.message || err.message || _t("An error occurred.");
            this.notification.add(msg, { type: "danger" });
        }
        this.state.creating = false;
    }

    // ── Helpers for the template ──────────────────────────────────────

    getInputType(ftype) {
        switch (ftype) {
            case "integer":
                return "number";
            case "float":
            case "monetary":
                return "number";
            case "date":
                return "date";
            case "datetime":
                return "datetime-local";
            case "boolean":
                return "checkbox";
            default:
                return "text";
        }
    }

    isNumericType(ftype) {
        return ["integer", "float", "monetary"].includes(ftype);
    }

    getSelectionEntries(meta) {
        return Object.entries(meta.selection || {});
    }

    getStatusBadgeClass(status) {
        switch (status) {
            case "auto":
                return "dp-badge-auto";
            case "matched":
                return "dp-badge-matched";
            case "partial":
                return "dp-badge-partial";
            case "unresolved":
                return "dp-badge-unresolved";
            default:
                return "dp-badge-empty";
        }
    }

    getStatusLabel(status) {
        switch (status) {
            case "auto":
                return _t("Auto");
            case "matched":
                return _t("Matched");
            case "partial":
                return _t("Partial");
            case "unresolved":
                return _t("Not found");
            case "empty":
                return _t("Empty");
            default:
                return "";
        }
    }
}
