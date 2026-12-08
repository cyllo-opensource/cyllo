/** @odoo-module **/
import { registry } from "@web/core/registry";
import { useBus } from "@web/core/utils/hooks";
import { Component, useState } from "@odoo/owl";
import { StickyNotes } from "./sticky_note";

/**
 * Singleton container for StickyNotes mounted ONCE globally in main_components.
 * Prevents multiple systray icon renders from creating duplicate StickyNotes component instances.
 */
export class StickyNotesContainer extends Component {
    setup() {
        super.setup(...arguments);
        this.state = useState({
            isOpen: false,
        });

        useBus(this.env.bus, "toggle_sticky_notes", () => {
            this.state.isOpen = !this.state.isOpen;
            const doc = this.__owl__?.bdom?.parentEl?.ownerDocument || document;
            doc.querySelectorAll('.overlay').forEach(el => el.classList.remove('overlay'));
        });

        useBus(this.env.bus, "close_sticky_notes", () => {
            this.state.isOpen = false;
            const doc = this.__owl__?.bdom?.parentEl?.ownerDocument || document;
            doc.querySelectorAll('.overlay').forEach(el => el.classList.remove('overlay'));
        });
    }
}

StickyNotesContainer.template = "StickyNotesContainer";
StickyNotesContainer.components = { StickyNotes };
registry.category("main_components").add("StickyNotesContainer", { Component: StickyNotesContainer });

export class StickyNotesSystray extends Component {
    setup() {
        super.setup(...arguments);
    }

    sticky_note(ev) {
        this.env.bus.trigger("toggle_sticky_notes");
        const doc = this.__owl__?.bdom?.parentEl?.ownerDocument || document;
        doc.querySelectorAll('.overlay').forEach(el => el.classList.remove('overlay'));
    }
}

StickyNotesSystray.template = "StickyNotesSystray";
StickyNotesSystray.props = {
    nameShow: { type: Boolean, optional: true },
};

export const systrayItem = {
    Component: StickyNotesSystray,
};

registry.category("systray").add("StickyNotesSystray", systrayItem, { sequence: 1000 });