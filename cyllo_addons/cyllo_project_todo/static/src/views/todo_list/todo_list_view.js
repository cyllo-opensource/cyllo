/** @odoo-module **/

import { registry } from "@web/core/registry";
import { listView } from "@web/views/list/list_view";
import { TodoListController } from "./todo_list_controller";
import { ProjectTaskListRenderer } from "@project/views/project_task_list/project_task_list_renderer";

export const todoListView = {
    ...listView,
    Controller: TodoListController,
    Renderer: ProjectTaskListRenderer,
};

registry.category("views").add("cyllo_todo_list", todoListView);
