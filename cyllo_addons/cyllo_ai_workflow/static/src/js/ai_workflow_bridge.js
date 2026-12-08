/** @odoo-module **/
import { onMounted, onWillUnmount, status } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { useBus } from "@web/core/utils/hooks";
import { escape } from "@web/core/utils/strings";
import { WorkFlowAuto } from "@cyllo_workflow_automation/js/workflow_automation";

const CURRENT_RECORD_VAR_ID = "global/variable/current/rec";
const CURRENT_RECORD_VAR_NAME = "current_record";
const CURRENT_USER_VAR_ID = "global/variable/current/user";
const CURRENT_USER_VAR_NAME = "current_user";
const CURRENT_DATE_VAR_ID = "global/variable/current/date";
const CURRENT_DATE_VAR_NAME = "current_date";
const LAYOUT_X = 538;
const LAYOUT_TRIGGER_Y = 340;
const LAYOUT_CONDITION_Y = 560;
const LAYOUT_ACTION_Y = 800;
const LAYOUT_ACTION_GAP = 320;
const NOT_SAVED ="Click New in Workflow Automation to start a workflow, then describe it again.";
const TRIGGER_FUNCTIONS = { "On Create": "create", "On Write": "write", "On Unlink": "unlink" };
const TRIGGER_LABELS = { create: "On Create", write: "On Write", unlink: "On Unlink" };
const PARTNER_FIELDS = ["partner_id", "commercial_partner_id", "contact_id", "customer_id", "vendor_id", "supplier_id"];
const USER_FIELDS = ["user_id", "assigned_user_id", "responsible_id", "manager_id", "salesperson_id", "owner_id"];
const EMPLOYEE_FIELDS = ["employee_id", "user_employee_id"];
const ACTIVITY_ALIASES = {
    call: ["Call", "Phone Call", "Phone"],
    email: ["Email"],
    meeting: ["Meeting"],
    "to-do": ["To-Do", "To Do", "Todo"],
    "upload document": ["Upload Document", "Document"],
};

/** Pause so the canvas can render a node before the next step uses it. */
function settle(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Cyllo AI support for the workflow builder.
 *
 * Publishes what the canvas holds to the Cyllo AI chat (sent with each
 * question as ``ui_context.workflow``) and draws the workflows the AI builds
 * (``CY_AI:APPLY_WORKFLOW``). Only node settings are filled in: each node's
 * code is generated when the user opens and confirms it, as for nodes added
 * by hand. Cyllo AI is optional; without it nothing here runs.
 */
patch(WorkFlowAuto.prototype, {
    setup() {
        super.setup(...arguments);
        this._aiFieldCache = new Map();
        useBus(this.env.bus, "CY_AI:APPLY_WORKFLOW", (ev) => this._aiApplyWorkflow(ev.detail));
        onMounted(() => {
            this.env.bus.trigger("CY_AI:WORKFLOW_STATE", () => this._aiWorkflowContext());
        });
        onWillUnmount(() => {
            this.env.bus.trigger("CY_AI:WORKFLOW_CLEAR");
        });
    },

    /** What the canvas holds, for the AI: empty, or one model and trigger. */
    _aiWorkflowContext() {
        if (!this.id) {
            return { has_workflow: false, error: NOT_SAVED };
        }
        const nodes = Object.values(this.getCurrentFlowData() || {});
        const hasTrigger = nodes.some((node) => node.data?.type === "action");
        if (!hasTrigger) {
            return { has_workflow: false, reusable: Boolean(this.state.isGenericReusable) };
        }
        const update = this._aiUpdateContext();
        if (update.error) {
            const steps = nodes.filter((node) => node.data?.type === "action_to_do")
                .map((node) => node.data?.name).filter(Boolean);
            return { has_workflow: true, error: update.error, existing_actions: [...new Set(steps)] };
        }
        return {
            has_workflow: true,
            object: update.object,
            trigger: update.trigger,
            existing_actions: update.existing_actions,
        };
    },

    /** Details of a simple model → trigger → actions workflow, for appending. */
    _aiUpdateContext() {
        const flowData = this.getCurrentFlowData() || {};
        const nodes = Object.values(flowData);
        const modelNodes = nodes.filter((node) => node.data?.type === "model");
        const triggerNodes = nodes.filter((node) => node.data?.type === "action");
        if (modelNodes.length > 1 || triggerNodes.length !== 1) {
            return { error: "The AI can only add to workflows with one model and one trigger." };
        }
        const triggerNode = triggerNodes[0];
        const children = this._aiOutputChildren(triggerNode, flowData);
        if (children.some((node) => ["Condition", "Loop"].includes(node.data?.name))) {
            return {
                error: "The AI can only add to workflows whose actions follow the trigger directly, "
                    + "not inside a Condition or Loop. Add these steps by hand.",
            };
        }
        const siblings = children.filter((node) => node.data?.type === "action_to_do");
        return {
            object: this.state.model_name || modelNodes[0]?.data?.model?.[1] || "",
            trigger: triggerNode.data?.ttype || TRIGGER_LABELS[triggerNode.data?.trigger_type] || "On Write",
            existing_actions: siblings.map((node) => node.data?.name).filter(Boolean),
            modelId: this.state.model_id,
            modelDisplayName: this.state.model,
            modelTechnicalName: this.state.model_name,
            parentDfId: triggerNode.id,
            parentNode: triggerNode,
            siblingNodes: siblings,
        };
    },

    /** Apply a directive from Cyllo AI and report the outcome in the chat. */
    async _aiApplyWorkflow(directive) {
        if (!directive || !this.editor) {
            return;
        }
        directive.received = true;
        if (!this.id) {
            this._aiReport(NOT_SAVED, true);
            return;
        }
        this._aiBuilding = true;
        try {
            let note;
            if (directive.operation === "remove_action") {
                note = await this._aiRemoveAction(directive.action_type);
            } else if (directive.operation === "update") {
                note = await this._aiAppendActions(directive.workflow, directive.request);
            } else {
                note = await this._aiBuildWorkflow(directive.workflow, directive.request,
                    directive.operation === "reusable_create");
            }
            await this._aiSaveChain;
            this._aiReport(note);
        } catch (error) {
            this._aiReport(error?.data?.message || error?.message || "The workflow could not be drawn.", true);
        } finally {
            this._aiBuilding = false;
        }
    },

    /**
     * While the AI draws, canvas events fire saves back to back; send them one
     * at a time so two saves of the same workflow never run concurrently.
     */
    write(data) {
        if (!this._aiBuilding) {
            return super.write(data);
        }
        const recordId = this.getRecordId();
        if (!recordId || status(this) === "destroyed") {
            return;
        }
        this._aiSaveChain = (this._aiSaveChain || Promise.resolve())
            .catch(() => {})
            .then(() => this.orm.write("work.auto", [recordId], data));
        return this._aiSaveChain;
    },

    /** Post a short note about what happened on the canvas into the chat. */
    _aiReport(text, isError = false) {
        if (!text) {
            return;
        }
        const prefix = isError ? "⚠ " : "✓ ";
        this.env.bus.trigger("CY_AI:PUSH_MESSAGE", { html: escape(prefix + text) });
    },

    async _aiRemoveAction(actionType) {
        const candidates = Object.values(this.getCurrentFlowData() || {}).filter((node) =>
            node?.data?.type === "action_to_do" && node?.data?.name === actionType);
        if (!candidates.length) {
            throw new Error(`No ${actionType} node was found in this workflow.`);
        }
        if (candidates.length > 1) {
            throw new Error(`There are several ${actionType} nodes; remove the right one by hand.`);
        }
        const node = candidates[0];
        const nodeId = node.data.nodeId;
        await this._aiWaitForCanvas();
        this.removeNodeIdFromVariables(nodeId);
        this.removeVariables(nodeId);
        this.removeImports(nodeId);
        await this.orm.unlink("node.struct", [nodeId]);
        if (!this._pendingNodeRemoval) {
            this._pendingNodeRemoval = new Map();
        }
        this._pendingNodeRemoval.set(node.id, nodeId);
        this.editor.removeNodeId(`node-${node.id}`);
        await settle(150);
        await this._aiWaitForCanvas();
        if (this.validateFlow().isValid && this.validateName().isValid) {
            await this.saveData();
            return `Removed the ${actionType} node and saved the workflow.`;
        }
        return `Removed the ${actionType} node. Open and confirm the remaining nodes, then press `
            + "Test Workflow and Save so the running workflow stops doing it.";
    },

    async _aiAppendActions(workflow, request) {
        const context = this._aiUpdateContext();
        if (context.error) {
            throw new Error(context.error);
        }
        const fieldDefs = await this._aiFieldDefs(context.modelTechnicalName);
        const created = [];
        for (const [index, act] of (workflow.actions || []).entries()) {
            const position = this._aiAppendPosition(context, index);
            const { dfId, nodeId } = await this._aiAddNode(act.type, position.x, position.y,
                context.modelDisplayName, context.modelId, null, null);
            if (!dfId) {
                continue;
            }
            created.push(dfId);
            this._aiConnect(context.parentDfId, dfId);
            await this._aiConfigureAction(nodeId, act, request, context.modelTechnicalName, fieldDefs);
            await settle(60);
        }
        if (!created.length) {
            throw new Error("No action could be added. Please rephrase the request.");
        }
        await this._aiWaitForCanvas();
        await this.autoSaveDrawFlow();
        this._aiFocus(created);
        return `Added ${created.length} action${created.length > 1 ? "s" : ""}. Open each new node and confirm it, then save.`;
    },

    async _aiBuildWorkflow(workflow, request, reusable) {
        let modelId = this.state.model_id || null;
        let modelName = this.state.model_name || "";
        let modelLabel = this.state.model || "";
        let fieldDefs = {};
        let modelDfId = null;
        const created = [];

        if (!reusable) {
            const models = await this.orm.searchRead("ir.model", [["model", "=", workflow.object]],
                ["id", "display_name", "model"]);
            if (!models.length) {
                throw new Error(`The model ${workflow.object} is not available.`);
            }
            modelId = models[0].id;
            modelName = models[0].model;
            modelLabel = models[0].display_name;
            fieldDefs = await this._aiFieldDefs(modelName);
            await this.onSelectPrimary([{ id: modelId, display_name: modelLabel, model: modelName }]);
            await settle(150);
            const modelNode = Object.values(this.getCurrentFlowData() || {})
                .find((node) => node.data?.type === "model");
            modelDfId = modelNode ? modelNode.id : null;
            if (modelDfId) {
                created.push(modelDfId);
            }
        }

        const functions = await this.orm.searchRead("work.function",
            [["func_name", "=", TRIGGER_FUNCTIONS[workflow.trigger] || "write"]],
            ["id", "name", "trigger_type"]);
        if (!functions.length) {
            throw new Error(`The trigger ${workflow.trigger} is not set up in this database.`);
        }
        const trigger = await this._aiAddNode(workflow.trigger, LAYOUT_X, LAYOUT_TRIGGER_Y, modelLabel, modelId,
            String(functions[0].id), "trigger", functions[0].trigger_type);
        if (!trigger.dfId) {
            throw new Error("The trigger node could not be added.");
        }
        created.push(trigger.dfId);
        await settle(100);
        if (modelDfId) {
            this._aiConnect(modelDfId, trigger.dfId);
        }

        let parentDfId = trigger.dfId;
        if (workflow.conditions?.length) {
            const condition = await this._aiAddNode("Condition", LAYOUT_X, LAYOUT_CONDITION_Y, modelLabel, modelId, null, null);
            if (condition.dfId) {
                created.push(condition.dfId);
                parentDfId = condition.dfId;
                await settle(80);
                const tree = await this._aiConditionTree(workflow.conditions, modelName, fieldDefs);
                await this.orm.write("node.struct", [condition.nodeId], {
                    label: "Condition",
                    condition_tree_value: tree,
                });
                this._aiConnect(trigger.dfId, condition.dfId);
            }
        }

        const requested = workflow.actions || [];
        const skipped = [];
        let actions = 0;
        for (const [index, act] of requested.entries()) {
            const actionY = workflow.conditions?.length ? LAYOUT_ACTION_Y : LAYOUT_CONDITION_Y;
            const { dfId, nodeId } = await this._aiAddNode(act.type, LAYOUT_X + index * LAYOUT_ACTION_GAP,
                actionY, modelLabel, modelId, null, null);
            if (!dfId) {
                skipped.push(act.type);
                continue;
            }
            created.push(dfId);
            actions++;
            await settle(80);
            await this._aiConfigureAction(nodeId, act, request, modelName, fieldDefs);
            this._aiConnect(parentDfId, dfId);
            await settle(60);
        }
        await this._aiWaitForCanvas();
        await this.autoSaveDrawFlow();
        this._aiFocus(created);
        const conditions = workflow.conditions?.length || 0;
        const where = reusable ? "" : " on " + modelLabel;
        return `Built ${workflow.trigger}${where}`
            + (conditions ? ` → Condition (${conditions} rule${conditions > 1 ? "s" : ""})` : "")
            + ` → ${actions} action${actions !== 1 ? "s" : ""}.`
            + (skipped.length ? ` Could not add: ${skipped.join(", ")}.` : "")
            + " Open each new node and confirm it, then save.";
    },

    /**
     * Add one node through the builder. The builder silently skips additions
     * while the canvas is busy, so wait for it to be free and retry once.
     */
    async _aiAddNode(name, posX, posY, selectedValue, record, action, type, triggerType) {
        for (let attempt = 0; attempt < 2; attempt++) {
            await this._aiWaitForCanvas();
            const before = new Set(Object.values(this.editor.drawflow.drawflow.Home.data).map((node) => node.id));
            await this.addNodeToDrawFlow(name, posX, posY, selectedValue, record, action, type, triggerType);
            const added = Object.values(this.editor.drawflow.drawflow.Home.data).find((node) => !before.has(node.id));
            if (added) {
                return { dfId: added.id, nodeId: added.data.nodeId };
            }
        }
        return { dfId: null, nodeId: null };
    },

    /** Wait (up to ~10 s) until the builder is not busy with another step. */
    async _aiWaitForCanvas() {
        for (let tries = 0; this.state.canvasBusy && tries < 100; tries++) {
            await settle(100);
        }
    },

    _aiConnect(outputDfId, inputDfId) {
        if (outputDfId && inputDfId) {
            this.editor.addConnection(outputDfId, inputDfId, "output_1", "input_1");
        }
    },

    _aiOutputChildren(node, flowData) {
        const connections = node?.outputs?.output_1?.connections || [];
        return connections.map((connection) => flowData[connection.node]).filter(Boolean);
    },

    _aiAppendPosition(context, index) {
        const siblings = [...(context.siblingNodes || [])].sort((left, right) =>
            (Number(left.pos_y || 0) - Number(right.pos_y || 0)) || (Number(left.pos_x || 0) - Number(right.pos_x || 0)));
        const last = siblings[siblings.length - 1];
        const baseX = Number(last?.pos_x ?? context.parentNode?.pos_x ?? 0);
        const baseY = Number(last?.pos_y ?? context.parentNode?.pos_y ?? 0);
        const rect = this.editor.precanvas.getBoundingClientRect();
        return {
            x: (siblings.length ? baseX : baseX + 280) * this.editor.zoom + rect.x,
            y: (baseY + 180 + index * 180) * this.editor.zoom + rect.y,
        };
    },

    _aiFocus(drawflowIds) {
        const ids = [...new Set(drawflowIds.filter(Boolean).map(Number))];
        if (!ids.length) {
            return;
        }
        requestAnimationFrame(() => requestAnimationFrame(() => {
            const flowData = this.editor?.drawflow?.drawflow?.Home?.data || {};
            const nodes = ids.map((id) => flowData[id]).filter(Boolean);
            if (nodes.length && typeof this.focusCanvasOnNodes === "function") {
                this.focusCanvasOnNodes(nodes);
            }
        }));
    },

    async _aiFieldDefs(modelName) {
        if (!modelName) {
            return {};
        }
        if (!this._aiFieldCache.has(modelName)) {
            this._aiFieldCache.set(modelName, this.orm.call(modelName, "fields_get", [[],
                ["type", "relation", "string", "selection"]]).catch(() => ({})));
        }
        return this._aiFieldCache.get(modelName);
    },

    async _aiResolvePath(rootModel, path) {
        const parts = path.split(".");
        let model = rootModel;
        let defs = await this._aiFieldDefs(model);
        for (const [index, part] of parts.entries()) {
            const def = defs?.[part];
            if (!def) {
                return { type: "char", name: part, resModel: model };
            }
            if (index === parts.length - 1 || !def.relation) {
                return { type: def.type, name: part, resModel: model, relation: def.relation || null,
                    selection: def.selection || null };
            }
            model = def.relation;
            defs = await this._aiFieldDefs(model);
        }
        return { type: "char", name: parts[parts.length - 1], resModel: rootModel };
    },

    async _aiConditionTree(conditions, modelName) {
        const items = [];
        for (const condition of conditions) {
            const resolved = await this._aiResolvePath(modelName, condition.field);
            items.push({
                type: "simple",
                fieldType: "record",
                field: {
                    record: CURRENT_RECORD_VAR_ID,
                    path: condition.field,
                    info: {
                        fieldDef: {
                            type: resolved.type,
                            name: resolved.name,
                            ...(resolved.relation ? { relation: resolved.relation } : {}),
                            ...(resolved.selection ? { selection: resolved.selection } : {}),
                        },
                        resModel: resolved.resModel,
                    },
                },
                operator: condition.operator || "=",
                value: { value: condition.value, fieldType: "static" },
                logicalOperator: "and",
            });
        }
        return [{ conditions: items, groupOperator: "and" }];
    },

    async _aiConfigureAction(nodeId, act, request, modelName, fieldDefs) {
        if (!nodeId) {
            return;
        }
        const hint = `${request || ""} ${act.recipient_role || ""} ${act.assignee_role || ""}`.toLowerCase();
        let values = null;
        if (act.type === "Warning") {
            values = act.warning_type === "notification" ? {
                label: act.label,
                warning_type: "notification",
                notification_type: act.notification_type,
                notification_title: act.notification_title,
                warning_text: act.message || "",
                notification_sticky: act.sticky === true,
            } : {
                label: act.label,
                warning_type: "error",
                warning: act.warning,
                warning_text: act.message,
            };
        } else if (act.type === "Mail") {
            values = {
                label: act.label,
                mail_isTemplate: false,
                mail_record: this._aiCurrentRecord(),
                mail_subject: { selectionType: "static", value: act.subject },
                mail_body: act.body || "",
                mail_to: [this._aiRecipient(hint, modelName, fieldDefs, "partner")],
            };
        } else if (act.type === "SMS") {
            values = {
                label: act.label,
                sms_isTemplate: false,
                sms_record: this._aiCurrentRecord(),
                sms_message: act.message || "",
                sms_partner_ids: [this._aiRecipient(hint, modelName, fieldDefs, "user")],
            };
        } else if (act.type === "Activity") {
            values = {
                label: act.label,
                activity_record: this._aiCurrentRecord(),
                activity_type: await this._aiActivityType(act.activity_type_name),
                activity_summary: act.summary,
                activity_deadline: /^\d{4}-\d{2}-\d{2}$/.test(act.deadline || "")
                    ? { selectionType: "static", value: act.deadline }
                    : this._aiVariable(CURRENT_DATE_VAR_ID, CURRENT_DATE_VAR_NAME),
                activity_user: this._aiAssignee(act.assignee_role, hint, modelName, fieldDefs),
            };
        } else if (act.type === "Write") {
            values = await this._aiWriteValues(act, fieldDefs);
        } else if (act.type === "Reuse Automation") {
            const automation = await this._aiReusableAutomation(act.reuse_automation_name);
            if (!automation) {
                this._aiReport(`No active reusable workflow named "${act.reuse_automation_name}" was found; `
                    + "the node was added without one.", true);
            }
            values = {
                label: act.label || automation?.name || "Reuse Automation",
                reused_work_auto_id: automation ? automation.id : null,
                reused_variable: null,
            };
        }
        if (values) {
            await this.orm.write("node.struct", [nodeId], values);
        }
    },

    _aiCurrentRecord() {
        return { value: CURRENT_RECORD_VAR_ID, label: CURRENT_RECORD_VAR_NAME };
    },

    _aiVariable(variableId, variableName) {
        return { selectionType: "variable", value: { selectedVariable: variableId, pathValue: variableName, isVariable: true } };
    },

    _aiRecordPath(modelName, path, fieldType, relation) {
        const pathValue = fieldType === "many2one" ? `${path}.id` : path;
        return {
            selectionType: "record",
            value: {
                record: CURRENT_RECORD_VAR_ID,
                path,
                pathValue,
                info: { fieldDef: { type: fieldType, ...(relation ? { relation } : {}) }, resModel: modelName },
            },
        };
    },

    _aiField(fieldDefs, candidates, relation) {
        const name = candidates.find((candidate) => fieldDefs?.[candidate]?.relation === relation);
        return name || null;
    },

    /** Who receives a mail (as a partner) or an SMS (partner or user). */
    _aiRecipient(hint, modelName, fieldDefs, userTarget) {
        if (["notify me", "send me", "mail me", "email me", "text me", "current user", "current_user"]
            .some((token) => hint.includes(token))) {
            return this._aiVariable(CURRENT_USER_VAR_ID, CURRENT_USER_VAR_NAME);
        }
        const partnerField = this._aiField(fieldDefs, PARTNER_FIELDS, "res.partner");
        const userField = this._aiField(fieldDefs, USER_FIELDS, "res.users");
        const employeeField = this._aiField(fieldDefs, EMPLOYEE_FIELDS, "hr.employee");
        const user = () => userTarget === "user"
            ? this._aiRecordPath(modelName, userField, "many2one", "res.users")
            : this._aiRecordPath(modelName, `${userField}.partner_id`, "many2one", "res.partner");
        if (["employee", "staff"].some((token) => hint.includes(token)) && employeeField) {
            return this._aiRecordPath(modelName, `${employeeField}.work_contact_id`, "many2one", "res.partner");
        }
        if (["manager", "salesperson", "assigned", "responsible", "owner"].some((token) => hint.includes(token)) && userField) {
            return user();
        }
        if (["customer", "client", "partner", "vendor", "supplier", "contact"].some((token) => hint.includes(token)) && partnerField) {
            return this._aiRecordPath(modelName, partnerField, "many2one", "res.partner");
        }
        if (partnerField) {
            return this._aiRecordPath(modelName, partnerField, "many2one", "res.partner");
        }
        if (userField) {
            return user();
        }
        return this._aiVariable(CURRENT_USER_VAR_ID, CURRENT_USER_VAR_NAME);
    },

    _aiAssignee(role, hint, modelName, fieldDefs) {
        const userField = this._aiField(fieldDefs, USER_FIELDS, "res.users");
        if ((role === "assigned_user" || ["manager", "salesperson", "assigned", "responsible", "owner"]
            .some((token) => hint.includes(token))) && userField) {
            return this._aiRecordPath(modelName, userField, "many2one", "res.users");
        }
        return this._aiVariable(CURRENT_USER_VAR_ID, CURRENT_USER_VAR_NAME);
    },

    async _aiActivityType(name) {
        const candidates = ACTIVITY_ALIASES[(name || "").toLowerCase()] || [name || "To-Do"];
        for (const operator of ["=", "ilike"]) {
            for (const candidate of [...candidates, "To-Do"]) {
                const rows = await this.orm.searchRead("mail.activity.type", [["name", operator, candidate]],
                    ["id", "name"], { limit: 1 }).catch(() => []);
                if (rows.length) {
                    return { id: rows[0].id, name: rows[0].name, display_name: rows[0].name };
                }
            }
        }
        return null;
    },

    async _aiRelationIds(relationModel, rawValue) {
        const values = (Array.isArray(rawValue) ? rawValue : [rawValue])
            .filter((value) => value !== undefined && value !== null && value !== "");
        const ids = [];
        for (const value of values) {
            if (Number.isInteger(value) || /^\d+$/.test(String(value))) {
                ids.push(Number(value));
                continue;
            }
            for (const operator of ["=", "ilike"]) {
                const rows = await this.orm.searchRead(relationModel, [["display_name", operator, String(value)]],
                    ["id"], { limit: 1 }).catch(() => []);
                if (rows.length) {
                    ids.push(rows[0].id);
                    break;
                }
            }
        }
        return [...new Set(ids)];
    },

    async _aiWriteValues(act, fieldDefs) {
        const fieldDef = fieldDefs?.[act.field] || {};
        let value = act.value !== undefined ? act.value : "";
        if (["many2many", "one2many"].includes(fieldDef.type)) {
            value = await this._aiRelationIds(fieldDef.relation, act.value);
        } else if (fieldDef.type === "many2one") {
            value = (await this._aiRelationIds(fieldDef.relation, act.value))[0] || false;
        }
        return {
            label: act.label,
            write_selected_record: this._aiCurrentRecord(),
            write_field_value: JSON.stringify([{
                id: Date.now(),
                path: act.field,
                value,
                type: fieldDef.type || (typeof value === "number" ? "float" : typeof value === "boolean" ? "boolean" : "char"),
                selectionType: "static",
            }]),
        };
    },

    async _aiReusableAutomation(name) {
        if (!name) {
            return null;
        }
        const domains = [
            [["is_reusable", "=", true], ["active", "=", true], ["name", "=", name]],
            [["is_reusable", "=", true], ["active", "=", true], ["name", "ilike", name]],
        ];
        for (const domain of domains) {
            const rows = await this.orm.searchRead("work.auto", domain, ["id", "name"], { limit: 1 }).catch(() => []);
            if (rows.length) {
                return rows[0];
            }
        }
        return null;
    },
});
