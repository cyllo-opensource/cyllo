/** @odoo-module **/
import { Component, useState, useExternalListener } from "@odoo/owl";

/**
 * Full-screen lightbox for viewing images attached to a sticky note,
 * with previous/next navigation when more than one image is attached.
 */
export class StickyNoteImageViewer extends Component {
    setup() {
        super.setup(...arguments);
        this.state = useState({
            index: this.props.startIndex || 0,
        });
        useExternalListener(document, "keydown", (ev) => this.onKeyDown(ev));
    }

    get images() {
        return this.props.images || [];
    }

    get current() {
        return this.images[this.state.index] || null;
    }

    hasMultiple() {
        return this.images.length > 1;
    }

    next(ev) {
        ev?.stopPropagation();
        if (!this.images.length) return;
        this.state.index = (this.state.index + 1) % this.images.length;
    }

    prev(ev) {
        ev?.stopPropagation();
        if (!this.images.length) return;
        this.state.index = (this.state.index - 1 + this.images.length) % this.images.length;
    }

    onKeyDown(ev) {
        if (ev.key === "Escape") {
            this.close();
        } else if (ev.key === "ArrowRight") {
            this.next();
        } else if (ev.key === "ArrowLeft") {
            this.prev();
        }
    }

    close() {
        this.props.close?.();
    }
}

StickyNoteImageViewer.template = "StickyNoteImageViewer";
StickyNoteImageViewer.props = {
    images: { type: Array, optional: true },
    startIndex: { type: Number, optional: true },
    close: { type: Function, optional: true },
};
