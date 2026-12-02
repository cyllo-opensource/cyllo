/** @odoo-module **/
import { Component, useState, onWillUpdateProps } from "@odoo/owl";

/**
 * SelectionFieldValue
 *
 * Component representing a single selection value in a selection field.
 * Handles internal state of the value and notifies parent component on blur.
 *
 * Props:
 *  - value: Initial value of this selection
 *  - index: Index of the selection value in the parent list
 *  - changeValue: Function to call when user finishes editing (on blur)
 *  - deleteValue: Function to call when user deletes this value
 */
export class SelectionFieldValue extends Component {

    setup() {
        this.state = useState({
            value: this.props.value,
        });

        onWillUpdateProps((nextProps) => {
            // Only update local state if the prop value changed externally
            // (e.g., reorder / delete from parent), not from our own blur.
            if (nextProps.value !== this.state.value) {
                this.state.value = nextProps.value;
            }
        });
    }

    onInput(ev) {
        // Update local state on every keystroke (no save yet)
        this.state.value = ev.target.value;
    }

    onBlur() {
        // Notify parent and trigger autoSave only when user clicks away
        this.props.changeValue(this.props.index, this.state.value);
    }

}

SelectionFieldValue.template = "cyllo_studio.SelectionFieldValue"