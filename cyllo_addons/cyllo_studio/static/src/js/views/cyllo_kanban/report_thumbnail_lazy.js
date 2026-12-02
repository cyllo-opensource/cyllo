/** @odoo-module **/

/**
 * Lazy report & email template thumbnail generation.
 *
 * The report kanban (ir.actions.report) and email template kanban (mail.template),
 * both using js_class="n_kanban", show a placeholder image until their thumbnail
 * field is set. Generating a thumbnail requires rendering and converting server-side,
 * which is expensive. Instead of generating every missing thumbnail up front,
 * this patches KanbanRecord so each card only requests its thumbnail once it
 * actually scrolls into view, and never asks again in the same session if generation
 * fails or has no sample records.
 */
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { KanbanRecord } from "@web/views/kanban/kanban_record";
import { onMounted, onWillUnmount } from "@odoo/owl";

const THUMBNAIL_MODELS = {
    "ir.actions.report": {
        field: "report_thumbnail",
        wrapperSelector: ".cyllo_report_thumbnail_wrapper img",
        endpoint: "/cyllo_studio/generate_report_thumbnail",
        getParams: (id) => ({ report_id: id }),
        getImageUrl: (id) => `/web/image/ir.actions.report/${id}/report_thumbnail?unique=${Date.now()}`,
        skipKey: "cyllo_report_thumbnail_skip",
    },
    "mail.template": {
        field: "email_thumbnail",
        wrapperSelector: ".cyllo_email_thumbnail_wrapper img, .cyllo_report_thumbnail_wrapper img",
        endpoint: "/cyllo_studio/generate_email_thumbnail",
        getParams: (id) => ({ template_id: id }),
        getImageUrl: (id) => `/web/image/mail.template/${id}/email_thumbnail?unique=${Date.now()}`,
        skipKey: "cyllo_email_thumbnail_skip",
    },
};

function getSkipSet(skipKey) {
    try {
        return new Set(JSON.parse(sessionStorage.getItem(skipKey) || "[]"));
    } catch {
        return new Set();
    }
}

function addSkip(skipKey, id) {
    const skip = getSkipSet(skipKey);
    skip.add(id);
    sessionStorage.setItem(skipKey, JSON.stringify([...skip]));
}

patch(KanbanRecord.prototype, {
    setup() {
        super.setup();
        const modelConfig = THUMBNAIL_MODELS[this.props.record?.resModel];
        if (!modelConfig) {
            return;
        }
        this.thumbnailRpc = useService("rpc");
        let observer = null;
        onMounted(() => {
            const record = this.props.record;
            const resId = record.resId;
            if (!resId || record.data[modelConfig.field] || getSkipSet(modelConfig.skipKey).has(resId)) {
                return;
            }
            const img = this.rootRef.el?.querySelector(modelConfig.wrapperSelector);
            if (!img) {
                return;
            }
            observer = new IntersectionObserver(
                (entries) => {
                    if (!entries[0].isIntersecting) {
                        return;
                    }
                    observer.disconnect();
                    this.thumbnailRpc(modelConfig.endpoint, modelConfig.getParams(resId))
                        .then((res) => {
                            if (res && res.success) {
                                img.src = modelConfig.getImageUrl(resId);
                            } else {
                                addSkip(modelConfig.skipKey, resId);
                            }
                        })
                        .catch(() => addSkip(modelConfig.skipKey, resId));
                },
                { rootMargin: "150px", threshold: 0.1 }
            );
            observer.observe(this.rootRef.el);
        });
        onWillUnmount(() => observer && observer.disconnect());
    },
});