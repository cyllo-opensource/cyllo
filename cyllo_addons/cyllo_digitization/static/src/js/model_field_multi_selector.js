/** @odoo-module **/

import { Component, useState, onWillStart, useEffect } from "@odoo/owl";

import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { usePopover } from "@web/core/popover/popover_hook";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { ModelFieldSelectorPopover } from "@web/core/model_field_selector/model_field_selector_popover";
import { useLoadPathDescription, useLoadFieldInfo } from "@web/core/model_field_selector/utils";

/**
 * Extended popover that:
 *  - Auto-drills into one2many fields (children always needed)
 */
class DigitizationModelFieldSelectorPopover extends ModelFieldSelectorPopover {

    filter(fieldDefs, path) {
        const filteredKeys = Object.keys(fieldDefs).filter((k) => {
            const def = fieldDefs[k];
            if (!def.name) def.name = k;
            return this.props.filter ? this.props.filter(def, path) : true;
        });
        return Object.fromEntries(filteredKeys.map((k) => [k, fieldDefs[k]]));
    }

    selectField(field) {
        // For one2many fields, children are always required for extraction; clicking the item auto-drills down
        if (field.type === "properties" || (this.props.followRelations && field.type === "one2many")) {
            return this.followRelation(field);
        }
        return super.selectField(field);
    }
}

function extractModelId(val) {
    if (!val) return false;
    if (Array.isArray(val)) return val[0] || false;
    if (typeof val === "object" && "id" in val) return val.id || false;
    if (typeof val === "number") return val;
    return false;
}

function cloneModelId(val) {
    if (!val) return false;
    if (Array.isArray(val)) return [val[0], val[1] || ""];
    if (typeof val === "object" && "id" in val) return [val.id, val.name || val.display_name || ""];
    if (typeof val === "number") return [val, ""];
    return false;
}

export class ModelFieldMultiSelector extends Component {
    static template = "cyllo_digitization.ModelFieldMultiSelector";
    static props = {
        ...standardFieldProps,
        modelField: { type: String, optional: true },
        showDebugNames: { type: Boolean, optional: true },
        showDebugInput: { type: Boolean, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.fieldService = useService("field");
        this.dialog = useService("dialog");
        this.loadPathDescription = useLoadPathDescription();
        this.loadFieldInfo = useLoadFieldInfo();
        this.popover = usePopover(DigitizationModelFieldSelectorPopover, {
            popoverClass: "o_popover_field_selector cyllo_field_selector_popover",
            position: "bottom-start",
        });

        this.rootFieldDefs = {};
        // Cache of required field names per model: { "sale.order": Set(["partner_id", ...]), "sale.order.line": Set([...]) }
        this._requiredFieldsCache = {};
        // Cache of ir.model ID to model technical name: { 15: "sale.order" }
        this._modelInfoCache = {};

        this.lastModelId = false;
        this.lastModelName = "";
        this.isConfirmingModelChange = false;

        this.state = useState({
            sections: [],
            totalCount: 0,
            resolvedModel: "",
            lastPaths: [],
            missingRequired: [],   // [{path, label, sectionTitle, type, isRelational, needsChildren}]
            bareParentFields: [],  // [{fullPath, leafName, label, type, relation}]
        });

        onWillStart(async () => {
            const mVal = this.props.record.data.model_id;
            const modelField = this.props.modelField || "model_name";
            const initialDirect = this.props.record.data[modelField];
            const initialId = extractModelId(mVal);
            if (initialId && initialDirect) {
                this._modelInfoCache[initialId] = initialDirect;
            }

            const m = await this.resolveModel();
            this.lastModelId = cloneModelId(mVal);
            this.lastModelName = m;
            this.state.lastPaths = [...this.paths];
            await this.loadDescriptions();
        });

        useEffect(
            () => {
                (async () => {
                    if (this.isConfirmingModelChange) {
                        return;
                    }

                    const currVal = this.props.record.data.model_id;
                    const currId = extractModelId(currVal);
                    const prevId = extractModelId(this.lastModelId);
                    const isDirty = Boolean(this.props.record.dirty);
                    const isModelDirty = Boolean(
                        this.props.record._changes &&
                        ("model_id" in this.props.record._changes ||
                         (this.props.modelField && this.props.modelField in this.props.record._changes))
                    );

                    // When the record is not dirty (e.g. Discard, Save, Pager switch, initial load),
                    // do not prompt; silently sync component state to the record data.
                    if (!isDirty) {
                        const prevModel = this.state.resolvedModel;
                        const newModel = await this.resolveModel();
                        this.lastModelId = cloneModelId(currVal);
                        this.lastModelName = newModel;

                        const pathsStr = JSON.stringify(this.paths);
                        if (newModel !== prevModel || JSON.stringify(this.state.lastPaths) !== pathsStr) {
                            this.state.lastPaths = [...this.paths];
                            await this.loadDescriptions();
                        }
                        return;
                    }

                    const modelChanged = prevId !== currId;
                    const hasConfiguredFields = this.paths.length > 0;

                    if (modelChanged && prevId && hasConfiguredFields && isModelDirty) {
                        this.isConfirmingModelChange = true;
                        const savedPrevModelId = cloneModelId(this.lastModelId);
                        const savedPrevModelName = this.lastModelName;

                        let handled = false;
                        const handleCancel = async () => {
                            if (handled) return;
                            handled = true;
                            try {
                                await this.props.record.update({
                                    model_id: savedPrevModelId,
                                    model_name: savedPrevModelName,
                                });
                                this.state.resolvedModel = savedPrevModelName;
                                await this.loadDescriptions();
                            } catch (err) {
                                console.error("[cyllo_digitization] Failed to revert model change on cancel:", err);
                            } finally {
                                this.isConfirmingModelChange = false;
                            }
                        };

                        const handleConfirm = async () => {
                            if (handled) return;
                            handled = true;
                            try {
                                const newModel = await this.resolveModel();
                                const currentVal = this.props.record.data.model_id;
                                this.lastModelId = cloneModelId(currentVal);
                                this.lastModelName = newModel;
                                this.state.resolvedModel = newModel;
                                await this.props.record.update({
                                    [this.props.name]: [],
                                    field_configs: {},
                                });
                                this.state.lastPaths = [];
                                await this.loadDescriptions();
                            } catch (err) {
                                console.error("[cyllo_digitization] Failed to apply model change on confirm:", err);
                            } finally {
                                this.isConfirmingModelChange = false;
                            }
                        };

                        this.dialog.add(ConfirmationDialog, {
                            title: _t("Change Model"),
                            body: _t(
                                "Changing the model will clear all configured fields for this digitization configuration. Do you want to proceed?"
                            ),
                            confirmLabel: _t("Proceed"),
                            cancelLabel: _t("Cancel"),
                            confirm: handleConfirm,
                            cancel: handleCancel,
                            dismiss: handleCancel,
                        });
                        return;
                    }

                    const prevModel = this.state.resolvedModel;
                    const newModel = await this.resolveModel();
                    this.lastModelId = cloneModelId(currVal);
                    this.lastModelName = newModel;

                    const pathsStr = JSON.stringify(this.paths);
                    if (newModel !== prevModel || JSON.stringify(this.state.lastPaths) !== pathsStr) {
                        this.state.lastPaths = [...this.paths];
                        await this.loadDescriptions();
                    }
                })();
            },
            () => [
                this.props.record.data[this.props.modelField || "model_name"],
                JSON.stringify(this.props.record.data.model_id),
                JSON.stringify(this.paths),
                JSON.stringify(this.fieldConfigs),
                this.props.record.dirty,
            ]
        );
    }

    get fieldConfigs() {
        const val = this.props.record.data.field_configs;
        if (val && typeof val === "object" && !Array.isArray(val)) {
            return val;
        }
        if (typeof val === "string" && val.trim()) {
            try {
                const parsed = JSON.parse(val);
                return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
            } catch (err) {
                console.warn("[cyllo_digitization] Failed to parse field_configs JSON:", val, err);
                return {};
            }
        }
        return {};
    }

    get resModel() {
        if (this.isConfirmingModelChange && this.lastModelName) {
            return this.lastModelName;
        }
        const modelIdVal = this.props.record.data.model_id;
        const modelId = extractModelId(modelIdVal);
        if (modelId && this._modelInfoCache[modelId]) {
            return this._modelInfoCache[modelId];
        }
        const modelField = this.props.modelField || "model_name";
        const val = this.props.record.data[modelField];
        if (val) {
            return val;
        }
        if (this.state.resolvedModel) {
            return this.state.resolvedModel;
        }
        return "";
    }

    async getModelNameForId(modelId) {
        if (!modelId || typeof modelId !== "number") {
            return "";
        }
        if (this._modelInfoCache[modelId]) {
            return this._modelInfoCache[modelId];
        }
        try {
            const [rec] = await this.orm.read("ir.model", [modelId], ["model"]);
            if (rec && rec.model) {
                this._modelInfoCache[modelId] = rec.model;
                return rec.model;
            }
        } catch (e) {
            console.warn("[cyllo_digitization] Error reading ir.model for id:", modelId, e);
        }
        return "";
    }

    async resolveModel() {
        const modelIdVal = this.props.record.data.model_id;
        const modelId = extractModelId(modelIdVal);
        let model = "";
        if (modelId) {
            model = await this.getModelNameForId(modelId);
        }
        if (!model) {
            const modelField = this.props.modelField || "model_name";
            model = this.props.record.data[modelField] || "";
        }
        if (this.state.resolvedModel !== model) {
            this.state.resolvedModel = model;
            this.rootFieldDefs = {};
            this._requiredFieldsCache = {};
        }
        return model;
    }

    get paths() {
        const val = this.props.record.data[this.props.name];
        let rawPaths = [];
        if (Array.isArray(val)) {
            rawPaths = val;
        } else if (typeof val === "string" && val.trim()) {
            try {
                const parsed = JSON.parse(val);
                rawPaths = Array.isArray(parsed) ? parsed : [];
            } catch (err) {
                console.warn("[cyllo_digitization] Failed to parse paths JSON:", val, err);
                rawPaths = [];
            }
        }
        // If a subfield like 'order_line.price_unit' or 'partner_id.vat' exists,
        // prune the naked parent 'order_line' or 'partner_id' so it does not show as a duplicate badge
        const parentPrefixes = new Set();
        for (const p of rawPaths) {
            if (typeof p === "string" && p.includes(".")) {
                parentPrefixes.add(p.split(".")[0]);
            }
        }
        return rawPaths.filter((p) => !parentPrefixes.has(p));
    }

    /**
     * Load and cache the set of required field names for a given model.
     * Includes information on whether each field has a default value defined in code.
     */
    async _getRequiredFields(modelName) {
        if (this._requiredFieldsCache[modelName]) {
            return this._requiredFieldsCache[modelName];
        }
        try {
            const required = new Map();
            let reqInfo = null;
            try {
                reqInfo = await this.orm.call("cyllo.digitize", "get_model_required_fields_info", [modelName]);
            } catch (err) {
                console.warn("[cyllo_digitization] Failed to get model required fields info for:", modelName, err);
            }

            if (reqInfo && typeof reqInfo === "object" && Object.keys(reqInfo).length) {
                for (const [name, info] of Object.entries(reqInfo)) {
                    required.set(name, {
                        name: name,
                        string: info.string || name,
                        type: info.type,
                        relation: info.relation || null,
                        readonly: info.readonly || false,
                        has_code_default: Boolean(info.has_code_default),
                    });
                }
            } else {
                const fieldDefs = await this.fieldService.loadFields(modelName);
                for (const [name, def] of Object.entries(fieldDefs)) {
                    if (def.required && def.store !== false) {
                        required.set(name, {
                            name: name,
                            string: def.string || name,
                            type: def.type,
                            relation: def.relation || null,
                            readonly: def.readonly || false,
                            has_code_default: false,
                        });
                    }
                }
            }
            this._requiredFieldsCache[modelName] = required;
            return required;
        } catch (err) {
            console.error("[cyllo_digitization] Failed to load required fields for model:", modelName, err);
            return new Map();
        }
    }

    async loadDescriptions() {
        const resModel = this.resModel;
        if (!resModel) {
            this.state.sections = [];
            this.state.totalCount = 0;
            this.state.missingRequired = [];
            return;
        }

        let rootFields = this.rootFieldDefs;
        if (!rootFields || !Object.keys(rootFields).length) {
            try {
                rootFields = await this.fieldService.loadFields(resModel);
                this.rootFieldDefs = rootFields;
            } catch (err) {
                console.error("[cyllo_digitization] Failed to load field definitions for model:", resModel, err);
                rootFields = {};
            }
        }

        const paths = this.paths;
        const groupsMap = new Map();

        // Pre-load required fields for root model
        const rootRequired = await this._getRequiredFields(resModel);

        // Collect relation models we need required fields for
        const relationModels = new Map();  // rootFieldName -> relation model name
        for (const path of paths) {
            if (!path) continue;
            const parts = path.split(".");
            if (parts.length > 1) {
                const rootName = parts[0];
                const rootDef = rootFields[rootName] || {};
                if (rootDef.relation && !relationModels.has(rootName)) {
                    relationModels.set(rootName, rootDef.relation);
                }
            }
        }

        // Pre-load required fields for all relational sections
        const relRequired = new Map();  // rootFieldName -> Map(name -> info)
        for (const [rootName, relModel] of relationModels.entries()) {
            relRequired.set(rootName, await this._getRequiredFields(relModel));
        }

        const bareParentFields = [];
        for (const path of paths) {
            if (!path) continue;
            let displayNames = [path];
            try {
                const res = await this.loadPathDescription(resModel, path);
                if (res.displayNames && res.displayNames.length) {
                    displayNames = res.displayNames;
                }
            } catch (err) {
                console.warn("[cyllo_digitization] Failed to load path description for path:", path, "on model:", resModel, err);
            }

            const parts = path.split(".");
            if (parts.length === 1) {
                // Direct top-level field
                const fieldName = parts[0];
                const sectionKey = "__general__";
                if (!groupsMap.has(sectionKey)) {
                    groupsMap.set(sectionKey, {
                        key: sectionKey,
                        title: _t("Standard Fields"),
                        subtitle: resModel,
                        relationModel: resModel,
                        type: "general",
                        items: [],
                    });
                }
                const rootDef = rootFields[fieldName] || {};
                const reqInfo = rootRequired.get(fieldName);
                const hasCodeDefault = reqInfo ? reqInfo.has_code_default : false;
                const isOne2Many = rootDef.type === "one2many";
                const fieldType = rootDef.type || "";
                if (isOne2Many) {
                    bareParentFields.push({
                        fullPath: path,
                        leafName: fieldName,
                        label: displayNames[0] || fieldName,
                        type: rootDef.type,
                        relation: rootDef.relation || "",
                    });
                }
                const conf = this.fieldConfigs[path] || {};
                const hasCustomDefault = conf.default_value !== undefined && conf.default_value !== null && conf.default_value !== "";
                const isRequired = Boolean(reqInfo && !hasCodeDefault && !hasCustomDefault);
                let customDefaultValue = null;
                if (hasCustomDefault) {
                    const cd = conf.default_value;
                    if (Array.isArray(cd)) {
                        if (cd.length === 2 && (typeof cd[0] === "number" || typeof cd[0] === "string") && typeof cd[1] === "string") {
                            customDefaultValue = cd[1];
                        } else {
                            customDefaultValue = cd.map((x) => (Array.isArray(x) && x.length >= 2 ? x[1] : x)).join(", ");
                        }
                    } else if (typeof cd === "object" && cd !== null && cd.display_name) {
                        customDefaultValue = cd.display_name;
                    } else {
                        customDefaultValue = String(cd);
                    }
                }

                groupsMap.get(sectionKey).items.push({
                    fullPath: path,
                    leafName: fieldName,
                    label: displayNames[0] || fieldName,
                    isRequired,
                    isBareOne2many: isOne2Many,
                    type: fieldType,
                    hasCustomDefault,
                    customDefaultValue,
                    recordCreationMode: conf.record_creation_mode || null,
                });
            } else {
                // Relational child field
                const rootName = parts[0];
                const rootDef = rootFields[rootName] || {};
                const sectionKey = rootName;
                if (!groupsMap.has(sectionKey)) {
                    const rootReqInfo = rootRequired.get(rootName);
                    const rootHasCodeDefault = rootReqInfo ? rootReqInfo.has_code_default : false;
                    const rootConf = this.fieldConfigs[rootName] || {};
                    const rootHasCustomDefault = rootConf.default_value !== undefined && rootConf.default_value !== null && rootConf.default_value !== "";
                    const isSectionRequired = Boolean(rootReqInfo && !rootHasCodeDefault && !rootHasCustomDefault);
                    groupsMap.set(sectionKey, {
                        key: sectionKey,
                        title: displayNames[0] || rootName,
                        technicalName: rootName,
                        relationModel: rootDef.relation || "",
                        type: rootDef.type || "relational",
                        isRequired: isSectionRequired,
                        items: [],
                    });
                }
                const leafName = parts.slice(1).join(".");
                const leafLabel = displayNames.slice(1).join(" > ") || leafName;
                const childReq = relRequired.get(rootName);
                const reqInfo = childReq ? childReq.get(leafName) : null;
                const hasCodeDefault = reqInfo ? reqInfo.has_code_default : false;

                let fieldType = "";
                try {
                    const info = await this.loadFieldInfo(resModel, path);
                    fieldType = info?.fieldDef?.type || "";
                } catch (err) {
                    console.warn("[cyllo_digitization] Failed to load field info for path:", path, err);
                }
                if (!fieldType && parts.length === 2 && rootDef.relation) {
                    try {
                        const relFields = await this.fieldService.loadFields(rootDef.relation);
                        fieldType = relFields[parts[1]]?.type || "";
                    } catch (err) {
                        console.warn("[cyllo_digitization] Failed to load relation fields for:", rootDef.relation, err);
                    }
                }

                const conf = this.fieldConfigs[path] || {};
                const hasCustomDefault = conf.default_value !== undefined && conf.default_value !== null && conf.default_value !== "";
                const isRequired = Boolean(reqInfo && !hasCodeDefault && !hasCustomDefault);
                let customDefaultValue = null;
                if (hasCustomDefault) {
                    const cd = conf.default_value;
                    if (Array.isArray(cd)) {
                        if (cd.length === 2 && (typeof cd[0] === "number" || typeof cd[0] === "string") && typeof cd[1] === "string") {
                            customDefaultValue = cd[1];
                        } else {
                            customDefaultValue = cd.map((x) => (Array.isArray(x) && x.length >= 2 ? x[1] : x)).join(", ");
                        }
                    } else if (typeof cd === "object" && cd !== null && cd.display_name) {
                        customDefaultValue = cd.display_name;
                    } else {
                        customDefaultValue = String(cd);
                    }
                }

                groupsMap.get(sectionKey).items.push({
                    fullPath: path,
                    leafName: leafName,
                    label: leafLabel,
                    isRequired,
                    type: fieldType,
                    hasCustomDefault,
                    customDefaultValue,
                    recordCreationMode: conf.record_creation_mode || null,
                });
            }
        }

        const sections = [];
        if (groupsMap.has("__general__")) {
            sections.push(groupsMap.get("__general__"));
            groupsMap.delete("__general__");
        }
        for (const sec of groupsMap.values()) {
            sections.push(sec);
        }

        this.state.sections = sections;
        this.state.totalCount = paths.length;
        this.state.bareParentFields = bareParentFields;

        // --- Compute missing required fields ---
        await this._computeMissingRequired(paths, rootRequired, rootFields, relRequired);
    }

    /**
     * Determine which required fields are missing from the current selection.
     * Only alerts for fields that are required AND have NO default value set (neither in code nor custom config).
     * Fields with code or custom defaults won't trigger warnings/alerts because Odoo automatically populates them.
     */
    async _computeMissingRequired(paths, rootRequired, rootFields, relRequired) {
        const missing = [];
        const pathSet = new Set(paths);

        // 1. Root-level missing required without defaults
        for (const [name, info] of rootRequired.entries()) {
            const rootDef = rootFields[name] || info;
            if (!this._isFieldAllowed(rootDef, "")) continue;

            // Skip if field has a default in code OR a custom default in field_configs
            const conf = this.fieldConfigs[name] || {};
            const hasCustomDefault = conf.default_value !== undefined && conf.default_value !== null && conf.default_value !== "";
            if (info.has_code_default || hasCustomDefault) {
                continue;
            }

            // A root field counts as present if it exists directly or if it has sub-paths (e.g. partner_id.name)
            const isPresent = pathSet.has(name) || paths.some((p) => p.startsWith(`${name}.`));
            if (!isPresent) {
                const isOne2Many = info.type === "one2many";
                missing.push({
                    path: name,
                    label: info.string,
                    sectionKey: "__general__",
                    sectionTitle: _t("Standard Fields"),
                    type: info.type,
                    isRelational: !!info.relation,
                    needsChildren: isOne2Many,
                });
            }
        }

        // 2. Relational child-level missing required without defaults
        //    Only check if the user has already started selecting children for that relation
        for (const [rootName, childRequired] of relRequired.entries()) {
            const hasAnyChild = paths.some((p) => p.startsWith(`${rootName}.`));
            if (!hasAnyChild) continue;

            const rootDef = rootFields[rootName] || {};
            const sectionTitle = rootDef.string || rootName;

            for (const [childName, childInfo] of childRequired.entries()) {
                // Never flag reverse parent links (e.g. order_id) or disallowed fields as missing required
                if (!this._isFieldAllowed(childInfo, rootName)) continue;

                const fullPath = `${rootName}.${childName}`;
                // Skip if child field has a default in code OR a custom default in field_configs
                const conf = this.fieldConfigs[fullPath] || {};
                const hasCustomDefault = conf.default_value !== undefined && conf.default_value !== null && conf.default_value !== "";
                if (childInfo.has_code_default || hasCustomDefault) {
                    continue;
                }

                if (!pathSet.has(fullPath)) {
                    const isOne2Many = childInfo.type === "one2many";
                    missing.push({
                        path: fullPath,
                        label: childInfo.string,
                        sectionKey: rootName,
                        sectionTitle,
                        type: childInfo.type,
                        isRelational: !!childInfo.relation,
                        needsChildren: isOne2Many,
                    });
                }
            }
        }

        this.state.missingRequired = missing;
    }

    get hasSafeMissingRequired() {
        return this.state.missingRequired.some((item) => !item.needsChildren);
    }

    /**
     * Add all missing required fields in one click (skips fields needing child selection).
     */
    async addAllRequired() {
        if (this.props.readonly || !this.state.missingRequired.length) return;
        try {
            let currentPaths = [...this.paths];
            const safeToAdd = this.state.missingRequired.filter((item) => !item.needsChildren);
            if (!safeToAdd.length) return;
            for (const item of safeToAdd) {
                if (!currentPaths.includes(item.path)) {
                    // If adding a sub-path, remove the naked parent
                    if (item.path.includes(".")) {
                        const parent = item.path.split(".")[0];
                        currentPaths = currentPaths.filter((p) => p !== parent);
                    }
                    currentPaths.push(item.path);
                }
            }
            await this.props.record.update({ [this.props.name]: currentPaths });
            await this.loadDescriptions();
        } catch (err) {
            console.error("[cyllo_digitization] Failed to add all required fields:", err);
        }
    }

    /**
     * Add a single missing required field, or open selector if children are needed.
     */
    async addRequiredField(target, ev) {
        if (this.props.readonly) return;
        try {
            let item = target;
            if (typeof target === "string") {
                item = this.state.missingRequired.find((m) => m.path === target) || { path: target };
            }
            if (item.needsChildren) {
                this.openFieldSelector(ev, item.path);
                return;
            }
            const path = item.path;
            let currentPaths = [...this.paths];
            if (path.includes(".")) {
                const parent = path.split(".")[0];
                currentPaths = currentPaths.filter((p) => p !== parent);
            }
            if (!currentPaths.includes(path)) {
                currentPaths.push(path);
                await this.props.record.update({ [this.props.name]: currentPaths });
                await this.loadDescriptions();
            }
        } catch (err) {
            console.error("[cyllo_digitization] Failed to add required field:", target, err);
        }
    }

    get isDebugMode() {
        if (this.props.showDebugNames !== undefined) {
            return Boolean(this.props.showDebugNames);
        }
        return Boolean(this.env.debug);
    }

    /**
     * Determines whether a field should be selectable by the user for digitization.
     * Purely dynamic, metadata-driven rules based on Odoo field definitions (zero hardcoding):
     *  - Non-binary fields only (cannot extract documents into raw binary)
     *  - Must be writable: excludes readonly non-required fields (computed totals, audit logs, status fields)
     *  - Must be database-persisted: excludes non-stored fields without a database column (e.g. product_template_id on lines)
     *  - Excludes reverse parent links in One2many (child Many2one pointing back to parent model)
     *  - Excludes line-level related shortcut fields that simply duplicate parent header fields
     *  - Excludes technical framework namespace models (ir.*, mail.*, bus.*, rating.*)
     */
    _isFieldAllowed(fieldDef, currentPath = "") {
        if (!fieldDef) return false;

        // 1. Binary fields cannot be extracted from document text
        if (fieldDef.type === "binary") return false;

        // 2. Readonly non-required fields cannot be written to by users or digitization
        // (Dynamically filters out id, create_date, write_date, amount_total, price_subtotal, qty_delivered, etc.)
        if (fieldDef.readonly && !fieldDef.required) return false;

        // 3. Non-stored fields (store === false) have no database column
        // (Dynamically filters out computed helpers like product_template_id on order lines)
        if (fieldDef.store === false && fieldDef.type !== "one2many" && fieldDef.type !== "many2many") {
            return false;
        }

        const isDrilled = Boolean(currentPath && String(currentPath).replace(/\.?\*$/, "").length > 0);

        // 4. Reverse parent link in One2many lines (child Many2one pointing back to parent model)
        // Handled automatically by Odoo via relational commands; user should never select it.
        if (isDrilled && fieldDef.type === "many2one" && fieldDef.relation === this.resModel) {
            return false;
        }

        // 5. Related shortcut fields on line items that simply mirror parent header values
        // (Dynamically filters out line.order_partner_id, line.company_id, line.state, line.salesman_id, etc.)
        if (isDrilled && fieldDef.related && fieldDef.related.length > 0) {
            return false;
        }

        // 6. Technical framework mixin relations (mail chatter, activities, system attachments, ratings)
        if (fieldDef.relation) {
            const rel = fieldDef.relation;
            if (rel.startsWith("ir.") || rel.startsWith("mail.") || rel.startsWith("bus.") || rel.startsWith("rating.")) {
                return false;
            }
        }

        return true;
    }

    openFieldSelectorForSection(ev, section) {
        if (!this.resModel || this.props.readonly) {
            return;
        }
        const initialPath = section.key === "__general__" ? "" : (section.technicalName || section.key || "");
        this.openFieldSelector(ev, initialPath);
    }

    openFieldSelector(ev, initialPath = "") {
        if (!this.resModel || this.props.readonly) {
            return;
        }
        let path = initialPath ? String(initialPath).trim() : "";
        if (path && !path.endsWith(".*") && !path.endsWith("*")) {
            path = `${path}.*`;
        }
        const isDebugMode = this.isDebugMode;
        const showDebugInput = this.props.showDebugInput !== undefined ? this.props.showDebugInput : false;
        this.popover.open(ev.currentTarget, {
            resModel: this.resModel,
            path: path || undefined,
            followRelations: true,
            showSearchInput: true,
            isDebugMode: isDebugMode,
            showDebugInput: showDebugInput,
            filter: (fieldDef, currentPath) => this._isFieldAllowed(fieldDef, currentPath || initialPath || ""),
            update: (p) => this.onFieldSelected(p),
        });
    }

    async onFieldSelected(path) {
        if (!path || path.endsWith("*")) return;
        try {
            let currentPaths = [...this.paths];
            if (path.includes(".")) {
                const parentPrefix = path.split(".")[0];
                currentPaths = currentPaths.filter((p) => p !== parentPrefix);
            } else {
                // If path is a naked parent and subfields already exist in currentPaths, don't re-add bare parent
                const hasChildren = currentPaths.some((p) => p.startsWith(`${path}.`));
                if (hasChildren) return;
            }
            if (!currentPaths.includes(path)) {
                currentPaths.push(path);
                await this.props.record.update({ [this.props.name]: currentPaths });
                await this.loadDescriptions();
            }
        } catch (err) {
            console.error("[cyllo_digitization] Failed to select field:", path, err);
        }
    }

    async removePath(pathToRemove) {
        if (this.props.readonly) return;
        try {
            const newPaths = this.paths.filter((p) => p !== pathToRemove);
            const configs = { ...this.fieldConfigs };
            if (configs[pathToRemove]) {
                delete configs[pathToRemove];
                await this.props.record.update({ [this.props.name]: newPaths, field_configs: configs });
            } else {
                await this.props.record.update({ [this.props.name]: newPaths });
            }
            await this.loadDescriptions();
        } catch (err) {
            console.error("[cyllo_digitization] Failed to remove path:", pathToRemove, err);
        }
    }

    async removeGroup(groupKey) {
        if (this.props.readonly) return;
        try {
            let newPaths;
            if (groupKey === "__general__") {
                newPaths = this.paths.filter((p) => p.includes("."));
            } else {
                newPaths = this.paths.filter((p) => !p.startsWith(`${groupKey}.`) && p !== groupKey);
            }
            const removed = this.paths.filter((p) => !newPaths.includes(p));
            const configs = { ...this.fieldConfigs };
            let configsChanged = false;
            for (const p of removed) {
                if (configs[p]) {
                    delete configs[p];
                    configsChanged = true;
                }
            }
            if (configsChanged) {
                await this.props.record.update({ [this.props.name]: newPaths, field_configs: configs });
            } else {
                await this.props.record.update({ [this.props.name]: newPaths });
            }
            await this.loadDescriptions();
        } catch (err) {
            console.error("[cyllo_digitization] Failed to remove group:", groupKey, err);
        }
    }

    async clearAll() {
        if (this.props.readonly) return;
        try {
            await this.props.record.update({ [this.props.name]: [], field_configs: {} });
            await this.loadDescriptions();
        } catch (err) {
            console.error("[cyllo_digitization] Failed to clear all fields:", err);
        }
    }

    async onPillClick(item, section) {
        try {
            if (this.props.record.isDirty) {
                await this.props.record.save();
            }
            if (!this.props.record.resId) {
                await this.props.record.save();
            }
            const resId = this.props.record.resId;
            if (!resId) {
                console.warn("[cyllo_digitization] Cannot configure field: record has no resId.");
                return;
            }

            const action = await this.orm.call(
                "cyllo.digitize",
                "action_open_field_config",
                [[resId], item.fullPath, Boolean(this.props.readonly)]
            );
            if (action) {
                await this.actionService.doAction(action, {
                    onClose: async () => {
                        await this.props.record.load();
                        await this.loadDescriptions();
                    },
                });
            }
        } catch (err) {
            console.error("[cyllo_digitization] Error opening field configuration for:", item.fullPath, err);
        }
    }
}

export const modelFieldMultiSelector = {
    component: ModelFieldMultiSelector,
    supportedTypes: ["json", "text", "char"],
    extractProps: ({ options }) => ({
        modelField: options.model_field || "model_name",
        showDebugNames: options.show_debug_names !== undefined ? Boolean(options.show_debug_names) : undefined,
        showDebugInput: options.show_debug_input !== undefined ? Boolean(options.show_debug_input) : false,
    }),
};

registry.category("fields").add("model_field_multi_selector", modelFieldMultiSelector);
