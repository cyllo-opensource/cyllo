/** @odoo-module **/

import { registry } from "@web/core/registry";

registry.category("cyllo_studio.config_items").add("workflow_automation", {
    title: "Workflow Automation",
    description: "Automate actions for this model.",
    icon: "ri-flow-chart",
    sequence: 45,
    adminOnly: true,
    metaModel: "work.auto",
    async onClick(navbar) {
        navbar.state.configOpen = false;
        
        // Open the workflow automation module in a new tab to bypass Studio editing restrictions
        const url = '/web#action=cyllo_workflow_automation.action_work_auto';
        window.open(url, '_blank');
    }
});
