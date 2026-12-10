/** @odoo-module **/
/**
 * On-demand loader for third-party libraries.
 *
 * These libraries used to be listed in `web.assets_backend` as CDN URLs, so every
 * backend page downloaded all of them (about 3.9 MB, 23 files, 6 outside hosts)
 * before the web client could start. They are now pinned copies served from the
 * modules' own `static/lib` folders and loaded only by the screens that use them:
 *
 *     import { loadCylloLibs } from "@cyllo_base/js/cyllo_libs";
 *     onWillStart(() => loadCylloLibs("html2canvas", "jspdf"));
 *
 * Each library is loaded once per page; a library whose global already exists
 * (for instance provided by another module's bundle) is not loaded again; a failed
 * load is forgotten so the next call retries it.
 */
import { loadBundle, loadJS } from "@web/core/assets";
import { registry } from "@web/core/registry";

const LIB = "/cyllo_base/static/lib";

// GPL-licensed libraries are deliberately not copied into the modules (see the
// change log); they are loaded on demand from a pinned, versioned CDN URL.
const DOTLOTTIE_URL =
    "https://cdn.jsdelivr.net/npm/@johanaarstein/dotlottie-player@1.5.23/dist/index.min.js";

/** name -> { present(): boolean, load(): Promise } */
export const CYLLO_LIBS = {
    // Odoo ships Chart.js (4.3.0) + the Luxon adapter as a lazy bundle.
    chartjs: {
        present: () => Boolean(window.Chart),
        load: () => loadBundle("web.chartjs_lib"),
    },
    // Odoo's web_editor ships html2canvas 1.4.1 (the version the CDN served).
    html2canvas: {
        present: () => typeof window.html2canvas === "function",
        load: () => loadJS("/web_editor/static/lib/html2canvas.js"),
    },
    jspdf: {
        present: () => Boolean(window.jspdf && window.jspdf.jsPDF),
        load: () => loadJS(`${LIB}/jspdf-2.5.1/jspdf.umd.min.js`),
    },
    lottie: {
        present: () => Boolean(window.lottie && window.lottie.loadAnimation),
        load: () => loadJS(`${LIB}/lottie-web-5.9.6/lottie.min.js`),
    },
    dotlottie: {
        present: () => Boolean(window.customElements && customElements.get("dotlottie-player")),
        load: () => loadJS(DOTLOTTIE_URL),
    },
    pdfjs: {
        present: () => Boolean(window.pdfjsLib && window.pdfjsLib.GlobalWorkerOptions.workerSrc),
        load: async () => {
            await loadJS(`${LIB}/pdfjs-3.11.174/pdf.min.js`);
            // Without this pdf.js guesses the worker URL from its own script URL;
            // set it explicitly so the matching local worker is always used.
            window.pdfjsLib.GlobalWorkerOptions.workerSrc = `${LIB}/pdfjs-3.11.174/pdf.worker.min.js`;
        },
    },
};

const loading = {};

/**
 * Load one or more libraries from CYLLO_LIBS.
 * @param {...string} names keys of CYLLO_LIBS
 * @returns {Promise<void>}
 */
export function loadCylloLibs(...names) {
    return Promise.all(
        names.map((name) => {
            const lib = CYLLO_LIBS[name];
            if (!lib) {
                return Promise.reject(new Error(`Unknown Cyllo library: ${name}`));
            }
            if (lib.present()) {
                return Promise.resolve();
            }
            if (!loading[name]) {
                loading[name] = Promise.resolve(lib.load()).catch((error) => {
                    delete loading[name]; // let a later call retry
                    throw error;
                });
            }
            return loading[name];
        })
    ).then(() => {});
}

/**
 * `<dotlottie-player>` is a web component used in several templates (AI chat,
 * onboarding, analytics). Custom elements upgrade automatically once defined, so
 * the script is fetched after the web client has started instead of blocking it.
 */
export const cylloDeferredLibsService = {
    start() {
        const later = window.requestIdleCallback || ((cb) => setTimeout(cb, 2000));
        later(() => loadCylloLibs("dotlottie").catch(() => {}));
    },
};

registry.category("services").add("cyllo_deferred_libs", cylloDeferredLibsService);
