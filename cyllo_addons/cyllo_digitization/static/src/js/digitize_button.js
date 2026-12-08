/** @odoo-module **/
import { CogMenuItem } from "@cyllo_base/js/cog_menu_item";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";

const { Component, useState, onMounted } = owl;
const cogMenuRegistry = registry.category("cogMenu");

export class DigitizeButton extends Component {
    setup() {
        this.orm = useService('orm');
        this.notification = useService("notification");
        this.dialog = useService("dialog");
        this.action = useService("action");
        this.state = useState({
            max_size: 0,
            isConfiguredModel: false,
            config_id: 0,
        });
        onMounted(async () => {
            await this.updateConfig();
        });
    }

    getActiveContext() {
        return Object.assign(
            {},
            this.env.config?.actionContext || {},
            this.props.context || {},
            this.env.searchModel?.context || {}
        );
    }

    async updateConfig() {
        const resModel = this.env.searchModel?.resModel;
        if (!resModel) {
            this.state.isConfiguredModel = false;
            return null;
        }
        try {
            const activeContext = this.getActiveContext();
            const configuration = await this.orm.call(
                'cyllo.digitize',
                'get_config_for_model',
                [resModel],
                {
                    active_context: activeContext,
                    context: activeContext,
                }
            );
            if (configuration && configuration.id) {
                this.state.max_size = (configuration.max_size || 0) * 1024 * 1024;
                this.state.config_id = configuration.id;
                this.state.isConfiguredModel = true;
                return configuration;
            } else {
                this.state.isConfiguredModel = false;
                this.state.config_id = 0;
                this.state.max_size = 0;
                return null;
            }
        } catch (error) {
            console.warn("[cyllo_digitization] Failed to fetch digitization configuration for model:", resModel, error);
            return null;
        }
    }

    async openFileBrowser() {
        const config = await this.updateConfig();
        if (!this.state.isConfiguredModel || !config) {
            console.warn("[cyllo_digitization] Model is not configured for digitization:", this.env.searchModel?.resModel);
            return;
        }
        const fileInput = document.createElement("input");
        fileInput.type = "file";
        fileInput.accept = ".pdf,.png,.jpg,.jpeg,.webp,.tiff,.bmp,.xlsx,.xls,.csv";
        fileInput.addEventListener('change', async (event) => {
            const file = event.target.files[0];
            if (!file) { return; }
            if (this.state.max_size && file.size > this.state.max_size) {
                const fileSizeMB = (file.size / (1024 * 1024)).toFixed(2);
                const maxLimitMB = (this.state.max_size / (1024 * 1024)).toFixed(2);
                console.warn(
                    `[cyllo_digitization] File size limit exceeded for '${file.name}': ${fileSizeMB} MB exceeds max limit of ${maxLimitMB} MB.`
                );
                this.dialog.add(AlertDialog, {
                    title: _t("File Size Limit Exceeded"),
                    body: _t(
                        "The file size (%s MB) exceeds the maximum allowed limit of %s MB. Please upload a smaller file.",
                        fileSizeMB,
                        maxLimitMB
                    ),
                });
                return;
            }
            await this.processFileUpload(file);
        });
        fileInput.click();
    }

    async processFileUpload(file) {
        try {
            const base64Data = await this.readFileAsBase64(file);
            this.notification.add(_t("Processing document…"), { type: "info" });

            const activeContext = this.getActiveContext();
            const result = await this.orm.call('cyllo.digitize', "digitize", [[]], {
                file_name: file.name,
                file_type: file.type,
                file_data: base64Data,
                config_id: this.state.config_id,
                active_context: activeContext,
                context: activeContext,
            });

            if (!result) {
                console.error("[cyllo_digitization] No response received from server for file:", file.name);
                this.notification.add(_t("No response from server."), { type: "danger" });
                return;
            }

            if (result.status === 'error') {
                console.error("[cyllo_digitization] Digitization failed on server:", result.message || "Unknown error", result);
                this.dialog.add(AlertDialog, {
                    title: _t("Validation Error"),
                    body: result.message || _t("Failed to process document."),
                });
                return;
            }

            // Warn if a potential duplicate was detected
            if (result.duplicate && result.duplicate.found) {
                console.warn("[cyllo_digitization] Potential duplicate record detected:", result.duplicate);
                this.notification.add(
                    _t("Notice: A matching record already exists (%s).", result.duplicate.record_name),
                    { type: "warning" }
                );
            }

            if (result.action) {
                await this.action.doAction(result.action);
            }
        } catch (error) {
            console.error("[cyllo_digitization] Error during document upload and processing:", error);
            const errorMessage = error.data?.message || error.message || _t("Failed to process file.");
            this.dialog.add(AlertDialog, {
                title: _t("Validation Error"),
                body: errorMessage,
            });
        }
    }

    readFileAsBase64(file) {
        return new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => {
                const base64String = reader.result.split(",")[1];
                resolve(base64String);
            };
            reader.onerror = (error) => {
                console.error("[cyllo_digitization] FileReader failed to read file:", file.name, error);
                reject(error);
            };
            reader.readAsDataURL(file);
        });
    }
}

DigitizeButton.template = "cyllo_digitization.DigitizeButton";
DigitizeButton.components = { CogMenuItem };

export const digitizeButtonItem = {
    Component: DigitizeButton,
    groupNumber: 1,
    isDisplayed: async (env) => {
        if (env.config.viewType === "form") {
            return false;
        }
        const userService = env.services?.user || env.model?.user;
        if (!userService?.hasGroup) {
            return false;
        }
        return await userService.hasGroup("cyllo_digitization.group_cyllo_digitize_user");
    },
};

cogMenuRegistry.add("digitize-button", digitizeButtonItem, { sequence: 9 });
