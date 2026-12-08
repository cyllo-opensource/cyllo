/** @odoo-module **/
import { Component, onWillStart, reactive, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { Dialog } from "@web/core/dialog/dialog";
import { STATIC_ACTIONS_GROUP_NUMBER } from "@web/search/action_menus/action_menus";
import { CogMenuItem } from "@cyllo_base/js/cog_menu_item";

const TICKET_MODEL = "helpdesk.ticket";
const SUGGESTER = "cyllo.ai.reply.suggester";
const CACHE_MS = 10 * 60 * 1000;
const suggestionStore = reactive({});

/**
 * Suggestions for one ticket, shared by the chat card and the full view. A copy
 * younger than CACHE_MS is reused unless ``force`` asks for a fresh one.
 */
async function fetchSuggestions(orm, ticketId, force = false) {
    const cached = suggestionStore[ticketId];
    if (!force && cached && Date.now() - cached.at < CACHE_MS) {
        return cached.data;
    }
    const data = await orm.call(SUGGESTER, "get_suggestions", [ticketId]);
    suggestionStore[ticketId] = { data, at: Date.now() };
    return data;
}

/** Readable message of a failed call. */
function suggestionError(error) {
    return error.data?.message || error.message || _t("The suggestions could not be loaded.");
}

/** The helpdesk ticket open in the current form, if any. */
function ticketRecord(env) {
    const record = env.config?.viewType === "form" && env.cylloAiFormRecord?.();
    return record && record.resModel === TICKET_MODEL ? record : null;
}

/** The email composer action for the ticket, pre-filled with ``draft``. */
function composerAction(orm, ticketId, draft, logId) {
    return orm.call(SUGGESTER, "action_open_composer", [ticketId, draft || "", logId || false]);
}

/** Load new messages into the ticket's chatter, so a sent reply shows at once. */
function refreshChatter(env, ticketId) {
    const threads = env.services["mail.thread"];
    if (threads) {
        threads.fetchNewMessages(threads.getThread(TICKET_MODEL, ticketId));
    }
}

/**
 * Open ``composer`` through the global action service, so it still opens when
 * the calling dialog has closed, and refresh the chatter when it closes.
 */
async function openComposer(env, composer, ticketId) {
    await env.services.action.doAction(composer, { onClose: () => refreshChatter(env, ticketId) });
}

const CONFIDENCE_LABELS = {
    high: _t("High confidence"),
    medium: _t("Medium confidence"),
    low: _t("Low confidence: check the steps"),
};

/**
 * Full view: why each solved ticket matches, how it was fixed, and the whole
 * draft, editable before it goes into the reply composer.
 */
export class SuggestedReplyDialog extends Component {
    static template = "cyllo_ai_helpdesk.SuggestedReplyDialog";
    static components = { Dialog };
    static props = {
        ticketId: Number,
        data: { type: Object, optional: true },
        close: Function,
    };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
        this.state = useState({ loading: true, error: "", data: null, draft: "" });
        onWillStart(() => {
            if (this.props.data) {
                this.setData(this.props.data);
                this.state.loading = false;
            } else {
                this.load(false);
            }
        });
    }

    get title() {
        const ref = this.state.data?.ticket?.ref;
        return ref ? _t("Suggested reply · %s", ref) : _t("Suggested reply");
    }

    get confidenceLabel() {
        return CONFIDENCE_LABELS[this.state.data?.confidence] || "";
    }

    setData(data) {
        this.state.data = data;
        this.state.draft = data.draft || "";
    }

    /** Load the suggestions; ``force`` (the Refresh button) skips the cache. */
    async load(force = true) {
        this.state.loading = true;
        this.state.error = "";
        try {
            this.setData(await fetchSuggestions(this.orm, this.props.ticketId, force));
        } catch (error) {
            this.state.error = suggestionError(error);
        } finally {
            this.state.loading = false;
        }
    }

    /** Open a matched solved ticket. */
    openTicket(match) {
        this.props.close();
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: match.link.res_model,
            res_id: match.link.res_id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    /** Put the (edited) draft in the email composer. */
    async insert() {
        const composer = await composerAction(this.orm, this.props.ticketId, this.state.draft,
            this.state.data?.log_id);
        this.props.close();
        await openComposer(this.env, composer, this.props.ticketId);
    }

    async copy() {
        await browser.navigator.clipboard.writeText(this.state.draft || "");
        this.notification.add(_t("Draft copied."), { type: "success" });
    }
}

/**
 * Card posted in the AI chat: the matched tickets and a preview of the draft.
 * Its expand button opens the full view.
 */
export class SuggestedReplyCard extends Component {
    static template = "cyllo_ai_helpdesk.SuggestedReplyCard";
    static props = {
        ticketId: Number,
        data: { type: Object, optional: true },
        onReady: { type: Function, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.store = useState(suggestionStore);
        this.state = useState({ loading: false, error: "" });
        onWillStart(() => {
            if (!this.props.data) {
                this.load();
            }
        });
    }

    get data() {
        return this.store[this.props.ticketId]?.data || this.props.data || null;
    }

    get savedAt() {
        const data = this.data;
        if (!data || data !== this.props.data || !data.generated_at) {
            return "";
        }
        return formatDateTime(deserializeDateTime(data.generated_at));
    }

    get confidenceLabel() {
        return CONFIDENCE_LABELS[this.data?.confidence] || "";
    }

    /** Load the suggestions and hand them to the chat so the card is saved. */
    async load() {
        this.state.loading = !this.data;
        this.state.error = "";
        try {
            const data = await fetchSuggestions(this.orm, this.props.ticketId);
            const lines = data.matches.map((match) => `${match.ref} · ${match.name}`);
            this.props.onReady?.({
                responseText: [
                    _t("Similar solved tickets for %s:", data.ticket.ref),
                    ...lines,
                    data.draft ? `\n${data.draft}` : data.notice || data.missing_info,
                ].join("\n"),
                props: { ticketId: this.props.ticketId, data },
            });
        } catch (error) {
            this.state.error = suggestionError(error);
        } finally {
            this.state.loading = false;
        }
    }

    expand() {
        if (this.data) {
            this.dialog.add(SuggestedReplyDialog, { ticketId: this.props.ticketId, data: this.data });
        }
    }

    async insert() {
        const composer = await composerAction(this.orm, this.props.ticketId, this.data?.draft,
            this.data?.log_id);
        await openComposer(this.env, composer, this.props.ticketId);
    }
}

registry.category("cyllo_ai.chat_widgets").add("helpdesk_suggested_reply", SuggestedReplyCard);

/** "Suggested reply" entry in the ticket form's top action bar. */
export class SuggestedReplyCogItem extends Component {
    static template = "cyllo_ai_helpdesk.SuggestedReplyCogItem";
    static components = { CogMenuItem };
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.rpc = useService("rpc");
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        const record = ticketRecord(this.env);
        this.record = record ? useState(record) : null;
        this.state = useState({ count: null });
        onWillStart(() => {
            this.loadCount();
        });
    }

    /** True while the ticket is in a closed stage, where no reply is suggested. */
    get isSolved() {
        return Boolean(this.record?.data?.ai_stage_closed);
    }

    /** Number of similar solved tickets for the badge (no AI call). */
    async loadCount() {
        const record = ticketRecord(this.env);
        if (!record || record.isNew || this.isSolved) {
            return;
        }
        try {
            this.state.count = await this.orm.call(SUGGESTER, "get_similar_count", [record.resId]);
        } catch {
            this.state.count = null;
        }
    }

    /** True when the AI chat is configured and shown, so the card can go there. */
    async chatAvailable() {
        try {
            return (await this.rpc("/cyllo/get_ai_widget_enabled")) === "1";
        } catch {
            return false;
        }
    }

    async onClick() {
        const record = ticketRecord(this.env);
        if (!record) {
            return;
        }
        if (record.isNew) {
            this.notification.add(_t("Save the ticket first to get a suggested reply."), {
                type: "warning",
            });
            return;
        }
        if (await this.chatAvailable()) {
            this.env.bus.trigger("CY_AI:PUSH_MESSAGE", {
                open: true,
                persist: true,
                userText: _t("Suggested reply"),
                intro: _t("Similar tickets were solved before:"),
                widget: { key: "helpdesk_suggested_reply", props: { ticketId: record.resId } },
            });
        } else {
            this.dialog.add(SuggestedReplyDialog, { ticketId: record.resId });
        }
    }
}

registry.category("cogMenu").add(
    "cyllo-ai-helpdesk-suggested-reply",
    {
        Component: SuggestedReplyCogItem,
        groupNumber: STATIC_ACTIONS_GROUP_NUMBER,
        isDisplayed: (env) => !env.inDialog && Boolean(ticketRecord(env)),
    },
    { sequence: 6 }
);
