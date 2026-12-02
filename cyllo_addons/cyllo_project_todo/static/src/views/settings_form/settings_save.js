/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { FormController } from "@web/views/form/form_controller";

patch(FormController.prototype, {
    /** Stop a settings save at the first "Invalid fields" notice instead of saving twice. */
    async saveButtonClicked(params = {}, ev) {
        if (
            this.model.config.resModel === "res.config.settings" &&
            !(await this.model.root.checkValidity({ displayNotification: true }))
        ) {
            return false;
        }
        return super.saveButtonClicked(...arguments);
    },
});
