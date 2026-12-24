"use strict";
/*************************************************************************
 * Auto-language redirect
 * -----------------------------------------------------------------------
 *  ▸ The language chosen last (aaLangPref, see language-switch.ts) wins
 *  ▸ First visit → language of the browser; a link to a translated page stays there
 *  ▸ English if the site does not have that language
 *  ▸ Skip redirect when already on the correct language
 ************************************************************************/
(() => {
    // Languages of the site. English lives at “/”, each other language at “/<code>/”.
    // Add a language only when its pages exist, e.g. "zh" together with /zh/.
    const LANGUAGES = ["en", "de"];
    const offered = (tag) => LANGUAGES.find(lang => lang === tag?.toLowerCase().split("-")[0]);
    const barePath = location.pathname.replace(/^\/[a-z]{2}(?=\/|$)/i, "") || "/";
    const here = barePath === location.pathname ? "en" : location.pathname.split("/")[1];
    // The receiving page saves this deliberate choice in language-switch.js.
    if (new URLSearchParams(location.search).get("aaLang") === here)
        return;
    let stored;
    try {
        stored = offered(localStorage.getItem("aaLangPref"));
    }
    catch { /* storage disabled */ }
    const browser = offered(navigator.language ?? null);
    if (!stored) {
        // Someone followed a link to a translated page: keep it, and store nothing against it.
        if (here !== "en")
            return;
        // Do not store English as a stand-in for a future language.
        if (browser) {
            try {
                localStorage.setItem("aaLangPref", browser);
            }
            catch { /* storage disabled */ }
        }
        if (location.pathname !== "/" && !/^\/(events|development|meet)(?:\.html)?$/.test(barePath))
            return;
    }
    const lang = stored ?? browser ?? "en";
    const target = lang === "en" ? barePath : `/${lang}${barePath}`;
    if (target !== location.pathname)
        location.replace(target + location.search + location.hash);
})();
