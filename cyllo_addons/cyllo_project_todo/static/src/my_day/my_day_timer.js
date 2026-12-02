/** @odoo-module **/

import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { Component, onMounted, onWillUnmount, useState } from "@odoo/owl";

// Elapsed work time of a My Day item: it ticks while the item is In Progress
// and shows the frozen total otherwise.
export class MyDayTimer extends Component {
    static template = "cyllo_project_todo.MyDayTimer";
    static props = { ...standardFieldProps };

    setup() {
        this.state = useState({ now: Date.now() });
        onMounted(() => {
            this.interval = setInterval(() => (this.state.now = Date.now()), 1000);
        });
        onWillUnmount(() => clearInterval(this.interval));
    }

    get running() {
        const data = this.props.record.data;
        return Boolean(data.my_day_timer_start) && data.my_day_stage === "in_progress";
    }

    get seconds() {
        const data = this.props.record.data;
        let total = data.my_day_time_spent || 0;
        if (this.running) {
            total += Math.max(0, Math.floor((this.state.now - data.my_day_timer_start.toMillis()) / 1000));
        }
        return total;
    }

    get formatted() {
        const total = this.seconds;
        const pad = (n) => String(n).padStart(2, "0");
        return `${pad(Math.floor(total / 3600))}:${pad(Math.floor((total % 3600) / 60))}:${pad(total % 60)}`;
    }
}

registry.category("fields").add("my_day_timer", {
    component: MyDayTimer,
    displayName: "My Day Timer",
    supportedTypes: ["integer"],
});
