/** @odoo-module **/
import { useService } from "@web/core/utils/hooks";
import { useRef, useState, Component, onMounted, onWillUpdateProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { StickyNoteDrawingDialog } from "./sticky_note_drawing_dialog";
import { StickyNoteImageViewer } from "./sticky_note_image_viewer";

export class StickyNoteItem extends Component {
    /**
    * @Extends Component
    */
    setup() {
        super.setup(...arguments);
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.notificationService = useService("notification");
        this.pallet = useRef("colorRef")
        this.titleRef = useRef("titleRef");
        this.descRef = useRef("descRef");
        this.imageInput = useRef("imageInputRef")
        this.state = useState({
            edit_color: this.props.colour || "rgb(253, 220, 180)",
            title: this.props.title,
            showChecklist: !!this.props.checklist,
            checklistItems: this._parseChecklist(this.props.checklist),
            drawing: this.props.drawing || null,
            showDrawingDialog: false,
            confirmDelete: false,
            images: this._parseImages(this.props.images),
            showImageViewer: false,
            viewerIndex: 0,
            showDrawingViewer: false,
        });
        // Bind drawing callbacks so `this` is preserved when passed as OWL props
        this.onSaveDrawing = this.onSaveDrawing.bind(this);
        this.closeDrawingDialog = this.closeDrawingDialog.bind(this);
        this.closeImageViewer = this.closeImageViewer.bind(this);
        this.closeDrawingViewer = this.closeDrawingViewer.bind(this);
        onMounted(() => {
            if (this.props.is_edit) {
                this._highlightSelectedColor();
            }
        });
        onWillUpdateProps((nextProps) => {
            this.state.confirmDelete = false;
            this.state.drawing = nextProps.drawing || null;
            const wasEditing = this.props.is_edit;
            const nowEditing = nextProps.is_edit;
            if (wasEditing && !nowEditing) {
                this.state.title = nextProps.title;
                this.state.edit_color = nextProps.colour;
                this.state.images = this._parseImages(nextProps.images);
                if (this.titleRef?.el) this.titleRef.el.value = nextProps.title || '';
                if (this.descRef?.el) this.descRef.el.value = nextProps.description || '';
            }

            if (!wasEditing && nowEditing) {
                setTimeout(() => {
                    this._highlightSelectedColor();
                    this.state.title = nextProps.title;
                    this.state.edit_color = nextProps.colour;
                    this.state.checklistItems = this._parseChecklist(nextProps.checklist);
                    this.state.showChecklist = this.state.checklistItems.length > 0;
                    this.state.images = this._parseImages(nextProps.images);
                    if (this.titleRef?.el) this.titleRef.el.value = nextProps.title || '';
                    if (this.descRef?.el) this.descRef.el.value = nextProps.description || '';
                }, 0);
            }
        });

    }

    _highlightSelectedColor() {
        const el = this.pallet?.el;
        if (!el) return;
        const childrenArray = [...el.children];
        const currentColor = this.props.colour?.trim();
        childrenArray.forEach((item) => {
            const bgColor = item.style.backgroundColor?.trim();
            if (bgColor === currentColor) {
                item.classList.add("select");
            } else {
                item.classList.remove("select");
            }
        });
    }

    click_pallet(ev) {
        const childrenArray = [...this.pallet.el.children];
        childrenArray.forEach((item) => {
            if (item.contains(ev.target)) {
                item.classList.add('select');
            } else {
                item.classList.remove('select');
            }
        });
        const selected = childrenArray.find(item => item.classList.contains('select'));
        if (selected) {
            this.state.edit_color = selected.style.backgroundColor;
        }
    }

    _remove(id) {
        this.state.confirmDelete = true;
    }

    _cancelDelete() {
        this.state.confirmDelete = false;
    }

    async _confirmDelete(id) {
        this.state.confirmDelete = false;
        await this.orm.call("sticky.note", "unlink", [id]);
        this.env.bus.trigger("note_remove", id);
    }

    _redock(id) {
        this.env.bus.trigger("note_redock", id);
    }

    _togglePinContext(id) {
        this.env.bus.trigger("note_pin_context_toggle", { id });
    }

    async _item_edit (id) {
        // make readonly false for editing note
        await this.env.bus.trigger("edit_button",{id});
    }

    async _cancel_edit(id) {
        // Trigger bus to clear edit mode
        this.env.bus.trigger("close_save");
    }

    async _pin(id) {
        const new_pinned_state = !this.props.is_pinned;
        await this.orm.call("sticky.note", "edit_note", [{id: id, is_pinned: new_pinned_state}]);
        this.env.bus.trigger("note_pinned", {id: id, is_pinned: new_pinned_state});
    }

    _parseChecklist(raw) {
        if (!raw) return [];
        try { return JSON.parse(raw); } catch (e) { return []; }
    }

    _parseImages(raw) {
        if (!raw) return [];
        try {
            const parsed = JSON.parse(raw);
            return Array.isArray(parsed) ? parsed : [];
        } catch (e) {
            return [];
        }
    }

    _toggleChecklist() {
        this.state.showChecklist = !this.state.showChecklist;
        if (this.state.showChecklist && this.state.checklistItems.length === 0) {
            this.state.checklistItems.push({ text: '', done: false });
        }
    }

    _addCheckItem() {
        this.state.checklistItems.push({ text: '', done: false });
    }

    _toggleCheckItem(index, checked) {
        this.state.checklistItems[index].done = checked;
    }

    _updateCheckItem(index, value) {
        this.state.checklistItems[index].text = value;
    }

    _removeCheckItem(index) {
        this.state.checklistItems.splice(index, 1);
    }

    _checklistKeydown(ev, index) {
        if (ev.key === 'Enter') {
            ev.preventDefault();
            this.state.checklistItems.splice(index + 1, 0, { text: '', done: false });
            setTimeout(() => {
                const rows = this.__owl__.bdom?.el?.querySelectorAll('.checklist-input');
                if (rows && rows[index + 1]) rows[index + 1].focus();
            }, 50);
        } else if (ev.key === 'Backspace' && this.state.checklistItems[index].text === '' && this.state.checklistItems.length > 1) {
            ev.preventDefault();
            this.state.checklistItems.splice(index, 1);
        }
    }

    async _viewToggleCheck(index, checked) {
        // Toggle a checklist item in view mode and persist immediately
        this.state.checklistItems[index].done = checked;
        const validItems = this.state.checklistItems.filter(i => i.text.trim() !== '');
        await this.orm.call("sticky.note", "edit_note", [{
            id: this.props.id,
            checklist: JSON.stringify(validItems),
        }]);
    }

    _checklistProgress() {
        const items = this.state.checklistItems.filter(i => i.text.trim() !== '');
        if (items.length === 0) return 0;
        const done = items.filter(i => i.done).length;
        return Math.round((done / items.length) * 100);
    }

    openDrawingDialog() {
        this.state.showDrawingDialog = true;
    }

    closeDrawingDialog() {
        this.state.showDrawingDialog = false;
    }

    onSaveDrawing(dataUrl) {
        this.state.drawing = dataUrl;
        this.state.showDrawingDialog = false;
    }

    removeDrawing() {
        this.state.drawing = null;
    }

    openDrawingViewer() {
        this.state.showDrawingViewer = true;
    }

    closeDrawingViewer() {
        this.state.showDrawingViewer = false;
    }

    triggerImagePicker() {
        this.imageInput.el?.click();
    }

    onImagesSelected(ev) {
        const files = [...(ev.target.files || [])];
        files.forEach((file) => {
            const reader = new FileReader();
            reader.onload = () => {
                this.state.images.push({ name: file.name, data: reader.result });
            };
            reader.readAsDataURL(file);
        });
        ev.target.value = "";  // allow re-selecting the same file later
    }

    removeImage(index) {
        this.state.images.splice(index, 1);
    }

    openImageViewer(index) {
        this.state.viewerIndex = index;
        this.state.showImageViewer = true;
    }

    closeImageViewer() {
        this.state.showImageViewer = false;
    }

    async _item_save(id) {
        // edits a note by triggering an event with updated information.
        var today = new Date();
        var userTimeZoneOffset = today.getTimezoneOffset();
        var utcTime = today.getTime() + (userTimeZoneOffset * 60 * 1000);
        var userDateTime = new Date(utcTime);
        var userDate = today.getFullYear() + '-' + String(today.getMonth() + 1).padStart(2, '0') + '-' + String(today.getDate()).padStart(2, '0');
        var userTime = String(today.getHours()).padStart(2, '0') + ':' + String(today.getMinutes()).padStart(2, '0') + ':' + String(today.getSeconds()).padStart(2, '0');
        var userDateTimeFormatted = userDate + ' ' + userTime;

        const updatedTitle = this.titleRef.el ? this.titleRef.el.value : '';
        const updatedDescription = this.descRef.el ? this.descRef.el.value : '';
        const updatedColor = this.state.edit_color;
        const validChecklist = this.state.checklistItems.filter(i => i.text.trim() !== '');

        if (updatedTitle.trim() === '' && updatedDescription.trim() === '' && validChecklist.length === 0
            && !this.state.drawing && this.state.images.length === 0) {
            this._cancel_edit(id);
            return;
        }
        var args = {
            title: updatedTitle,
            description: updatedDescription,
            colour: updatedColor,
            create_date: userDateTimeFormatted,
            checklist: validChecklist.length > 0 ? JSON.stringify(validChecklist) : false,
            drawing: this.state.drawing || false,
            images: this.state.images.length > 0 ? JSON.stringify(this.state.images) : false,
        }
        args['id'] = id
        await this.orm.call("sticky.note", "edit_note", [args]);
        this.env.bus.trigger("note_edit", args)
        this.env.bus.trigger("close_save")
    }

    _formatDate(rawDate) {
        if (!rawDate) return '';
        try {
            const d = new Date(rawDate);
            const months = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
            const month = months[d.getMonth()];
            const day = d.getDate();
            const year = d.getFullYear();
            let hours = d.getHours();
            const minutes = String(d.getMinutes()).padStart(2, '0');
            const ampm = hours >= 12 ? 'PM' : 'AM';
            hours = hours % 12 || 12;
            return `${month} ${day}, ${year} · ${hours}:${minutes} ${ampm}`;
        } catch (e) {
            return rawDate;
        }
    }
}
StickyNoteItem.template = "StickyNotesItem";
StickyNoteItem.components = { StickyNoteDrawingDialog, StickyNoteImageViewer };
StickyNoteItem.props = {
    id: { type: Number },
    title: { type: String, optional: true },
    description: { type: String, optional: true },
    create_date: { optional: true },
    colour: { type: String, optional: true },
    checklist: { optional: true },
    drawing: { optional: true },
    images: { optional: true },
    is_pinned: { type: Boolean, optional: true },
    is_edit: { type: Boolean, optional: true },
    show_remove: { type: Boolean, optional: true },
    is_floating: { type: Boolean, optional: true },
    pin_scope: { optional: true },
};