/** @odoo-module **/

/**
 * Patch for FormViewDialog
 *
 * Keeps record-creation dialogs usable while the Studio editor is open.
 *
 * `cyllo_form_view.js` registers the Studio form view as *the* backend form
 * view (`force: true`), so a `FormViewDialog` opened from the canvas -- the
 * "Create and edit..." entry of a Many2one, `get_formview_id` on an existing
 * record -- renders the editing canvas instead of a form: every field carries
 * `cy-studio-readonly` (`pointer-events: none`, see `view_editor/fields/
 * field.css`), empty ones are replaced by a grey placeholder, and the compiler
 * adds the chatter placeholder and the notebook/field "+" hooks. The dialog
 * then cannot be typed into, so the record cannot be created at all.
 *
 * Dialogs are not part of the view being edited, so they are pointed at
 * `n_form`, the plain core form view. This mirrors `select_create_dialog.js`,
 * which already swaps `SelectCreateDialog` over to `n_list` for the same
 * reason.
 *
 * Only while the editor is open: outside Studio this class serves ordinary
 * backend dialogs, which must keep whatever form view the registry holds.
 */
import { FormViewDialog } from "@web/views/view_dialogs/form_view_dialog";
import { patch } from "@web/core/utils/patch";
import { isStudioMode } from "@cyllo_studio/js/root/studio_utils";

patch(FormViewDialog.prototype, {
    /**
     * `viewProps` is a plain object built in `setup`, not a getter, so the
     * view type is swapped once the base setup has filled it in.
     */
    setup() {
        super.setup(...arguments);
        if (isStudioMode()) {
            this.viewProps.type = "n_form";
        }
    },
});
