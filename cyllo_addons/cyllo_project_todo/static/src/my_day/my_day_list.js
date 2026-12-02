/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { listView } from "@web/views/list/list_view";
import { ListController } from "@web/views/list/list_controller";
import { kanbanView } from "@web/views/kanban/kanban_view";
import { KanbanController } from "@web/views/kanban/kanban_controller";

export class MyDayListController extends ListController {
    async openRecord(record) {
        // Row clicking disabled: records can only be opened via the Open button
    }
}

registry.category("views").add("cyllo_my_day_list", {
    ...listView,
    Controller: MyDayListController,
});

export class MyDayKanbanController extends KanbanController {
    setup() {
        super.setup();
        this.orm = useService("orm");
    }

    async openRecord(record) {
        const action = await this.orm.call(
            "project.task", "action_my_day_open_source", [[record.resId]]);
        return this.actionService.doAction(action);
    }
}

export class MyDayKanbanRenderer extends kanbanView.Renderer {
    /** Reload after a drop: a completed or cancelled item may now be hidden from My Day. */
    async sortRecordDrop() {
        await super.sortRecordDrop(...arguments);
        await this.props.list.model.load();
    }
}

registry.category("views").add("cyllo_my_day_kanban", {
    ...kanbanView,
    Controller: MyDayKanbanController,
    Renderer: MyDayKanbanRenderer,
});
