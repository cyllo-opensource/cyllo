/** @odoo-module **/
import { useService, useBus } from "@web/core/utils/hooks";
import { Component, onWillStart, useState, useExternalListener, useRef, useEffect, status } from "@odoo/owl";
import { QualityAction } from "@cyllo_quality/js/components/qualityAction/qualityAction";

export class QualityCheck extends Component {
    static components = { QualityAction }
    setup() {
        useExternalListener(document, "click", this.handleExternalClick);
        if (this.env.bus) {
            useBus(this.env.bus, "GET_QUALITY_ACTIONS", () => {
                this.state.isActive = true;
                this.getActions();
            });
            useBus(this.env.bus, "RELOAD_QC_DATA", () => {
                if (status(this) !== "destroyed") {
                    this.getActions();
                }
            });
        }
        useEffect(() => {
            this.state.isActive = false
            this.getActions()
        }, () => [this.props.resId])

        this.orm = useService("orm");
        this.state = useState({
            qualityActions: false,
            modalOpen: false,
            isActive: false,
        })
        this.actionsRequestId = 0
        this.root = useRef('root')

        onWillStart(async () => {
            await this.getActions()
        })
    }
    handleExternalClick(ev) {
        if (!this.root.el.contains(ev.target) && !this.state.modalOpen) {
            this.state.isActive = false
        }
    }

    handleModalToggle(value) {
        this.state.modalOpen = value
    }

    handleToggler() {
        this.state.isActive = !this.state.isActive
    }

    async getActions() {
        if (status(this) !== 'destroyed') {
            const requestId = ++this.actionsRequestId;
            const qualityCheckIds = this.props.qualityCheckIds?.length
                ? this.props.qualityCheckIds
                : (this.props.resId ? [this.props.resId] : []);
            this.state.qualityActions = [];
            const qualityActions = qualityCheckIds.length
                ? await this.orm.call("quality.check", "get_quality_check_actions", [qualityCheckIds])
                : [];
            if (status(this) !== 'destroyed' && requestId === this.actionsRequestId) {
                this.state.qualityActions = qualityActions;
            }
        }
    }
}

QualityCheck.template = "QualityCheck";
