/** @odoo-module **/
/**
 * Libraries used only by Cyllo Analytics. They used to be CDN files in
 * `web.assets_backend`, so every backend page downloaded them. They are now pinned
 * copies in cyllo_analytics/static/lib, loaded by the screens that use them.
 * (Kept outside static/src/lib, which the manifest includes wholesale.)
 */
import { loadCSS, loadJS } from "@web/core/assets";

const LIB = "/cyllo_analytics/static/lib";

const LIBS = {
    // regression transform for ECharts (chart type "regressionLineScatter")
    ecstat: {
        present: () => typeof window.ecStat !== "undefined",
        load: () => loadJS(`${LIB}/echarts-stat-1.2.0/ecStat.min.js`),
    },
    // markdown rendering in "Explain with AI"
    markdownit: {
        present: () => typeof window.markdownit === "function",
        load: () => loadJS(`${LIB}/markdown-it-12.2.0/markdown-it.min.js`),
    },
    // presentation maker
    reveal: {
        present: () => typeof window.Reveal !== "undefined",
        load: () =>
            Promise.all([
                loadJS(`${LIB}/reveal-4.1.0/reveal.js`),
                loadCSS(`${LIB}/reveal-4.1.0/reveal.css`),
                loadCSS(`${LIB}/reveal-4.1.0/theme/white.css`),
            ]),
    },
};

const loading = {};

/**
 * Load one or more analytics libraries (once per page; a failed load is retried
 * on the next call).
 * @param {...string} names keys of LIBS
 */
export function loadAnalyticsLibs(...names) {
    return Promise.all(
        names.map((name) => {
            const lib = LIBS[name];
            if (lib.present()) {
                return Promise.resolve();
            }
            if (!loading[name]) {
                loading[name] = lib.load().catch((error) => {
                    delete loading[name];
                    throw error;
                });
            }
            return loading[name];
        })
    ).then(() => {});
}
