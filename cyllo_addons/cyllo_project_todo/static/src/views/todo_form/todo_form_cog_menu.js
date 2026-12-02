/** @odoo-module **/

import { CogMenu } from "@web/search/cog_menu/cog_menu";

export class TodoFormCogMenu extends CogMenu {
    async _registryItems() {
        // we don't want action added by other apps since the todo form view is more personal task
        return [];
    }
}
