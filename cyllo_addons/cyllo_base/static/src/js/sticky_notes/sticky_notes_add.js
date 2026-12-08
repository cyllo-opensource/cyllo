/** @odoo-module **/
import { Component } from "@odoo/owl";
export class StickyNoteAdd extends Component {
    /**
    * @extends Component
    */
    setup() {
        super.setup(...arguments);
    }
}
StickyNoteAdd.template = "StickyNotesAdd";
StickyNoteAdd.props = {
    mode: { type: Boolean, optional: true },
    onAddText: { type: Function, optional: true },
    onAddList: { type: Function, optional: true },
    onAddDrawing: { type: Function, optional: true },
};