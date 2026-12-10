/** @odoo-module **/
import { loadJS } from "@web/core/assets";

// The Twilio Voice SDK (2.0.1, ~330 KB) used to be a CDN file loaded on every
// backend page. It is now a pinned copy in this module, loaded the first time a
// call device is created.
const TWILIO_SDK_URL = "/cyllo_twilio_voice_call/static/lib/twilio-voice-sdk-2.0.1/twilio.min.js";

export function loadTwilioSdk() {
    if (window.Twilio && window.Twilio.Device) {
        return Promise.resolve();
    }
    return loadJS(TWILIO_SDK_URL);
}
