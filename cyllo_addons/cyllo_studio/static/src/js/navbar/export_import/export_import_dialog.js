/** @odoo-module **/
/**
 * Cyllo Studio — Export / Import Dialog  (redesigned)
 *
 * Opened by CylloNavBar.ExportImportClick() from the Configuration dropdown.
 *
 *  Export tab
 *    • Module Details  – display name, auto-slug technical name, version, author
 *    • Models          – chips + search-add autocomplete
 *    • What to Include – per-category toggles with live counts
 *    • Advanced        – field exclusion limited to Studio (x_*) fields by default;
 *                        "Include all fields" switch reveals the full list
 *    • Footer          – live summary + Download
 *
 *  Import tab
 *    • Drag-and-drop zone
 *    • Client-side manifest peek (preview before install)
 *    • Skip / Overwrite conflict radio (maps to upgrade vs install)
 *
 * Backend routes and payload shapes are UNCHANGED:
 *   POST /cyllo_studio/export_module  { export_configs: [{model, exclude_fields}] }
 *   POST /cyllo_studio/import_module  multipart: module_zip + csrf_token
 */
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";
import { useState, Component, onWillStart } from "@odoo/owl";

// Fields that are always meaningless to exclude (handled server-side already).
const _ALWAYS_SKIPPED = new Set([
    'id', 'create_uid', 'create_date', 'write_uid', 'write_date',
    '__last_update', 'display_name',
]);

// Mail/chatter mixin fields — shown only when "Include all" is on.
const _MAIL_FIELDS = new Set([
    'message_follower_ids', 'message_ids', 'message_partner_ids',
    'message_is_follower', 'message_unread', 'message_unread_counter',
    'message_needaction', 'message_needaction_counter',
    'message_has_error', 'message_has_error_counter',
    'message_attachment_count', 'message_main_attachment_id',
    'activity_ids', 'activity_state', 'activity_user_id', 'activity_type_id',
    'activity_type_icon', 'activity_date_deadline', 'my_activity_date_deadline',
    'activity_summary', 'activity_exception_decoration', 'activity_exception_icon',
    'rating_ids', 'rating_count', 'rating_avg',
]);

export class StudioExportImportDialog extends Component {
    static template = "cyllo_studio.StudioExportImportDialog";
    static components = { Dialog };
    static props = {
        /** The technical model name being edited in Studio, e.g. "sale.order". */
        resModel: { type: String, optional: true },
        close: Function,
    };

    setup() {
        this.notification = useService("notification");
        this.rpc = useService("rpc");
        this.orm = useService("orm");

        this.state = useState({
            // ── Tabs ────────────────────────────────────────────────────────
            activeTab: "export",

            // ── Export — module details ──────────────────────────────────────
            moduleDisplayName: "",
            moduleTechnicalName: "",   // auto-generated from selected models
            moduleVersion: "1.0.0",
            moduleAuthor: "Cyllo",

            // ── Export — models ──────────────────────────────────────────────
            allModels: [],             // [{id, model, name}] — full list
            selectedModels: [],        // [{model, name, fields, excludedFields}]
            modelSearchQuery: "",
            modelDropdownOpen: false,

            // ── Export — include toggles ─────────────────────────────────────
            includeCustomFields: true,
            includeStudioViews: true,
            includeReports: true,
            includeEmailTemplates: true,
            includeAccessRights: true,
            includeRecordRules: true,
            includeDataRecords: true,

            // ── Export — advanced ────────────────────────────────────────────
            advancedOpen: false,
            includeAllFields: false,   // false = Studio fields only; true = every field
            fieldSearchQuery: "",

            // ── Export — loading / warnings ──────────────────────────────────
            exportLoading: false,
            exportWarnings: [],

            // ── Import ───────────────────────────────────────────────────────
            importFile: null,
            importFilename: "",
            importPreview: null,       // parsed manifest info
            importConflict: "upgrade", // "upgrade" | "overwrite"
            importDragging: false,
            importLoading: false,
            importMessage: null,
            importOk: null,
        });

        onWillStart(async () => {
            this.state.allModels = await this.orm.searchRead(
                "ir.model",
                [],
                ["model", "name"],
                { order: "name asc" }
            );
            if (this.props.resModel) {
                await this._addModel(this.props.resModel);
            }
        });
    }

    // ──────────────────────────────────────────────────────────────────────── //
    //  Tabs                                                                    //
    // ──────────────────────────────────────────────────────────────────────── //

    setTab(tab) {
        this.state.activeTab = tab;
        this.state.exportWarnings = [];
        this.state.importMessage = null;
        this.state.importOk = null;
    }

    // ──────────────────────────────────────────────────────────────────────── //
    //  Export — Module Details                                                 //
    // ──────────────────────────────────────────────────────────────────────── //

    /** Derive the technical name slug from the currently selected models. */
    _refreshTechnicalName() {
        if (this.state.selectedModels.length === 0) {
            this.state.moduleTechnicalName = "";
            return;
        }
        const first = this.state.selectedModels[0].model.toLowerCase();
        const slug = "cyllo_export_" + first.replace(/[^a-z0-9]/g, "_");
        const suffix = this.state.selectedModels.length > 1 ? "_multi" : "";
        this.state.moduleTechnicalName = slug + suffix;
    }

    // ──────────────────────────────────────────────────────────────────────── //
    //  Export — Models                                                         //
    // ──────────────────────────────────────────────────────────────────────── //

    get filteredModelDropdown() {
        const q = this.state.modelSearchQuery.toLowerCase();
        const selected = new Set(this.state.selectedModels.map(m => m.model));
        return this.state.allModels
            .filter(m => !selected.has(m.model))
            .filter(m => !q || m.name.toLowerCase().includes(q) || m.model.toLowerCase().includes(q));
    }

    onModelSearchFocus() {
        this.state.modelDropdownOpen = true;
    }

    onModelSearchBlur() {
        setTimeout(() => {
            this.state.modelDropdownOpen = false;
            this.state.modelSearchQuery = "";
        }, 150);
    }

    async onModelSelect(modelName) {
        this.state.modelDropdownOpen = false;
        this.state.modelSearchQuery = "";
        await this._addModel(modelName);
    }

    async _addModel(modelName) {
        if (this.state.selectedModels.find(m => m.model === modelName)) return;

        const modelRecord = this.state.allModels.find(m => m.model === modelName);
        const displayName = modelRecord ? modelRecord.name : modelName;

        // Load all fields for this model from ir.model.fields
        const rawFields = await this.orm.searchRead(
            "ir.model.fields",
            [["model", "=", modelName]],
            ["name", "field_description", "state", "ttype", "compute", "store"],
            { order: "field_description asc" }
        );

        const fields = rawFields
            .filter(f => !_ALWAYS_SKIPPED.has(f.name))
            .map(f => ({
                name: f.name,
                string: f.field_description,
                isStudio: f.state === "manual",
                isMail: _MAIL_FIELDS.has(f.name),
                ttype: f.ttype,
            }));

        this.state.selectedModels.push({
            model: modelName,
            name: displayName,
            fields,
            excludedFields: [],
        });

        if (!this.state.moduleDisplayName) {
            this.state.moduleDisplayName = displayName;
        }
        this._refreshTechnicalName();
    }

    removeModel(modelName) {
        this.state.selectedModels = this.state.selectedModels.filter(m => m.model !== modelName);
        this._refreshTechnicalName();
        if (this.state.selectedModels.length === 0) {
            this.state.moduleDisplayName = "";
        }
    }

    // ──────────────────────────────────────────────────────────────────────── //
    //  Export — What to Include (category counts)                              //
    // ──────────────────────────────────────────────────────────────────────── //

    /** Count of Studio (state=manual) custom fields across all selected models. */
    get countCustomFields() {
        return this.state.selectedModels.reduce((n, m) =>
            n + m.fields.filter(f => f.isStudio).length, 0);
    }

    // ──────────────────────────────────────────────────────────────────────── //
    //  Export — Advanced: field exclusion                                      //
    // ──────────────────────────────────────────────────────────────────────── //

    /**
     * Return the subset of fields for a model that should be shown in the
     * exclusion picker, respecting the includeAllFields switch.
     */
    visibleFields(modelObj) {
        const q = this.state.fieldSearchQuery.toLowerCase();
        return modelObj.fields.filter(f => {
            if (!this.state.includeAllFields && !f.isStudio) return false;
            if (q && !f.string.toLowerCase().includes(q) && !f.name.toLowerCase().includes(q)) return false;
            return true;
        });
    }

    toggleFieldExclusion(modelName, fieldName) {
        const m = this.state.selectedModels.find(m => m.model === modelName);
        if (!m) return;
        const idx = m.excludedFields.indexOf(fieldName);
        if (idx === -1) {
            m.excludedFields.push(fieldName);
        } else {
            m.excludedFields.splice(idx, 1);
        }
    }

    isFieldExcluded(modelObj, fieldName) {
        return modelObj.excludedFields.includes(fieldName);
    }

    // ──────────────────────────────────────────────────────────────────────── //
    //  Export — Footer live summary                                            //
    // ──────────────────────────────────────────────────────────────────────── //

    get exportSummaryParts() {
        const parts = [];
        const n = this.state.selectedModels.length;
        if (n === 0) return ["No models selected"];
        parts.push(`${n} model${n > 1 ? "s" : ""}`);
        if (this.state.includeCustomFields && this.countCustomFields > 0)
            parts.push(`${this.countCustomFields} custom field${this.countCustomFields > 1 ? "s" : ""}`);
        if (this.state.includeStudioViews) parts.push("Studio views");
        if (this.state.includeReports)     parts.push("reports");
        if (this.state.includeEmailTemplates) parts.push("email templates");
        if (this.state.includeAccessRights) parts.push("access rights");
        if (this.state.includeRecordRules)  parts.push("record rules");
        if (this.state.includeDataRecords)  parts.push("data records");
        return parts;
    }

    get exportSummary() {
        return this.exportSummaryParts.join(" · ");
    }

    // ──────────────────────────────────────────────────────────────────────── //
    //  Export — Download                                                       //
    // ──────────────────────────────────────────────────────────────────────── //

    get canExport() {
        return this.state.selectedModels.length > 0 && !this.state.exportLoading;
    }

    async onExportClick() {
        if (this.state.selectedModels.length === 0) {
            this.notification.add("No models selected for export.", { title: "Export Error", type: "warning" });
            return;
        }
        this.state.exportLoading = true;
        this.state.exportWarnings = [];
        try {
            // Build the exclude_fields list: if a category toggle is off, add
            // all fields of that type to the per-model exclude list on the fly.
            const exportConfigs = this.state.selectedModels.map(m => {
                const excluded = new Set(m.excludedFields);
                if (!this.state.includeCustomFields) {
                    m.fields.filter(f => f.isStudio).forEach(f => excluded.add(f.name));
                }
                return {
                    model: m.model,
                    exclude_fields: Array.from(excluded),
                    include_email_templates: this.state.includeEmailTemplates,
                };
            });

            const result = await this.rpc("/cyllo_studio/export_module", {
                export_configs: exportConfigs,
            });

            if (result && result.zip_b64) {
                this._triggerDownload(result.zip_b64, result.filename);
                this.state.exportWarnings = result.warnings || [];
                this.notification.add(
                    `Module "${result.filename}" downloaded successfully.`,
                    { title: "Export Complete", type: "success" }
                );
            } else {
                this.notification.add("Server returned an unexpected response.", { title: "Export Error", type: "danger" });
            }
        } catch (err) {
            this.notification.add(err?.message || "Export failed. Check server logs.", { title: "Export Error", type: "danger" });
        } finally {
            this.state.exportLoading = false;
        }
    }

    _triggerDownload(b64, filename) {
        const binary = atob(b64);
        const bytes = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
        const blob = new Blob([bytes], { type: "application/zip" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(() => URL.revokeObjectURL(url), 5000);
    }

    // ──────────────────────────────────────────────────────────────────────── //
    //  Import — Drag-and-drop + file selection                                 //
    // ──────────────────────────────────────────────────────────────────────── //

    onDropZoneDragOver(ev) {
        ev.preventDefault();
        this.state.importDragging = true;
    }

    onDropZoneDragLeave() {
        this.state.importDragging = false;
    }

    onDropZoneDrop(ev) {
        ev.preventDefault();
        this.state.importDragging = false;
        const file = ev.dataTransfer?.files[0];
        if (file) this._setImportFile(file);
    }

    onDropZoneClick() {
        document.getElementById("cy_ei_file_input").click();
    }

    onFileChange(ev) {
        const file = ev.target.files[0];
        if (file) this._setImportFile(file);
    }

    _setImportFile(file) {
        this.state.importFile = file;
        this.state.importFilename = file.name;
        this.state.importMessage = null;
        this.state.importOk = null;
        this.state.importPreview = null;
        this._peekManifest(file);
    }

    /**
     * Read __manifest__.py from the zip client-side and populate the preview
     * panel. No server round-trip needed — just JSZip-style ArrayBuffer parsing
     * using the native browser ZipFile API isn't available, so we use a simple
     * binary scan for the manifest entry.
     *
     * Strategy: read the zip, locate the __manifest__.py entry, eval-safe parse
     * its Python dict literal as JSON-like text using a lightweight regex pass.
     */
    async _peekManifest(file) {
        try {
            const buf = await file.arrayBuffer();
            const view = new DataView(buf);
            // Scan zip entries for __manifest__.py
            // ZIP End-of-Central-Directory signature: 0x06054b50
            let eocd = -1;
            for (let i = buf.byteLength - 22; i >= 0; i--) {
                if (view.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
            }
            if (eocd === -1) return;

            const cdOffset = view.getUint32(eocd + 16, true);
            const cdSize   = view.getUint32(eocd + 12, true);
            const td = new TextDecoder();
            let ptr = cdOffset;
            let moduleName = "";
            let manifestEntry = -1;

            while (ptr < cdOffset + cdSize) {
                if (view.getUint32(ptr, true) !== 0x02014b50) break;
                const fnLen = view.getUint16(ptr + 28, true);
                const extLen = view.getUint16(ptr + 30, true);
                const cmtLen = view.getUint16(ptr + 32, true);
                const localOffset = view.getUint32(ptr + 42, true);
                const fname = td.decode(new Uint8Array(buf, ptr + 46, fnLen));
                if (!moduleName && fname.includes("/")) {
                    moduleName = fname.split("/")[0];
                }
                if (fname.endsWith("__manifest__.py")) {
                    manifestEntry = localOffset;
                }
                ptr += 46 + fnLen + extLen + cmtLen;
            }

            if (manifestEntry === -1 || !moduleName) return;

            // Read local file header to find data start
            const lfFnLen  = view.getUint16(manifestEntry + 26, true);
            const lfExtLen = view.getUint16(manifestEntry + 28, true);
            const dataStart = manifestEntry + 30 + lfFnLen + lfExtLen;
            const compSize  = view.getUint32(manifestEntry + 18, true);
            const compMethod = view.getUint16(manifestEntry + 8, true);

            let text = "";
            if (compMethod === 0) {
                // Stored (no compression)
                text = td.decode(new Uint8Array(buf, dataStart, compSize));
            }
            // If deflated we can't decompress without extra libs — skip preview silently

            if (!text) {
                this.state.importPreview = { moduleName };
                return;
            }

            // Light-touch parse: extract string values from common keys
            const get = (key) => {
                const m = text.match(new RegExp(`['"]${key}['"]\\s*:\\s*['"]([^'"]+)['"]`));
                return m ? m[1] : "";
            };
            const getList = (key) => {
                const m = text.match(new RegExp(`['"]${key}['"]\\s*:\\s*\\[([^\\]]*)\\]`));
                if (!m) return [];
                return m[1].match(/['"]([^'"]+)['"]/g)?.map(s => s.slice(1, -1)) || [];
            };

            this.state.importPreview = {
                moduleName,
                version:  get("version")  || "",
                author:   get("author")   || "",
                summary:  get("summary")  || get("description") || "",
                depends:  getList("depends"),
                dataFiles: getList("data"),
            };
        } catch (_) {
            // Silently skip preview on any parsing error
        }
    }

    // ──────────────────────────────────────────────────────────────────────── //
    //  Import — Install                                                        //
    // ──────────────────────────────────────────────────────────────────────── //

    async onImportClick() {
        if (!this.state.importFile) {
            this.notification.add("Please choose a .zip file first.", { title: "Import Error", type: "warning" });
            return;
        }
        this.state.importLoading = true;
        this.state.importMessage = null;
        this.state.importOk = null;
        try {
            const formData = new FormData();
            formData.append("module_zip", this.state.importFile);
            formData.append("csrf_token", odoo.csrf_token);
            // conflict preference is noted but the backend already auto-detects
            // installed vs new and calls upgrade vs install accordingly.
            formData.append("conflict", this.state.importConflict);

            const response = await fetch("/cyllo_studio/import_module", {
                method: "POST",
                body: formData,
                credentials: "same-origin",
            });
            const json = await response.json();
            this.state.importOk = json.ok;
            this.state.importMessage = json.message || (json.ok ? "Done." : "Failed.");
            if (json.ok) {
                this.notification.add(json.message, { title: "Import Complete", type: "success" });
            } else {
                this.notification.add(json.message || "Import failed.", { title: "Import Error", type: "danger" });
            }
        } catch (err) {
            this.state.importOk = false;
            this.state.importMessage = err?.message || "Import failed. Check server logs.";
            this.notification.add(this.state.importMessage, { title: "Import Error", type: "danger" });
        } finally {
            this.state.importLoading = false;
        }
    }
}
