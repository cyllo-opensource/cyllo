/** @odoo-module **/
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { Dialog } from "@web/core/dialog/dialog";
import { Wysiwyg } from "@web_editor/js/wysiwyg/wysiwyg";
import { OdooEditor } from "@web_editor/js/editor/odoo-editor/src/OdooEditor";
import { closestElement, parseHTML } from "@web_editor/js/editor/odoo-editor/src/utils/utils";
import { QWebPlugin } from "@web_editor/js/backend/QWebPlugin";
import { usePopover } from "@web/core/popover/popover_hook";
import { ModelSelector } from "@web/core/model_selector/model_selector";
import { DynamicPlaceholderPopover } from "@web/views/fields/dynamic_placeholder_popover";
import { _t } from "@web/core/l10n/translation";
import { EMAIL_BLOCKS, EMAIL_BLOCK_CATEGORIES, EMAIL_STARTER_DESIGNS, EMAIL_THEMES } from "@cyllo_studio/js/custom_email_template/email_blocks";

const { Component, useState, onWillStart, onWillDestroy } = owl;
const PREHEADER_ATTRIBUTE = "data-cy-preheader";
const CYLLO_ACCENT = "#9ea600";
const LEGACY_ODOO_ACCENTS = new Set(["#875a7b", "#714b67", "rgb(135, 90, 123)", "rgb(113, 75, 103)"]);

class EmailTemplateTestDialog extends Component {
    static template = "cyllo_studio.EmailTemplateTestDialog";
    static components = { Dialog };
    static props = {
        close: Function,
        subject: String,
        bodyHtml: String,
        emailFrom: { type: [String, Boolean], optional: true },
        replyTo: { type: [String, Boolean], optional: true },
        model: { type: [String, Boolean], optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.user = useService("user");
        this.notification = useService("notification");
        this.state = useState({ emailTo: "", sending: false });
        onWillStart(async () => {
            const [user] = await this.orm.read("res.users", [this.user.userId], ["email"]);
            this.state.emailTo = user?.email || "";
        });
    }

    async sendTest() {
        if (!this.state.emailTo.trim()) {
            this.notification.add("Enter at least one recipient email address.", { type: "warning" });
            return;
        }
        this.state.sending = true;
        try {
            const [testId] = await this.orm.create("cyllo.studio.email.template.test", [{
                email_to: this.state.emailTo,
                subject: this.props.subject,
                body_html: this.props.bodyHtml,
                email_from: this.props.emailFrom || false,
                reply_to: this.props.replyTo || false,
                model: this.props.model || false,
            }]);
            const result = await this.orm.call(
                "cyllo.studio.email.template.test", "action_send_test", [[testId]]
            );
            const sent = result.sent || [];
            const failed = result.failed || [];
            for (const address of sent) {
                this.notification.add(`Test email sent to ${address}.`, { type: "success" });
            }
            for (const failure of failed) {
                this.notification.add(`Test email could not be sent to ${failure.email}: ${failure.reason}`, {
                    type: "danger", sticky: true,
                });
            }
            this.props.close();
        } catch (error) {
            this.notification.add(error?.data?.message || error?.message || "Could not send the test email.", {
                type: "danger", sticky: true,
            });
        } finally {
            this.state.sending = false;
        }
    }
}

// The table controls can retain a cell reference after editor mutations remove
// that cell. Guard the native delete handlers against that stale reference.
patch(OdooEditor.prototype, {
    _onTableDeleteColumnClick() {
        let row = this._columnUiTarget && closestElement(this._columnUiTarget, "tr");
        if (!row || !this.editable.contains(this._columnUiTarget)) {
            const currentCell = closestElement(this.document.getSelection()?.anchorNode, "td");
            if (currentCell && this.editable.contains(currentCell)) {
                this._columnUiTarget = currentCell;
                row = closestElement(currentCell, "tr");
            }
        }
        if (!row) {
            this._toggleTableUi(false, false);
            return;
        }
        return super._onTableDeleteColumnClick(...arguments);
    },
    _onTableDeleteRowClick() {
        let row = this._rowUiTarget && closestElement(this._rowUiTarget, "tr");
        if (!row || !this.editable.contains(this._rowUiTarget)) {
            const currentRow = closestElement(this.document.getSelection()?.anchorNode, "tr");
            if (currentRow && this.editable.contains(currentRow)) {
                this._rowUiTarget = currentRow;
                row = currentRow;
            }
        }
        if (!row) {
            this._toggleTableUi(false, false);
            return;
        }
        return super._onTableDeleteRowClick(...arguments);
    },
});

export class EditEmailTemplate extends Component {
    static components = { Wysiwyg, Dialog, ModelSelector };
    setup() {
        this.orm = useService("orm");
        this.rpc = useService("rpc");
        this.action = useService("action");
        this.dialog = useService("dialog");
        this.router = useService("router");
        this.notification = useService("notification");
        this.blocks = EMAIL_BLOCKS;
        this.blockCategories = EMAIL_BLOCK_CATEGORIES;
        this.starterDesigns = EMAIL_STARTER_DESIGNS;
        this.themes = EMAIL_THEMES;
        this.root = null;
        this.editable = null;
        this.selectedEl = null;
        this.draggedBlock = null;
        this.dropIndicator = null;
        this.buttonColorObserver = null;
        this.brandedButtons = new WeakSet();
        this.cachedWysiwygOptions = null;
        this.fieldRangePosition = null;
        this.fieldPopover = usePopover(DynamicPlaceholderPopover, {
            position: "bottom-start",
            onClose: () => this.onFieldPopoverClose(),
        });

        const actionParams = this.props.action.params;
        const searchModel = this.env.searchModel;
        const hashParams = new URLSearchParams(window.location.hash.replace(/^#/, ""));
        this.templateId = Number(actionParams.template_id || actionParams.active_id || hashParams.get("active_id")) || false;
        this.state = useState({
            template: null,
            canUndo: false,
            canRedo: false,
            tab: "blocks",
            device: "desktop",
            selected: false,
            isLink: false,
            linkHref: "",
            canRemove: false,
            showTemplatePicker: !this.templateId,
            pickerTab: "starters",
            mailingTemplates: [],
            style: {},
            modelLabel: "",
            templateData: {
                name: "", subject: "", preview: "", body_html: "",
                email_from: "", email_to: "", email_cc: "", reply_to: "",
                model_id: actionParams.res_model_id || searchModel?.context?.default_model_id || false,
                model: "",
            },
        });
        // onWillDestroy(() => this.buttonColorObserver?.disconnect());
        onWillDestroy(() => {
            this.buttonColorObserver?.disconnect();
            this.removeFieldAnchor();
        });
        onWillStart(async () => {
            if (this.templateId) {
                const [templateRecord] = await this.orm.read("mail.template", [this.templateId],
                    ["name", "subject", "model_id", "model", "body_html", "email_from", "email_to", "email_cc", "reply_to"]);
                if (templateRecord) {
                    this.state.template = { id: templateRecord.id, name: templateRecord.name };
                    Object.assign(this.state.templateData, {
                        name: templateRecord.name || "", subject: templateRecord.subject || "", body_html: templateRecord.body_html || "",
                        email_from: templateRecord.email_from || "", email_to: templateRecord.email_to || "",
                        email_cc: templateRecord.email_cc || "", reply_to: templateRecord.reply_to || "",
                        model_id: templateRecord.model_id ? templateRecord.model_id[0] : false,
                        model: templateRecord.model || "",
                    });
                    this.state.modelLabel = templateRecord.model_id ? templateRecord.model_id[1] : "";
                }
            } else if (this.state.showTemplatePicker) {
                try {
                    this.state.mailingTemplates = await this.orm.searchRead("mailing.mailing", [["favorite", "=", true]],
                        ["subject", "preview", "body_arch", "email_from", "favorite_date"],
                        { order: "favorite_date desc", limit: 100 });
                } catch (error) {
                    console.warn("Could not load saved Email Marketing templates", error);
                }
            }
            if (!this.state.template && this.state.templateData.model_id) {
                await this.loadModelInfo(this.state.templateData.model_id);
            }
        });
    }

    // ---------- model / dynamic fields ----------
    get canChangeModel() {
        // Same rule as Odoo's form: the target model is chosen when the template is
        // created. Once saved, it is shown read-only so inserted fields stay valid.
        return !this.state.template;
    }

    async loadModelInfo(modelId) {
        const [modelRecord] = await this.orm.read("ir.model", [modelId], ["model", "name"]);
        Object.assign(this.state.templateData, { model_id: modelRecord ? modelRecord.id : false, model: modelRecord?.model || "" });
        this.state.modelLabel = modelRecord?.name || "";
    }

    async onModelSelected({ label, technical }) {
        const [modelRecord] = await this.orm.searchRead("ir.model", [["model", "=", technical]], ["id", "name"], { limit: 1 });
        if (!modelRecord) {
            this.notification.add(_t("Model %s is not available.", technical), { type: "danger" });
            return;
        }
        const hadFields = Boolean(this.root?.querySelector("t[t-out]"));
        Object.assign(this.state.templateData, { model_id: modelRecord.id, model: technical });
        this.state.modelLabel = label || modelRecord.name;
        if (hadFields) {
            this.notification.add(
                _t("Fields already inserted in the body were chosen for another model and may not exist on %s.", this.state.modelLabel),
                { type: "warning" }
            );
        }
    }

    /**
     * Powerbox entry: "/" -> Data -> Field ("Insert a field").
     * Mirrors web_editor's HtmlField "Dynamic Placeholder" flow in Odoo's own
     * email template form: field selector (with relation drill-down) ->
     * optional default value -> `<t t-out="object.<path> or '''default'''"/>`.
     */
    getCaretPosition() {
        const doc = this.editable.ownerDocument;
        const sel = doc.getSelection();
        const live = sel?.rangeCount && this.editable.contains(sel.anchorNode)
            ? sel.getRangeAt(0).cloneRange() : null;
        const range = live || this.lastRange?.cloneRange();
        if (!range) return null;
        this.fieldInsertRange = range.cloneRange();   // where the field will be inserted
        range.collapse(true);
        let rect = range.getClientRects()[0] || range.getBoundingClientRect();
        if (!rect || (!rect.top && !rect.left && !rect.height)) {
            // collapsed range in an empty node -> fall back to its container element
            const el = closestElement(range.startContainer);
            rect = el.getBoundingClientRect();
            return {top: rect.bottom, left: rect.left};
        }
        return {top: rect.bottom, left: rect.left};
    }

    openFieldSelector() {
    const model = this.state.templateData.model;
    if (!model) {
        this.notification.add(
            _t("You need to select a model (Applies to) before inserting a field."),
            { type: "danger" }
        );
        return;
    }
    const doc = this.editable.ownerDocument;
    const sel = doc.getSelection();
    let range = sel?.rangeCount && this.editable.contains(sel.anchorNode)
        ? sel.getRangeAt(0).cloneRange()
        : this.lastRange?.cloneRange();
    if (!range) return;
    this.fieldInsertRange = range.cloneRange();
    range.collapse(true);

    // caret rectangle (fallback: the containing element)
    let rect = range.getClientRects()[0];
    if (!rect || (!rect.width && !rect.height)) {
        rect = closestElement(range.startContainer).getBoundingClientRect();
    }

    // invisible anchor sitting exactly at the caret
    this.removeFieldAnchor();
    const anchor = document.createElement("div");
    Object.assign(anchor.style, {
        position: "fixed",
        left: `${rect.left}px`,
        top: `${rect.top}px`,
        width: "1px",
        height: `${Math.max(rect.height, 18)}px`,
        pointerEvents: "none",
        opacity: "0",
    });
    document.body.appendChild(anchor);
    this.fieldAnchor = anchor;

    setTimeout(() => {
        this.fieldPopover.open(anchor, {
            resModel: model,
            validate: (path, defaultValue) => this.onFieldSelected(path, defaultValue),
        });
    });
}

removeFieldAnchor() {
    this.fieldAnchor?.remove();
    this.fieldAnchor = null;
}

    onFieldSelected(path, defaultValue) {
        // The popover calls validate with an empty path when it is dismissed.
        if (!path || !this.wysiwyg?.odooEditor) return;
        const editor = this.wysiwyg.odooEditor;
        // Put the caret back in the editable before inserting the <t> node.
        this.wysiwyg.focus();
        if (this.fieldInsertRange) {
            const sel = editor.document.getSelection();
            sel.removeAllRanges();
            sel.addRange(this.fieldInsertRange);
        }
        let expression = `object.${path}`;
        if (defaultValue) {
            const escaped = defaultValue.replace(/\\/g, "\\\\").replace(/'/g, "\\'");
            expression += ` or '''${escaped}'''`;
        }
        const placeholder = editor.document.createElement("T");
        placeholder.setAttribute("t-out", expression);
        editor.execCommand("insert", placeholder);
        // Lets QWebPlugin mark it non-editable / inline, like Odoo does.
        editor.sanitize(placeholder);
        this.updateHistoryState();
    }

    onFieldPopoverClose() {
        this.removeFieldAnchor();
        this.wysiwyg?.focus();
    }

    positionFieldPopover(popper) {
        const position = this.fieldRangePosition;
        if (!position) return;
        const margin = 8;
        let top = position.top + 4;                      // just under the caret line
        let left = position.left - 14;
        if (top + popper.offsetHeight > window.innerHeight - margin) {
            // not enough room below -> open above the caret line
            top = Math.max(margin, position.top - popper.offsetHeight - 24);
        }
        left = Math.min(left, window.innerWidth - popper.offsetWidth - margin);
        popper.style.top = `${top}px`;
        popper.style.left = `${Math.max(margin, left)}px`;
    }

    get wysiwygOptions() {
        if (!this.cachedWysiwygOptions) {
            const body = this.state.templateData.body_html;
            const value = body.includes("cy-email") ? body : `<div class="cy-email" style="${EMAIL_THEMES[0].style}">${body}</div>`;
            this.cachedWysiwygOptions = {
                value,
                document,
                recordInfo: { context: {}, res_model: "mail.template", res_id: this.state.template?.id || false },
                dropImageAsAttachment: false,
                resizable: false,
                allowCommandImage: true,
                allowCommandLink: true,
                useResponsiveFontSizes: false,
                controlHistoryFromDocument: true,
                editorPlugins: [QWebPlugin],
                powerboxCategories: [{ name: _t("Data"), priority: 100 }],
                powerboxCommands: [{
                    category: _t("Data"),
                    name: _t("Field"),
                    priority: 100,
                    description: _t("Insert a field"),
                    fontawesome: "fa-database",
                    callback: () => this.openFieldSelector(),
                }],
            };
        }
        return this.cachedWysiwygOptions;
    }

    setPickerTab(tab) { this.state.pickerTab = tab; }

    chooseStarter(design) {
        this.state.templateData.name = design.name;
        this.state.templateData.subject = design.name;
        this.state.templateData.body_html = design.body;
        this.state.showTemplatePicker = false;
    }

    chooseMailing(mailing) {
        this.state.templateData.name = mailing.subject || "Imported mailing template";
        this.state.templateData.subject = mailing.subject || "";
        this.state.templateData.preview = mailing.preview || "";
        this.state.templateData.body_html = mailing.body_arch || "";
        this.state.templateData.email_from = mailing.email_from || "";
        this.state.showTemplatePicker = false;
    }

    async onWysiwygStart(wysiwyg) {
        await wysiwyg.startEdition();
        this.wysiwyg = wysiwyg;
        this.editable = wysiwyg.$editable[0];
        // Enables web_editor's QWeb chip styling (blue pill showing the field path).
        this.editable.classList.add("odoo-editor-qweb");
        this.lastRange = null;
        this.editable.ownerDocument.addEventListener("selectionchange", () => {
            const sel = this.editable.ownerDocument.getSelection();
            if (sel?.rangeCount && this.editable.contains(sel.anchorNode)) {
                this.lastRange = sel.getRangeAt(0).cloneRange();
            }
        });
        this.refreshRoot();
        const preheaderEl = this.root.querySelector(`[${PREHEADER_ATTRIBUTE}]`);
        if (preheaderEl) {
            this.state.templateData.preview = preheaderEl.textContent;
            preheaderEl.remove();
        }
        this.editable.addEventListener("click", (ev) => this.onCanvasClick(ev));
        this.editable.addEventListener("dragstart", (ev) => this.onEmailBlockDragStart(ev));
        this.editable.addEventListener("dragend", () => this.clearDropIndicator());
        this.editable.addEventListener("dragover", (ev) => this.onCanvasDragOver(ev));
        this.editable.addEventListener("dragleave", (ev) => {
            if (!this.editable.contains(ev.relatedTarget)) this.clearDropIndicator();
        });
        this.editable.addEventListener("drop", (ev) => this.onCanvasDrop(ev));
        this.applyEmailButtonBrand();
        this.buttonColorObserver = new MutationObserver(() => this.applyEmailButtonBrand());
        this.buttonColorObserver.observe(this.editable, {
            subtree: true,
            childList: true,
            attributes: true,
            attributeFilter: ["class", "style"],
        });
        this.setBlocksDraggable();
        const editor = wysiwyg.odooEditor;
        for (const eventName of ["historyStep", "historyUndo", "historyRedo", "historyResetFromSteps", "contentChanged"]) {
            editor.addEventListener(eventName, () => this.updateHistoryState());
        }
        this.updateHistoryState();
    }

    updateHistoryState() {
        const editor = this.wysiwyg?.odooEditor;
        if (!editor) return;
        this.state.canUndo = editor.historyCanUndo() || Boolean(editor._currentStep?.mutations?.length);
        this.state.canRedo = editor.historyCanRedo();
    }

    undo() {
        const editor = this.wysiwyg?.odooEditor;
        if (!editor) return;
        editor.observerFlush();
        editor.historyStep();
        if (editor.historyCanUndo()) editor.historyUndo();
        this.updateHistoryState();
        this.refreshRoot();
    }

    redo() {
        const editor = this.wysiwyg?.odooEditor;
        if (!editor) return;
        editor.observerFlush();
        editor.historyStep();
        if (editor.historyCanRedo()) editor.historyRedo();
        this.updateHistoryState();
        this.refreshRoot();
    }

    refreshRoot() {
        if (!this.editable) return null;
        this.root = this.editable.querySelector(".cy-email") || this.editable;
        return this.root;
    }

    applyEmailButtonBrand() {
        const root = this.refreshRoot();
        if (!root) return;
        root.querySelectorAll("a.btn-primary, a[style]").forEach((link) => {
            if (this.brandedButtons.has(link)) return;
            const background = link.style.backgroundColor.toLowerCase();
            const isUnstyledCylloButton = link.classList.contains("btn-primary") && (!background || background === CYLLO_ACCENT);
            if (!isUnstyledCylloButton && !LEGACY_ODOO_ACCENTS.has(background)) return;
            const style = link.style;
            if (style.getPropertyValue("background-color") !== CYLLO_ACCENT || style.getPropertyPriority("background-color") !== "important") {
                style.setProperty("background-color", CYLLO_ACCENT, "important");
            }
            if (style.getPropertyValue("border-color") !== CYLLO_ACCENT || style.getPropertyPriority("border-color") !== "important") {
                style.setProperty("border-color", CYLLO_ACCENT, "important");
            }
            if (style.getPropertyValue("color") !== "#fff" || style.getPropertyPriority("color") !== "important") {
                style.setProperty("color", "#fff", "important");
            }
            this.brandedButtons.add(link);
        });
    }

    setBlocksDraggable() {
        const editor = this.wysiwyg?.odooEditor;
        const updateDraggableBlocks = () => {
            const root = this.refreshRoot();
            if (!root) return;
            for (const child of root.children) {
                child.classList.add("cy-block");
            }
            root.querySelectorAll(":scope > .cy-block").forEach((block) => {
                block.draggable = true;
            });
        };
        if (editor) {
            editor.observerUnactive("cyllo_block_drag_controls");
            updateDraggableBlocks();
            editor.observerActive("cyllo_block_drag_controls");
        } else {
            updateDraggableBlocks();
        }
    }

    onCanvasClick(ev) {
        if (ev.target.closest("a")) ev.preventDefault();
        this.refreshRoot();
        const editor = this.wysiwyg?.odooEditor;
        editor?.observerUnactive("cyllo_selection_highlight");
        this.selectedEl?.classList.remove("cy-selected");
        const clickedEl = ev.target.closest("a, img, hr, h1, h2, h3, h4, h5, h6, p, span, strong, b, em, i, font, td, th");
        this.selectedEl = clickedEl;
        if (!clickedEl) {
            editor?.observerActive("cyllo_selection_highlight");
            this.state.selected = false;
            this.state.isLink = false;
            this.state.linkHref = "";
            this.state.canRemove = false;
            return;
        }
        clickedEl.classList.add("cy-selected");
        editor?.observerActive("cyllo_selection_highlight");
        const computedStyle = clickedEl.ownerDocument.defaultView.getComputedStyle(clickedEl);
        // Detect if the selected element is a link so the URL field can be shown.
        const linkEl = clickedEl.matches("a") ? clickedEl : clickedEl.closest("a");
        this.selectedLinkEl = linkEl;
        this.state.isLink = Boolean(linkEl);
        const currentHref = linkEl ? (linkEl.getAttribute("href") || "") : "";
        this.state.linkHref = (currentHref === "#" || currentHref === "#top") ? "" : currentHref;
        this.state.selected = true;
        this.state.canRemove = Boolean(clickedEl.closest(".cy-block"));
        this.state.style = {
            fontSize: parseInt(computedStyle.fontSize), padding: parseInt(computedStyle.paddingTop),
            color: this.toHex(computedStyle.color), backgroundColor: this.toHex(computedStyle.backgroundColor),
            textAlign: computedStyle.textAlign === "start" ? "left" : computedStyle.textAlign,
        };
        this.state.tab = "customize";
    }

    onLinkHrefInput(value) {
        this.state.linkHref = value;
        const linkEl = (this.selectedLinkEl && this.selectedLinkEl.isConnected)
            ? this.selectedLinkEl
            : (this.selectedEl?.matches?.("a") ? this.selectedEl : this.selectedEl?.closest?.("a"));
        if (linkEl) {
            let cleanHref = (value || "").trim();
            if (cleanHref &&
                !cleanHref.startsWith("#") &&
                !cleanHref.startsWith("/") &&
                !cleanHref.startsWith("mailto:") &&
                !cleanHref.startsWith("tel:") &&
                !cleanHref.startsWith("http://") &&
                !cleanHref.startsWith("https://") &&
                !cleanHref.startsWith("{{") &&
                !cleanHref.startsWith("${")
            ) {
                cleanHref = "https://" + cleanHref;
            }
            linkEl.setAttribute("href", cleanHref || "#");
            if (cleanHref && cleanHref !== "#" && cleanHref !== "#top") {
                linkEl.setAttribute("target", "_blank");
                linkEl.setAttribute("rel", "noopener noreferrer");
            }
        }
    }

    applyHref(newHref) {
        let cleanHref = (newHref || "").trim();
        if (cleanHref &&
            !cleanHref.startsWith("#") &&
            !cleanHref.startsWith("/") &&
            !cleanHref.startsWith("mailto:") &&
            !cleanHref.startsWith("tel:") &&
            !cleanHref.startsWith("http://") &&
            !cleanHref.startsWith("https://") &&
            !cleanHref.startsWith("{{") &&
            !cleanHref.startsWith("${")
        ) {
            cleanHref = "https://" + cleanHref;
        }

        const linkEl = (this.selectedLinkEl && this.selectedLinkEl.isConnected)
            ? this.selectedLinkEl
            : (this.selectedEl?.matches?.("a") ? this.selectedEl : this.selectedEl?.closest?.("a"));
        if (!linkEl) return;
        const editor = this.wysiwyg?.odooEditor;
        if (editor) editor.observerFlush();
        linkEl.setAttribute("href", cleanHref || "#");
        if (cleanHref && cleanHref !== "#" && cleanHref !== "#top") {
            linkEl.setAttribute("target", "_blank");
            linkEl.setAttribute("rel", "noopener noreferrer");
        }
        if (editor) {
            editor.observerFlush();
            editor.historyStep();
            this.updateHistoryState();
        }
        this.state.linkHref = (cleanHref === "#" || cleanHref === "#top") ? "" : cleanHref;
    }

    toHex(rgb) {
        const colorComponents = rgb.match(/\d+/g);
        if (!colorComponents || (colorComponents.length > 3 && +colorComponents[3] === 0)) return "#ffffff";
        return "#" + colorComponents.slice(0, 3).map((component) => (+component).toString(16).padStart(2, "0")).join("");
    }

    applyStyle(prop, value) {
        if (!this.selectedEl?.isConnected || !this.wysiwyg?.odooEditor) return;
        const editor = this.wysiwyg.odooEditor;
        const cssProperty = prop.replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`);
        let styleTarget = this.selectedEl;
        if (
            ["backgroundColor", "padding", "textAlign"].includes(prop) &&
            !styleTarget.matches("td, th, a, img, hr")
        ) {
            // A click on button text often selects its nested span/strong node.
            // Color the actual link button, not its surrounding table cell.
            styleTarget = styleTarget.closest("a") || styleTarget.closest("td, th") || styleTarget;
        }
        // Starter HTML may have inline colors on nested spans/strong tags, and
        // buttons may have a `background` shorthand. Override those declarations
        // as well as the selected element's computed style.
        const colorTargets = prop === "color"
            ? [styleTarget, ...styleTarget.querySelectorAll("*")]
            : [styleTarget];
        for (const target of colorTargets) {
            if (prop === "backgroundColor") {
                // Release this button from default-brand normalization before
                // writing the explicit user choice.
                if (target.matches("a")) this.brandedButtons.delete(target);
                target.style.setProperty("background", value, "important");
                target.style.setProperty("background-image", "none", "important");
            }
            target.style.setProperty(cssProperty, value, "important");
        }
        this.state.style[prop] = value;
        editor.observerFlush();
        editor.historyStep();
        this.updateHistoryState();
    }
    applyTheme(theme) {
        if (!this.root || !this.wysiwyg?.odooEditor) return;
        this.root.style.cssText = theme.style;
        this.wysiwyg.odooEditor.observerFlush();
        this.wysiwyg.odooEditor.historyStep();
    }

    removeSelectedBlock() {
        this.refreshRoot();
        const editor = this.wysiwyg?.odooEditor;
        if (!editor) return;
        const activeSelection = editor.document.getSelection();
        const selectedElement = this.selectedEl?.isConnected
            ? this.selectedEl
            : closestElement(activeSelection?.anchorNode);
        const block = selectedElement?.closest?.(".cy-block");
        if (!block || !this.root?.contains(block)) return;
        const parent = block.parentNode;
        const blockIndex = Array.prototype.indexOf.call(parent.childNodes, block);
        editor.observerFlush();
        const range = editor.document.createRange();
        range.setStart(parent, blockIndex);
        range.collapse(true);
        activeSelection.removeAllRanges();
        activeSelection.addRange(range);
        block.remove();
        editor.observerFlush();
        editor.historyStep();
        this.wysiwyg.$editable[0].focus();
        this.updateHistoryState();
        this.selectedEl = null;
        this.state.selected = false;
        this.state.canRemove = false;
        this.state.style = {};
    }

    // ---------- blocks ----------
    async insertBlock(blockId, referenceEl, placeBefore = false) {
        if (!this.wysiwyg?.odooEditor || !this.refreshRoot()) return;
        const emailBlock = EMAIL_BLOCKS.find((candidateBlock) => candidateBlock.id === blockId);
        if (!emailBlock) return;
        const editor = this.wysiwyg.odooEditor;
        const doc = editor.document;
        const insertionReference = referenceEl !== undefined
            ? referenceEl
            : (this.selectedEl?.isConnected ? this.selectedEl : null);
        const anchor = insertionReference?.closest?.(".cy-block");
        const range = doc.createRange();
        if (anchor && this.root.contains(anchor)) {
            placeBefore ? range.setStartBefore(anchor) : range.setStartAfter(anchor);
        } else {
            range.selectNodeContents(this.root);
            range.collapse(false);
        }
        const selection = doc.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        await editor.execCommand("insert", parseHTML(doc, emailBlock.html.trim()));
        this.refreshRoot();
        this.setBlocksDraggable();
        this.wysiwyg.$editable[0].focus();
    }
    onBlockDragStart(ev, block) { ev.dataTransfer.setData("text/plain", "cy-block:" + block.id); }
    onEmailBlockDragStart(ev) {
        const block = ev.target.closest?.(".cy-block");
        if (!block || !this.refreshRoot()?.contains(block)) return;
        this.draggedBlock = block;
        ev.dataTransfer.setData("text/plain", "cy-move-block");
        ev.dataTransfer.effectAllowed = "move";
    }
    onCanvasDragOver(ev) {
        if (!this.draggedBlock && !ev.dataTransfer.types.includes("text/plain")) return;
        ev.preventDefault();
        this.updateDropIndicator(ev);
    }
    updateDropIndicator(ev) {
        const root = this.refreshRoot();
        if (!root) return;
        const targetBlock = ev.target.closest?.(".cy-block");
        const validTarget = targetBlock && targetBlock !== this.draggedBlock && root.contains(targetBlock)
            ? targetBlock
            : null;
        const rect = validTarget?.getBoundingClientRect();
        const insertBefore = !validTarget || ev.clientY < rect.top + rect.height / 2;
        const y = validTarget ? (insertBefore ? rect.top : rect.bottom) : root.getBoundingClientRect().bottom;
        if (!this.dropIndicator) {
            const indicator = this.editable.ownerDocument.createElement("div");
            indicator.className = "cy-email-drop-indicator";
            Object.assign(indicator.style, {
                position: "fixed",
                height: "4px",
                borderRadius: "4px",
                background: "#19b8c9",
                boxShadow: "0 0 0 2px rgba(25, 184, 201, .2)",
                pointerEvents: "none",
                zIndex: "99999",
            });
            this.editable.ownerDocument.body.appendChild(indicator);
            this.dropIndicator = indicator;
        }
        const rootRect = root.getBoundingClientRect();
        Object.assign(this.dropIndicator.style, {
            left: `${rootRect.left}px`,
            top: `${y - 2}px`,
            width: `${rootRect.width}px`,
        });
        this.dropIndicator.dataset.insertBefore = insertBefore ? "true" : "false";
        this.dropIndicator.dataset.targetBlock = validTarget ? "target" : "end";
    }
    clearDropIndicator() {
        this.dropIndicator?.remove();
        this.dropIndicator = null;
    }
    onCanvasDrop(ev) {
        ev.preventDefault();
        this.refreshRoot();
        const transferData = ev.dataTransfer.getData("text/plain");
        const targetBlock = ev.target.closest?.(".cy-block");
        if (transferData === "cy-move-block" && this.draggedBlock) {
            if (targetBlock === this.draggedBlock) {
                // Dropping back on the dragged block leaves its position unchanged.
            } else if (!targetBlock || !this.root.contains(targetBlock)) {
                this.root.appendChild(this.draggedBlock);
                this.wysiwyg.odooEditor.observerFlush();
                this.wysiwyg.odooEditor.historyStep();
                this.refreshRoot();
                this.setBlocksDraggable();
            } else {
                const rect = targetBlock.getBoundingClientRect();
                const insertBefore = ev.clientY < rect.top + rect.height / 2;
                targetBlock.parentNode.insertBefore(this.draggedBlock, insertBefore ? targetBlock : targetBlock.nextSibling);
                this.wysiwyg.odooEditor.observerFlush();
                this.wysiwyg.odooEditor.historyStep();
                this.refreshRoot();
                this.setBlocksDraggable();
            }
            this.draggedBlock = null;
        } else if (transferData.startsWith("cy-block:")) {
            const validTarget = targetBlock && this.root.contains(targetBlock) ? targetBlock : null;
            const insertBefore = validTarget && ev.clientY < validTarget.getBoundingClientRect().top + validTarget.getBoundingClientRect().height / 2;
            this.insertBlock(transferData.slice("cy-block:".length), validTarget || this.root, Boolean(insertBefore));
        }
        this.clearDropIndicator();
    }

    getCleanHtml() {
        this.refreshRoot();
        if (!this.root) return this.state.templateData.body_html;
        const clone = this.root.cloneNode(true);
        clone.querySelectorAll(".cy-selected").forEach((selectedElement) => selectedElement.classList.remove("cy-selected"));
        clone.querySelectorAll("[contenteditable]").forEach((editableElement) => editableElement.removeAttribute("contenteditable"));
        clone.querySelectorAll("[data-oe-t-inline], [data-oe-t-group], [data-oe-t-group-active], [data-oe-t-selectable]").forEach((qwebEl) => {
            for (const attr of ["data-oe-t-inline", "data-oe-t-group", "data-oe-t-group-active", "data-oe-t-selectable"]) {
                qwebEl.removeAttribute(attr);
            }
        });
        const preview = (this.state.templateData.preview || "").trim();
        if (preview) {
            const preheaderEl = clone.ownerDocument.createElement("div");
            preheaderEl.setAttribute(PREHEADER_ATTRIBUTE, "1");
            preheaderEl.setAttribute("style", "display:none;max-height:0;overflow:hidden;opacity:0;mso-hide:all");
            preheaderEl.textContent = preview;
            clone.prepend(preheaderEl);
        }
        return clone.outerHTML;
    }

    // ---------- save / close ----------
    async testTemplate() {
        if (this.state.isLink && this.state.linkHref) {
            this.applyHref(this.state.linkHref);
        }
        if (this.wysiwyg?.odooEditor) {
            await this.wysiwyg.savePendingImages(this.wysiwyg.$editable);
        }
        const templateData = this.state.templateData;
        this.dialog.add(EmailTemplateTestDialog, {
            subject: templateData.subject || templateData.name || "Email template test",
            bodyHtml: this.getCleanHtml(),
            emailFrom: templateData.email_from || false,
            replyTo: templateData.reply_to || false,
            model: templateData.model || false,
        });
    }

    async saveTemplate() {
        if (this.state.isLink && this.state.linkHref) {
            this.applyHref(this.state.linkHref);
        }
        const templateData = this.state.templateData;
        if (!templateData.name) { this.notification.add("Template Name is required.", { type: "danger" }); return; }
        if (!templateData.model_id) { this.notification.add("Model is required to save the template.", { type: "danger" }); return; }
        if (this.wysiwyg?.odooEditor) {
            await this.wysiwyg.savePendingImages(this.wysiwyg.$editable);
        }
        const vals = {
            name: templateData.name, subject: templateData.subject, body_html: this.getCleanHtml(),
            email_from: templateData.email_from || false, email_to: templateData.email_to || false,
            email_cc: templateData.email_cc || false, reply_to: templateData.reply_to || false,
        };
        try {
            let savedTemplateId = this.state.template?.id;
            if (savedTemplateId) {
                await this.orm.write("mail.template", [savedTemplateId], vals);
                this.state.template.name = templateData.name;
            } else {
                const [templateId] = await this.orm.create("mail.template", [{ ...vals, model_id: templateData.model_id }]);
                this.state.template = { id: templateId, name: templateData.name };
                this.templateId = templateId;
                savedTemplateId = templateId;
                this.router.pushState({ active_id: templateId }, { lock: true });
            }
            // Fire-and-forget thumbnail generation in background; do not block save on it
            if (savedTemplateId) {
                this.rpc("/cyllo_studio/generate_email_thumbnail", {
                    template_id: savedTemplateId,
                }).catch((error) => {
                    console.warn("Could not generate email thumbnail:", error);
                });
            }
            this.notification.add("Template saved successfully.", { type: "success" });
        } catch (error) {
            console.error("Email template save failed", error);
            const msg = error?.data?.message || error?.message || "Failed to save template.";
            this.notification.add(msg, { type: "danger", sticky: true });
        }
    }

    closeEditor() {
        const breadcrumbs = this.env.config?.breadcrumbs;
        if (breadcrumbs && breadcrumbs.length > 1 && this.env.config.historyBack) {
            return this.env.config.historyBack();
        }
        return this.action.doAction("mail.action_email_template_tree_all");
    }
}

EditEmailTemplate.template = "cyllo_studio.edit_email_template";
registry.category("actions").add("edit_email_template", EditEmailTemplate);
