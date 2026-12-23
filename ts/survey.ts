/*************************************************************************
 *  AI-Consciousness Survey — client-side logic
 *  ----------------------------------------------------------------------
 *  ▸ Loads Choices.js from CDN
 *  ▸ Builds the Nationality, Education, and Profession <select>s
 *  ▸ Handles form submission to Netlify function
 ************************************************************************/

import Choices from "https://cdn.jsdelivr.net/npm/choices.js@11/+esm"

import {keepHighlightVisible, selectInputValue} from "./choices-utils.js"
import {$, errMsgShort, msgFactory} from "./helpers.js"
import {DETECTED_LANG, t} from "./i18n.js"
import {buildClientMeta} from "./meta.js"

type ChoicesJS = typeof Choices.prototype

/* ── Instances ────────────────────────────────────────────────────────*/

let choicesNationality: ChoicesJS | undefined
let choicesEducation: ChoicesJS | undefined
let choicesProfession: ChoicesJS | undefined

/*───── Constants ──────────────────────────────────────────────────────*/

const API = {
  COUNTRIES: DETECTED_LANG === "de" ? "data/countries.de.json" : "data/countries.json",
  EDUCATION: DETECTED_LANG === "de" ? "data/education.de.json" : "data/education.json",
  PROFESSION: DETECTED_LANG === "de" ? "data/profession.de.json" : "data/profession.json",
  SUBMIT: "/.netlify/functions/submit_survey",
}

const Q = {
  form: "#ai-consciousness-survey",
  messages: "#form-messages",
  nationality: "#nationality",
  education: "#education",
  profession: "#profession",
}

/*───── Status helper ──────────────────────────────────────────────────*/

const msg = msgFactory(Q.messages)

/* ── Localized strings (resolved once) ────────────────────────────────*/

const STR = {
  errorLoadCountry: await t("survey.error_load_country"),
  errorLoadEducation: await t("survey.error_load_education"),
  errorLoadProfession: await t("survey.error_load_profession"),
  networkError: await t("survey.network_error"),
  noOptionChosen: await t("survey.no_option_chosen"),
  placeholder: await t("survey.placeholder"),
  searchCountry: await t("survey.search_country"),
  searchEducation: await t("survey.search_education"),
  searchProfession: await t("survey.search_profession"),
  submitting: await t("survey.submitting"),
  thankYou: await t("survey.thank_you"),
}

/* ──  Fetch helper with timeout ───────────────────────────────────────*/

const fetchData = async <T>(url: string): Promise<T> => {
  const ctrl = new AbortController()
  setTimeout(() => ctrl.abort(), 8_000)
  const r = await fetch(url, {signal: ctrl.signal})
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`)
  return await r.json() as T
}

/* ── Generic builder for each <select> ────────────────────────────────*/

type ListEntry = [string, string]

const buildSelect = async (
  endpoint: string,
  select: HTMLSelectElement,
  searchPlaceholder: string
): Promise<ChoicesJS> => {
  const list = await fetchData<ListEntry[]>(endpoint)

  /* native <option>s for accessibility */
  select.innerHTML =
    `<option value="" disabled selected>${STR.placeholder}</option>` +
    list.map(([val, label]) => `<option value="${val}">${label}</option>`).join("")

  const ch = new Choices(select, {
    searchEnabled: true,
    searchPlaceholderValue: searchPlaceholder,
    itemSelectText: "",
    shouldSort: false
  })

  keepHighlightVisible(ch)
  selectInputValue(ch)

  return ch
}

/* ── initialization ───────────────────────────────────────────────────*/

const initSelect = async (selector: string, url: string, hint: string, error: string) => {
  const select = $<HTMLSelectElement>(selector)
  if (!select) return
  try {
    return await buildSelect(url, select, hint)
  } catch (err) {
    console.error(url, err)
    select.replaceChildren(new Option(error, ""))
    msg(error, true)
  }
}

const initSelects = async () => {
  ;[choicesNationality, choicesEducation, choicesProfession] = await Promise.all([
    initSelect(Q.nationality, API.COUNTRIES, STR.searchCountry, STR.errorLoadCountry),
    initSelect(Q.education, API.EDUCATION, STR.searchEducation, STR.errorLoadEducation),
    initSelect(Q.profession, API.PROFESSION, STR.searchProfession, STR.errorLoadProfession)
  ])
}

/*───── Submit handler ─────────────────────────────────────────────────*/

const handleSubmit = async (evt: SubmitEvent) => {
  evt.preventDefault()
  msg(STR.submitting)

  // Verify required selects
  const missing = [
    {el: $(Q.nationality) as HTMLSelectElement, label: "Nationality"},
    {el: $(Q.education) as HTMLSelectElement, label: "Education"},
    {el: $(Q.profession) as HTMLSelectElement, label: "Profession"}
  ].filter(({el}) => !el?.value)

  if (missing.length) {
    missing[0].el?.closest(".choices")?.classList.add("is-open")
    missing[0].el?.closest(".choices")?.querySelector("input")?.focus()

    const human = missing.map(m => m.label).join(", ").replace(/, ([^,]*)$/, " and $1")
    msg(`${STR.noOptionChosen}${human}.`, true)
    return
  }

  // Collect form data
  const fields = Object.fromEntries(
    [...new FormData(evt.target as HTMLFormElement).entries()]
      .map(([k, v]) => (k === "age" && v !== "" ? [k, Number(v)] : [k, v]))
  )

  const payload = {...fields, client: buildClientMeta()}

  try {
    const r = await fetch(API.SUBMIT, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload)
    })

    if (!r.ok) {
      msg(await errMsgShort(r), true)
      console.error("Server response →", r)
      return
    }

    msg(STR.thankYou)

    /* reset form + Choices */
    ;(evt.target as HTMLFormElement).reset()
    choicesNationality?.setChoiceByValue("")
    choicesEducation?.setChoiceByValue("")
    choicesProfession?.setChoiceByValue("")
  } catch (e) {
    console.error("[Submit]", e)
    msg(STR.networkError, true)
  }
}

/*───── Bootstrap when DOM ready ───────────────────────────────────────*/

const bootstrap = async () => {
  await initSelects()
  const form = document.querySelector<HTMLFormElement>(Q.form)
  form?.addEventListener("submit", evt => void handleSubmit(evt))
}

if (document.readyState === "loading")
  document.addEventListener("DOMContentLoaded", () => void bootstrap())
else
  void bootstrap()
