/** @odoo-module **/
import { registry } from "@web/core/registry";

registry.category("web_tour.tours").add("cyllo_ai_helpdesk_suggested_reply", {
    test: true,
    steps: () => [
        {
            content: "Open the suggested reply from the ticket's action bar",
            trigger: ".o_cyllo_sr_item",
            run: "click",
        },
        {
            content: "Write the reply in the draft box",
            trigger: "textarea.sr-draft",
            run: "text We are checking on the issue",
        },
        {
            content: "Insert the draft into a reply",
            trigger: ".modal-footer button.btn-primary:contains('Insert into reply'):enabled",
            run: "click",
        },
        {
            content: "Send the reply from the email composer",
            trigger: "button[name='action_send_mail']:contains('Send')",
            run: "click",
        },
        {
            content: "The sent reply shows in the chatter without reloading",
            trigger: ".o-mail-Message:contains('We are checking on the issue')",
            isCheck: true,
        },
    ],
});
