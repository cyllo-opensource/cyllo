/** @odoo-module **/
import { ActionContainer } from '@web/webclient/actions/action_container';
import { patch } from '@web/core/utils/patch';
import { useBus, useService } from "@web/core/utils/hooks";
import { xml, useState, onWillUpdateProps, onRendered ,onMounted} from "@odoo/owl";

patch(ActionContainer.prototype,{
    setup(){
        super.setup()
        this.action = useService("action");
        this.state = useState({
            showMenuSidebar: true,
            isPromptDialog: false,
        });
        onRendered(() => {
            const isAI = this.info?.componentProps?.action?.tag === 'PromptDialog';
            if (this.props.isAI !== isAI && this.props.updateState) {
                this.props.updateState("isAI", isAI);
            }
        });
    }
})
ActionContainer.props = {
    ...ActionContainer.props,
    isAI: { type: Boolean, optional: true },
};
ActionContainer.template = "cyllo_studio_ai.ActionContainer"

