/** @odoo-module **/

import { Component, useState, useRef } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

export class KeywordTagsField extends Component {
    static template = "cyllo_digitization.KeywordTagsField";
    static props = {
        ...standardFieldProps,
        placeholder: { type: String, optional: true },
    };

    setup() {
        this.inputRef = useRef("input");
        this.state = useState({
            inputValue: "",
        });
    }

    get tags() {
        const raw = this.props.record.data[this.props.name];
        if (!raw) {
            return [];
        }
        if (Array.isArray(raw)) {
            return raw;
        }
        if (typeof raw === "string") {
            const trimmed = raw.trim();
            if (trimmed.startsWith("[") && trimmed.endsWith("]")) {
                try {
                    const parsed = JSON.parse(trimmed);
                    if (Array.isArray(parsed)) {
                        return parsed;
                    }
                } catch (err) {
                    console.warn(
                        "[cyllo_digitization] Failed to parse tags JSON, falling back to comma-separated parsing:",
                        trimmed,
                        err
                    );
                }
            }
            return trimmed.split(",").map((t) => t.trim()).filter(Boolean);
        }
        return [];
    }

    async updateTags(newTags) {
        try {
            const seen = new Set();
            const unique = [];
            for (const t of newTags) {
                const clean = String(t).trim();
                const lower = clean.toLowerCase();
                if (clean && !seen.has(lower)) {
                    seen.add(lower);
                    unique.push(clean);
                }
            }
            await this.props.record.update({
                [this.props.name]: JSON.stringify(unique),
            });
        } catch (err) {
            console.error("[cyllo_digitization] Failed to update keyword tags:", err);
        }
    }

    async onKeyDown(ev) {
        if (ev.key === "Enter" || ev.key === ",") {
            ev.preventDefault();
            ev.stopPropagation();
            await this.commitInput();
        } else if (ev.key === "Backspace" && !this.state.inputValue) {
            const current = [...this.tags];
            if (current.length > 0) {
                current.pop();
                await this.updateTags(current);
            }
        }
    }

    async onBlur() {
        await this.commitInput();
    }

    async commitInput() {
        const val = this.state.inputValue.trim();
        if (val) {
            const newItems = val.split(",").map((t) => t.trim()).filter(Boolean);
            const current = [...this.tags, ...newItems];
            this.state.inputValue = "";
            await this.updateTags(current);
        }
    }

    async removeTag(tagToRemove) {
        const current = this.tags.filter(
            (t) => t.toLowerCase() !== String(tagToRemove).toLowerCase()
        );
        await this.updateTags(current);
    }

    onContainerClick(ev) {
        if (ev.target.closest(".cyllo-tag-remove")) {
            return;
        }
        if (this.inputRef && this.inputRef.el) {
            this.inputRef.el.focus();
        }
    }
}

export const keywordTagsField = {
    component: KeywordTagsField,
    supportedTypes: ["char", "text"],
    extractProps: ({ attrs }) => ({
        placeholder: attrs.placeholder,
    }),
};

registry.category("fields").add("keyword_tags", keywordTagsField);
