/** @odoo-module **/
import { useService } from "@web/core/utils/hooks";
import { Component, onMounted, useState, onWillUpdateProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { StickyNoteDrawingDialog } from "./sticky_note_drawing_dialog";
import { StickyNoteImageViewer } from "./sticky_note_image_viewer";
const { useRef } = owl;
export class StickyNoteCreate extends Component {
    /**
     * @extends Component
    */
    setup() {
        this.orm = useService("orm");
        this.notificationService = useService("notification");
        this.title = useRef("noteTitle")
        this.description = useRef("noteDescription")
        this.pallet = useRef("colorRef")
        this.imageInput = useRef("imageInputRef")
        this.state = useState({
            note_color : "rgb(253, 220, 180)",
            showChecklist: this.props.startWithChecklist || false,
            checklistItems: this.props.startWithChecklist ? [{ text: '', done: false }] : [],
            drawing: null,
            showDrawingDialog: this.props.startWithDrawing || false,
            images: [],
            showImageViewer: false,
            viewerIndex: 0,
        });
        // Bind drawing callbacks so `this` is preserved when passed as OWL props
        this.onSaveDrawing = this.onSaveDrawing.bind(this);
        this.closeDrawingDialog = this.closeDrawingDialog.bind(this);
        this.closeImageViewer = this.closeImageViewer.bind(this);
        super.setup(...arguments);
        /**
        * Function executed when the component is mounted.
        */
        onMounted(() => {
            if (this.title.el) this.title.el.value = this.props.title || '';
            if (this.description.el) this.description.el.value = this.props.description || '';
            if (this.pallet.el) this.pallet.el.value = this.props.colour ||'';
            this.state.note_color = this.props.colour || this.state.note_color;

            const childrenArray = [...this.pallet.el.children];
            childrenArray.forEach((item) => {
                if (item.style.backgroundColor === this.state.note_color) {
                    item.classList.add('select');
                } else {
                    item.classList.remove('select');
                }
            });
        });

        onWillUpdateProps(async (nextProps) => {
            if (this.title.el) this.title.el.value = nextProps.title || '';
            if (this.description.el) this.description.el.value = nextProps.description || '';
            if (this.pallet.el) this.pallet.el.value = nextProps.colour ||'';
            this.state.note_color = nextProps.colour || this.state.note_color;
            const childrenArray = [...this.pallet.el.children];
            childrenArray.forEach((item) => {
                if (item.style.backgroundColor === this.state.note_color) {
                    item.classList.add('select');
                } else {
                    item.classList.remove('select');
                }
            });
        });
    }

    click_pallet(ev) {
        // Handles click events on a pallet element and adds or removes the 'select' class for choosing the color
        const childrenArray = [...this.pallet.el.children];
        childrenArray.forEach((item) => {
            if (item.contains(ev.target)) {
                item.classList.add('select');
            }
            if (!item.contains(ev.target)) {
                item.classList.remove('select');
            }
        });
        const selectedColorElement = childrenArray.find(item => item.classList.contains('select'));
        if (selectedColorElement) {
            this.state.note_color = String(selectedColorElement.style.backgroundColor);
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
            // Focus the newly added input after render
            setTimeout(() => {
                const rows = this.__owl__.bdom?.el?.querySelectorAll('.checklist-input');
                if (rows && rows[index + 1]) rows[index + 1].focus();
            }, 50);
        } else if (ev.key === 'Backspace' && this.state.checklistItems[index].text === '' && this.state.checklistItems.length > 1) {
            ev.preventDefault();
            this.state.checklistItems.splice(index, 1);
        }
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

    async _note_save (ev) {
        // saves a note with the provided title and description.
        var today = new Date();
        var userTimeZoneOffset = today.getTimezoneOffset();
        var userDate = today.getFullYear() + '-' + String(today.getMonth() + 1).padStart(2, '0') + '-' + String(today.getDate()).padStart(2, '0');
        var userTime = String(today.getHours()).padStart(2, '0') + ':' + String(today.getMinutes()).padStart(2, '0') + ':' + String(today.getSeconds()).padStart(2, '0');
        var userDateTimeFormatted = userDate + ' ' + userTime;
        const title = this.title.el ? this.title.el.value : '';
        const description = this.description.el ? this.description.el.value : '';
        const validChecklist = this.state.checklistItems.filter(i => i.text.trim() !== '');
        if (title.trim() === '' && description.trim() === '' && validChecklist.length === 0
            && !this.state.drawing && this.state.images.length === 0) {
            this._note_cancel();
            return;
        }
        var args = {
            title: title,
            description: description,
            colour: this.state.note_color,
            create_date : userDateTimeFormatted,
            checklist: validChecklist.length > 0 ? JSON.stringify(validChecklist) : false,
            drawing: this.state.drawing || false,
            images: this.state.images.length > 0 ? JSON.stringify(this.state.images) : false,
        }
        var datas = await this.orm.call("sticky.note","create",[args],);
        args['id'] = datas
        this.env.bus.trigger("note_updates", args);
    }

    async _note_cancel(ev){
        this.env.bus.trigger("close_create");
    }

    onKeydown(ev) {
        // Handles the 'keydown' event and triggers a function for saving the note
        if (ev.key === 'Enter') {
            this._note_save();
        }
    }
}
StickyNoteCreate.template = "StickyNotesCreate";
StickyNoteCreate.components = { StickyNoteDrawingDialog, StickyNoteImageViewer };
StickyNoteCreate.props = {
    title: { type: String, optional: true },
    description: { type: String, optional: true },
    colour: { type: String, optional: true },
    startWithChecklist: { type: Boolean, optional: true },
    startWithDrawing: { type: Boolean, optional: true },
};