"use strict";
/*************************************************************************
 * Auto-language redirect
 * -----------------------------------------------------------------------
 *  ▸ The language chosen last (aaLangPref, see language-switch.ts) wins
 *  ▸ First visit → language of the browser
 *  ▸ English if the site does not have that language
 *  ▸ Skip redirect when already on the correct language
 ************************************************************************/
(() => {
    // Languages of the site. English lives at “/”, each other language at “/<code>/”.
    // Add a language only when its pages exist, e.g. "zh" together with /zh/.
    const LANGUAGES = ["en", "de"];
    const offered = (tag) => LANGUAGES.find(lang => lang === tag?.toLowerCase().split("-")[0]);
    const stored = offered(localStorage.getItem("aaLangPref"));
    const browser = offered(navigator.language ?? null);
    if (!stored) {
        // Do not store English as a stand-in: the visitor gets their language once it exists
        if (browser)
            localStorage.setItem("aaLangPref", browser);
        // A first visit is only redirected from the home page
        if (location.pathname !== "/")
            return;
    }
    const lang = stored ?? browser ?? "en";
    const barePath = location.pathname.replace(/^\/[a-z]{2}(?=\/|$)/i, "") || "/";
    const target = lang === "en" ? barePath : `/${lang}${barePath}`;
    if (target !== location.pathname)
        location.replace(target);
})();
