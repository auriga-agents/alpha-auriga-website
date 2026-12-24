"use strict";
// A language choice must also work on middle click, “open in new tab”, and
// with scripts disabled. Follow a real link. Save the choice on arrival,
// not on the click in the original tab. Never interpret a content dropdown.
const current = new URL(location.href);
const language = document.documentElement.lang.split('-')[0];
if (current.searchParams.get('aaLang') === language) {
    try {
        localStorage.setItem("aaLangPref", language);
    }
    catch { /* storage disabled */ }
    current.searchParams.delete('aaLang');
    history.replaceState(history.state, '', current);
}
// Quarto also generates menus for pages without the static overlay. Normalize
// their home links here, keeping shared fragment names on translated pages.
const errorPage = document.querySelector('meta[name="aa-error-page"]');
const bare = current.pathname.replace(/^\/[a-z]{2}(?=\/|$)/i, '') || '/';
for (const icon of document.querySelectorAll('.navbar .bi-globe')) {
    const menu = icon.closest('.dropdown');
    menu?.querySelectorAll('a.dropdown-item').forEach(link => {
        const target = new URL(link.href);
        const code = link.hreflang || target.pathname.split('/').filter(Boolean).at(-1);
        if (!code || !/^[a-z]{2}$/.test(code))
            return;
        target.pathname = (code === 'en' ? '' : `/${code}`) + (errorPage ? '/' : bare);
        target.searchParams.set('aaLang', code);
        if (!errorPage)
            target.hash = current.hash;
        link.href = target.href;
    });
}
