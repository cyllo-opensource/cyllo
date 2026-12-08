/** @odoo-module **/
import { Component, onMounted, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useBus, useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";

const BUILDER_WAIT_TRIES = 50;
const BUILDER_WAIT_MS = 200;
const CARD_SHOWN = "CY_AI:WORKFLOW_CARD_SHOWN";
let cardSequence = 0;

/** Readable message of a failed server call. */
function errorMessage(error, fallback) {
    return error?.data?.message || error?.message || fallback;
}

/**
 * Details of a workflow the AI prepared, shown in the chat. Nothing is created
 * or drawn until the user presses Confirm. Away from the workflow builder,
 * Confirm creates a new workflow and opens it. A card reopened from the chat
 * history only shows the details.
 */
export class WorkflowConfirmCard extends Component {
    static template = "cyllo_ai_workflow.WorkflowConfirmCard";
    static props = {
        summary: Object,
        directive: { type: Object, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ status: "pending", error: "", busy: false });
        this.cardId = ++cardSequence;
        if (this.props.directive) {
            useBus(this.env.bus, CARD_SHOWN, (ev) => {
                if (ev.detail > this.cardId && this.state.status === "pending" && !this.state.busy) {
                    this.state.status = "replaced";
                }
            });
            onMounted(() => this.env.bus.trigger(CARD_SHOWN, this.cardId));
        }
    }

    get title() {
        return {
            create: _t("New workflow"),
            reusable_create: _t("New reusable workflow"),
            update: _t("Add to this workflow"),
            remove_action: _t("Remove from this workflow"),
        }[this.props.summary.mode] || _t("Workflow");
    }

    get canAnswer() {
        return Boolean(this.props.directive) && this.state.status === "pending" && !this.state.busy;
    }

    /** Send the workflow to the open builder, or create and open a new one. */
    async confirm() {
        if (!this.canAnswer) {
            return;
        }
        this.state.error = "";
        this.state.busy = true;
        try {
            if (this._send()) {
                this.state.status = "confirmed";
                return;
            }
            if (!["create", "reusable_create"].includes(this.props.directive.operation)) {
                this.state.error = _t("Open the workflow in Workflow Automation, then press Confirm again.");
                return;
            }
            await this._openNewWorkflow();
            this.state.status = "confirmed";
        } catch (error) {
            this.state.error = errorMessage(error, _t("The workflow could not be created."));
        } finally {
            this.state.busy = false;
        }
    }

    /** Hand the directive to an open builder; true when one took it. */
    _send() {
        const directive = { ...this.props.directive };
        this.env.bus.trigger("CY_AI:APPLY_WORKFLOW", directive);
        return Boolean(directive.received);
    }

    /** Create the workflow record, open it and draw the nodes once it is ready. */
    async _openNewWorkflow() {
        const [id] = await this.orm.create("work.auto", [{ name: this.props.summary.name || _t("AI workflow") }]);
        await this.action.doAction({ type: "ir.actions.client", tag: "automation_view", context: { id } });
        for (let tries = 0; tries < BUILDER_WAIT_TRIES; tries++) {
            if (this._send()) {
                return;
            }
            await new Promise((resolve) => setTimeout(resolve, BUILDER_WAIT_MS));
        }
        throw new Error(_t("The workflow was created but the builder did not open. Open it from Workflow Automation."));
    }

    cancel() {
        this.state.error = "";
        this.state.status = "cancelled";
    }
}

registry.category("cyllo_ai.chat_widgets").add("workflow_confirm", WorkflowConfirmCard);
