/*************************************************************************
 * Stored settings and cookie consent
 * -----------------------------------------------------------------------
 * ▸ STORED_ENTRIES is the only list of what the site stores in the browser.
 *   Add a new setting there: the cookie notice and the preferences show it.
 * ▸ Works with Quarto’s “express” banner: cookie name `cookie_consent_level`
 * ▸ Keep this file free of imports: self-contained pages embed it.
 ************************************************************************/

export const CONSENT = {
  STRICTLY_NECESSARY: "strictly-necessary",
  FUNCTIONALITY: "functionality",
  TRACKING: "tracking",
  TARGETING: "targeting"
} as const

export type ConsentLevel = typeof CONSENT[keyof typeof CONSENT]

/*───── What the site stores ───────────────────────────────────────────*/

export interface StoredEntry {
  id: string
  where: "local" | "session" | "cookie"
  keys: string[]
  // STRICTLY_NECESSARY means: stored without asking
  level: ConsentLevel
  // The site no longer creates it, but the browser of an earlier visitor can still hold it.
  // Remove this mark when a page creates the entry again.
  leftover?: true
  // Name and description for each language
  text: { en: [string, string], [lang: string]: [string, string] }
}

export const STORED_ENTRIES: StoredEntry[] = [
  {
    id: "language", where: "local", keys: ["aaLangPref"], level: CONSENT.STRICTLY_NECESSARY,
    text: {
      en: ["Language", "The language you chose last. On your first visit, the language of your browser."],
      de: ["Sprache", "Die zuletzt gewählte Sprache. Beim ersten Besuch die Sprache Ihres Browsers."]
    }
  },
  {
    id: "chat-history", where: "local", keys: ["aaChatHistory_v1"], level: CONSENT.FUNCTIONALITY,
    text: {
      en: ["Chat history", "The last messages of your chat with the project assistant, 25 at most."],
      de: ["Chatverlauf", "Die letzten Nachrichten Ihres Chats mit dem Projektassistenten, höchstens 25."]
    }
  },
  {
    id: "cookie-choice", where: "cookie", keys: ["cookie_consent_level", "cookie_consent_user_accepted"],
    level: CONSENT.STRICTLY_NECESSARY,
    text: {
      en: ["Cookie choice", "The kinds of cookies you allow. Before you choose, only the necessary ones. Kept for 62 days."],
      de: ["Cookie-Auswahl", "Die Arten von Cookies, die Sie erlauben. Vor Ihrer Auswahl nur die notwendigen. Bleibt 62 Tage gespeichert."]
    }
  },
  {
    id: "consent-id", where: "cookie", keys: ["cookie_consent_user_consent_token"], level: CONSENT.STRICTLY_NECESSARY,
    text: {
      en: ["Random ID of the cookie notice", "Created when you answer the notice. The site does not evaluate it. Kept for up to ten years."],
      de: ["Zufallskennung des Cookie-Hinweises", "Entsteht, wenn Sie den Hinweis beantworten. Die Website wertet sie nicht aus. Bleibt bis zu zehn Jahre gespeichert."]
    }
  },
  {
    id: "visitor-id", where: "local", keys: ["aaFid"], level: CONSENT.STRICTLY_NECESSARY, leftover: true,
    text: {
      en: ["Random ID of the survey and the discussion", "From earlier use. It was created when you opened one of these pages, and it was sent with your answers and posts."],
      de: ["Zufallskennung von Umfrage und Diskussion", "Aus früherer Nutzung. Sie entstand beim Öffnen einer dieser Seiten und wurde mit Ihren Antworten und Beiträgen gesendet."]
    }
  },
  {
    id: "tabs", where: "local", keys: ["quarto-persistent-tabsets-data"], level: CONSENT.STRICTLY_NECESSARY,
    text: {
      en: ["Selected tabs", "The page software creates this entry on every page. It is empty at present."],
      de: ["Auswahl der Reiter", "Die Seitensoftware legt diesen Eintrag auf jeder Seite an. Er ist zurzeit leer."]
    }
  },
  {
    id: "color-scheme", where: "local", keys: ["quarto-color-scheme"], level: CONSENT.STRICTLY_NECESSARY,
    text: {
      en: ["Color scheme (light or dark)", "Your choice on the page with the project concept."],
      de: ["Farbschema (hell oder dunkel)", "Ihre Auswahl auf der Seite mit dem Projektkonzept."]
    }
  },
  {
    id: "slide-position", where: "session", keys: ["reveal-scroll-top", "reveal-scroll-origin"],
    level: CONSENT.STRICTLY_NECESSARY,
    text: {
      en: ["Position in the presentation", "Where you are in the scroll view, until you close the tab."],
      de: ["Position in der Präsentation", "Ihre Stelle in der Scroll-Ansicht, bis Sie den Tab schließen."]
    }
  },
  {
    id: "speaker-layout", where: "local", keys: ["reveal-speaker-layout"], level: CONSENT.STRICTLY_NECESSARY,
    text: {
      en: ["Layout of the speaker view", "Your choice in the speaker view of the presentation."],
      de: ["Anordnung der Referentenansicht", "Ihre Auswahl in der Referentenansicht der Präsentation."]
    }
  }
]

/*───── Read and delete ────────────────────────────────────────────────*/

/** Sent on `document` after a deletion; `detail` is the ID of the entry. */
export const ENTRY_DELETED = "aa-entry-deleted"

const readCookie = (name: string): string | undefined =>
  document.cookie.split("; ").find(c => c.startsWith(`${name}=`))?.slice(name.length + 1)

const storage = (entry: StoredEntry): Storage =>
  entry.where === "local" ? localStorage : sessionStorage

/**
 * Return true when the given consent level has been granted.
 */
export function hasCookieConsent(level: ConsentLevel = CONSENT.FUNCTIONALITY): boolean {
  try {
    const prefs = JSON.parse(decodeURIComponent(readCookie("cookie_consent_level") ?? "")) as Record<string, unknown>
    return Boolean(prefs[level])
  } catch {
    // Missing or malformed cookie → treat as no consent
    return false
  }
}

// undefined: the browser blocks the access
function stored(entry: StoredEntry): boolean | undefined {
  try {
    return entry.keys.some(key =>
      (entry.where === "cookie" ? readCookie(key) : storage(entry).getItem(key)) != null)
  } catch {
    return undefined
  }
}

export const isStored = (entry: StoredEntry): boolean => stored(entry) === true

const isBlocked = (entry: StoredEntry): boolean => stored(entry) === undefined

const isOptional = (entry: StoredEntry): boolean => entry.level !== CONSENT.STRICTLY_NECESSARY

// Return true when it worked. An error must not stop the deletion of the other entries.
function attempt(run: () => void): boolean {
  try {
    run()
    return true
  } catch {
    return false
  }
}

function remove(entry: StoredEntry): boolean {
  const done = entry.keys.map(key => attempt(() => {
    if (entry.where === "cookie") document.cookie = `${key}=; Max-Age=0; path=/; SameSite=Strict`
    else storage(entry).removeItem(key)
  }))
  if (done.includes(false) || stored(entry) !== false) return false
  document.dispatchEvent(new CustomEvent(ENTRY_DELETED, {detail: entry.id}))
  return true
}

/**
 * Delete these entries and leave the others alone. Return those that could not be deleted.
 * Without the cookie choice there is no consent: the entries that need it go too.
 */
export function deleteEntries(entries: StoredEntry[]): StoredEntry[] {
  const choice = entries.some(entry => entry.id === "cookie-choice")
  const failed = STORED_ENTRIES
    .filter(entry => entries.includes(entry) || choice && isOptional(entry) && stored(entry) !== false)
    .filter(entry => !remove(entry))
  if (choice) showNoticeAgain()
  return failed
}

/** Delete one entry. Return true when it is gone. */
export const deleteEntry = (id: string): boolean => {
  const entries = STORED_ENTRIES.filter(entry => entry.id === id)
  return entries.length > 0 && !deleteEntries(entries).includes(entries[0])
}

/**
 * Delete the stored entries that need a consent which the visitor has withdrawn. Return those that could not be deleted.
 */
export const deleteWithdrawn = (withdrawn: (entry: StoredEntry) => boolean = isOptional): StoredEntry[] =>
  deleteEntries(STORED_ENTRIES.filter(entry => isOptional(entry) && withdrawn(entry) && stored(entry) !== false))

/** Delete all entries. Return those that could not be deleted. */
export const deleteAll = (): StoredEntry[] => deleteEntries(STORED_ENTRIES)

/*───── Cookie notice and preferences ──────────────────────────────────*/

const TEXT = {
  en: {
    notice: (always: string, asked: string, leftover: string) =>
      `This site stores these entries in your browser: ${always}. Only if you allow functionality cookies: ${asked}. ${leftover} ` +
      "You can delete each entry in the cookie preferences. The site stores nothing for advertising or for the analysis of visits.",
    intro: "This list shows what this site has stored in your browser. You can delete each entry.",
    outro: "If you delete the cookie choice, the site also deletes the chat history and shows the cookie notice again.",
    levels: {
      [CONSENT.STRICTLY_NECESSARY]: "The site stores these entries without asking. You can delete each of them under “Your privacy”.",
      [CONSENT.FUNCTIONALITY]: "It does so only if you allow it here. If you switch it off, the site deletes the chat history at once, " +
        "also in other open tabs. It does the same if you decline in the cookie notice or delete the cookie choice.",
      [CONSENT.TRACKING]: "It does not analyze your visits, even if you allow this kind.",
      [CONSENT.TARGETING]: "It shows no advertising, even if you allow this kind."
    },
    more: "The page “About” has the privacy notice and a contact address.",
    title: "Stored in this browser",
    none: "Nothing is stored.",
    remove: "Delete",
    removeAll: "Delete all",
    removed: (name: string) => `Deleted: ${name}.`,
    removedAll: "All entries deleted.",
    failed: (name: string) => `Not deleted: ${name}.`,
    noticeBack: "The cookie notice is back.",
    noticeLater: "The cookie notice comes back on the next page.",
    blocked: "Your browser blocks access to its storage. The site cannot see or delete all entries.",
    leftover: (names: string) => `From earlier use, your browser may still hold: ${names}.`,
    level: (names: string) => `This site stores here: ${names}.`,
    levelNone: "This site stores nothing here.",
    inSentence: (name: string) => name[0].toLowerCase() + name.slice(1)
  },
  de: {
    notice: (always: string, asked: string, leftover: string) =>
      `Diese Website speichert in Ihrem Browser: ${always}. Nur wenn Sie Funktions-Cookies erlauben: ${asked}. ${leftover} ` +
      "In den Cookie-Einstellungen können Sie jeden Eintrag löschen. Für Werbung oder zur Auswertung von Besuchen speichert die Website nichts.",
    intro: "Diese Liste zeigt, was diese Website in Ihrem Browser gespeichert hat. Sie können jeden Eintrag löschen.",
    outro: "Wenn Sie die Cookie-Auswahl löschen, löscht die Website auch den Chatverlauf und zeigt den Cookie-Hinweis wieder.",
    levels: {
      [CONSENT.STRICTLY_NECESSARY]: "Diese Einträge speichert die Website, ohne zu fragen. Sie können jeden davon unter „Ihre Privatsphäre“ löschen.",
      [CONSENT.FUNCTIONALITY]: "Das geschieht nur, wenn Sie es hier erlauben. Wenn Sie es ausschalten, löscht die Website den Chatverlauf sofort, " +
        "auch in anderen offenen Tabs. Das Gleiche geschieht, wenn Sie im Cookie-Hinweis ablehnen oder die Cookie-Auswahl löschen.",
      [CONSENT.TRACKING]: "Sie wertet Ihre Besuche nicht aus, auch wenn Sie diese Art erlauben.",
      [CONSENT.TARGETING]: "Sie zeigt keine Werbung, auch wenn Sie diese Art erlauben."
    },
    more: "Auf der Seite „Über“ finden Sie den Datenschutzhinweis und eine Kontaktadresse.",
    title: "In diesem Browser gespeichert",
    none: "Es ist nichts gespeichert.",
    remove: "Löschen",
    removeAll: "Alles löschen",
    removed: (name: string) => `Gelöscht: ${name}.`,
    removedAll: "Alle Einträge gelöscht.",
    failed: (name: string) => `Nicht gelöscht: ${name}.`,
    noticeBack: "Der Cookie-Hinweis ist wieder da.",
    noticeLater: "Der Cookie-Hinweis kommt auf der nächsten Seite wieder.",
    blocked: "Ihr Browser sperrt den Zugriff auf seinen Speicher. Die Website kann nicht alle Einträge sehen oder löschen.",
    leftover: (names: string) => `Aus früherer Nutzung kann noch gespeichert sein: ${names}.`,
    level: (names: string) => `Diese Website speichert hier: ${names}.`,
    levelNone: "Diese Website speichert hier nichts.",
    inSentence: (name: string) => name
  }
}

type Lang = keyof typeof TEXT

// The parts of Quarto’s consent script that a deleted choice has to reset
interface ConsentScript {
  i18n: { $t(group: string, key: string): string }
  userConsent: { userAccepted: boolean, acceptedLevels: Record<string, boolean> }
  noticeBannerContainer: { noticeBanner: HTMLElement | null, initNoticeBanner(): void }
}

const consentScript = (): ConsentScript | undefined =>
  (globalThis as { cookieconsent?: { cookieConsentObject?: ConsentScript } }).cookieconsent?.cookieConsentObject

const known = (lang?: string): Lang | undefined =>
  Object.keys(TEXT).find(l => l === lang?.slice(0, 2)) as Lang | undefined

const pageLang = (): Lang => known(document.documentElement.lang) ?? "en"

const nameOf = (entry: StoredEntry, lang: Lang): string => (entry.text[lang] ?? entry.text.en)[0]

const namesAt = (level: ConsentLevel, lang: Lang): string =>
  STORED_ENTRIES.filter(e => e.level === level && !e.leftover).map(e => TEXT[lang].inSentence(nameOf(e, lang))).join(", ")

// A sentence about entries that the site no longer creates, or nothing
function leftoverAt(lang: Lang, level?: ConsentLevel): string {
  const names = STORED_ENTRIES.filter(e => e.leftover && (!level || e.level === level))
    .map(e => TEXT[lang].inSentence(nameOf(e, lang))).join(", ")
  return names && TEXT[lang].leftover(names)
}

function make<K extends keyof HTMLElementTagNameMap>(tag: K, className = "", text = ""): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag)
  if (className) el.className = className
  el.textContent = text
  return el
}

// The script belongs to Quarto and can change: do as much as possible.
// Without it the notice comes back on the next page, because the cookie is gone.
function showNoticeAgain(): void {
  const script = consentScript()
  if (!script) return
  attempt(() => { script.userConsent.userAccepted = false })
  for (const level of Object.values(CONSENT)) {
    attempt(() => { script.userConsent.acceptedLevels[level] = level === CONSENT.STRICTLY_NECESSARY })
    if (level === CONSENT.STRICTLY_NECESSARY) continue
    // Switches in an open preferences dialog
    attempt(() => {
      const box = document.querySelector<HTMLInputElement>(`#termsfeed-com---preferences-center input[id="${level}"]`)
      if (!box) return
      box.checked = false
      box.setAttribute("aria-checked", "false")
      const label = document.getElementById(`${level}_label`)
      if (label) label.textContent = script.i18n.$t("i18n", "inactive")
    })
  }
  attempt(() => {
    const banner = script.noticeBannerContainer
    if (banner.noticeBanner) banner.noticeBanner.classList.remove("termsfeed-com---is-hidden")
    else banner.initNoticeBanner()
  })
}

const noticeIsVisible = (): boolean =>
  document.querySelector("#termsfeed-com---nb:not(.termsfeed-com---is-hidden)") !== null

/**
 * Delete entries and say what happened to them.
 */
function deleteAndReport(entries: StoredEntry[], lang: Lang): string {
  const text = TEXT[lang]
  const names = (list: StoredEntry[]) => list.map(entry => nameOf(entry, lang)).join(", ")
  const before = STORED_ENTRIES.filter(isStored)
  const failed = deleteEntries(entries)
  const gone = before.filter(entry => stored(entry) === false)
  const report: string[] = []
  if (entries === STORED_ENTRIES && !failed.length) report.push(text.removedAll)
  else if (gone.length) report.push(text.removed(names(gone)))
  if (failed.length) report.push(text.failed(names(failed)))
  // Another tab was faster
  if (!report.length && entries.length) report.push(text.removed(names(entries)))
  if (entries.some(entry => entry.id === "cookie-choice" && !failed.includes(entry)))
    report.push(noticeIsVisible() ? text.noticeBack : text.noticeLater)
  return report.join(" ")
}

function describeNotice(notice: HTMLElement): void {
  const p = notice.querySelector<HTMLElement>("#cc-nb-text")
  if (!p) return
  const lang = pageLang()
  p.replaceChildren(
    TEXT[lang].notice(namesAt(CONSENT.STRICTLY_NECESSARY, lang), namesAt(CONSENT.FUNCTIONALITY, lang), leftoverAt(lang)),
    ...p.querySelectorAll(":scope > span"))
}

function renderEntries(section: HTMLElement, lang: Lang, message = ""): void {
  const text = TEXT[lang]
  const entries = STORED_ENTRIES.filter(isStored)
  const list = make("ul")

  for (const entry of entries) {
    const [name, description] = entry.text[lang] ?? entry.text.en
    const item = make("li")
    const label = make("div")
    label.append(make("strong", "", name), make("span", "", description), make("code", "", entry.keys.join(", ")))
    const button = make("button", "", text.remove)
    button.type = "button"
    button.dataset.entry = entry.id
    button.setAttribute("aria-label", `${text.remove}: ${name}`)
    button.addEventListener("click", () => {
      const next = entries[entries.indexOf(entry) + 1] ?? entries[entries.indexOf(entry) - 1]
      renderEntries(section, lang, deleteAndReport([entry], lang))
      focusIn(section, next && `[data-entry="${next.id}"]`)
    })
    item.append(label, button)
    list.append(item)
  }

  section.querySelectorAll("ul, .aa-stored-none, .aa-stored-all").forEach(old => old.remove())
  if (STORED_ENTRIES.some(isBlocked)) section.append(make("p", "aa-stored-none", text.blocked))
  else if (!entries.length) section.append(make("p", "aa-stored-none", text.none))
  if (entries.length) {
    const all = make("button", "aa-stored-all", text.removeAll)
    all.type = "button"
    all.addEventListener("click", () => {
      renderEntries(section, lang, deleteAndReport(STORED_ENTRIES, lang))
      focusIn(section)
    })
    section.append(list, all)
  }

  // The status line stays in place, so that screen readers announce the change
  section.querySelector("[role=status]")!.textContent = message
}

// The pressed button is gone: move on to the next one, or to the heading
function focusIn(section: HTMLElement, selector?: string): void {
  (selector && section.querySelector<HTMLElement>(selector) || section.querySelector<HTMLElement>("h3"))?.focus()
}

function describePreferences(dialog: HTMLElement): void {
  const lang = known(dialog.querySelector<HTMLSelectElement>(".cc-pc-head-lang-select")?.value) ?? pageLang()
  const text = TEXT[lang]

  // Own sentences instead of the general ones of the script
  const describe = (id: string, ...nodes: (string | HTMLElement)[]) => {
    const content = dialog.querySelector(`#content_${id}`)
    content?.querySelectorAll(".cc-cp-body-content-entry-text").forEach(p => p.remove())
    content?.querySelector(".cc-cp-body-content-entry-title")?.after(
      ...nodes.map(node => typeof node === "string" ? make("p", "cc-cp-body-content-entry-text", node) : node))
  }

  const section = make("section", "aa-stored")
  const title = make("h3", "cc-cp-body-content-entry-title", text.title)
  title.id = "aa-stored-title"
  title.tabIndex = -1
  section.setAttribute("aria-labelledby", title.id)
  const status = make("p", "aa-stored-status")
  status.setAttribute("role", "status")
  section.append(title, status)
  // The presentation takes the space bar for “next slide”
  section.addEventListener("keydown", evt => {
    if (evt.key === " " || evt.key === "Enter") evt.stopPropagation()
  })
  describe("your_privacy", text.intro, section, text.outro)
  describe("more_information", text.more)
  renderEntries(section, lang)

  for (const level of Object.values(CONSENT)) {
    const names = namesAt(level, lang)
    describe(level, names ? text.level(names) : text.levelNone, `${text.levels[level]} ${leftoverAt(lang, level)}`.trim())
    const box = dialog.querySelector<HTMLInputElement>(`input[id="${level}"]`)
    if (!box || level === CONSENT.STRICTLY_NECESSARY) continue
    const message = make("p", "aa-stored-status")
    message.setAttribute("role", "status")
    box.parentElement?.after(message)
    // The script has saved the new choice by now
    box.addEventListener("change", () => {
      message.textContent = box.checked ? ""
        : deleteAndReport(STORED_ENTRIES.filter(e => e.level === level && stored(e) !== false), lang)
      renderEntries(section, lang)
    })
  }

  // The dialog is built once: read the entries again each time it opens
  document.addEventListener("cc_noticeBannerChangePreferencesPressed", () => {
    if (section.isConnected) renderEntries(section, lang)
  })
}

const STYLE = `
.aa-stored { margin: 1rem 0; }
.aa-stored h3 { margin: 0 0 .5rem; border: 0; padding: 0; color: inherit; }
.aa-stored ul { list-style: none; margin: 0; padding: 0; }
.aa-stored li { display: flex; gap: 1rem; align-items: center; justify-content: space-between; margin: 0; padding: .6rem 0; border-top: 1px solid #ccc; }
.aa-stored li div { min-width: 0; }
.aa-stored strong, .aa-stored span, .aa-stored code { display: block; overflow-wrap: anywhere; }
.aa-stored code { background: none; color: #555; padding: 0; font-size: .8em; white-space: normal; }
.aa-stored button { flex: none; background: #fff; color: #111; border: 1px solid #555; border-radius: 3px; padding: .4rem .8rem; font: inherit; cursor: pointer; }
.aa-stored button:hover { background: #eee; }
.aa-stored button:focus-visible, .aa-stored h3:focus-visible { outline: 3px solid #1a5fb4; outline-offset: 2px; }
.aa-stored .aa-stored-all { margin-top: .75rem; background: #111; color: #fff; }
.aa-stored .aa-stored-all:hover { background: #444; }
.aa-stored-status:not(:empty) { margin: .5rem 0; font-weight: bold; }
.aa-stored-status:empty { margin: 0; }
`

// Quarto’s script adds the notice and the dialog to <body> when it needs them
if (typeof document !== "undefined" && document.body) {
  document.head.append(make("style", "", STYLE))
  const describe = (node: Node) => {
    if (!(node instanceof HTMLElement)) return
    if (node.id === "termsfeed-com---nb") describeNotice(node)
    if (node.id === "termsfeed-com---preferences-center") describePreferences(node)
  }
  document.body.childNodes.forEach(describe)
  new MutationObserver(changes => changes.forEach(change => change.addedNodes.forEach(describe)))
    .observe(document.body, {childList: true})
  // “I decline” in the notice
  document.addEventListener("cc_noticeBannerRejectPressed", () => deleteWithdrawn())
}
