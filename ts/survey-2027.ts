// The form of the survey: what it shows, checks, hands over and forgets. It sends nothing itself: the page gives it the
// function that sends, and a preview gives it none. All texts and settings come from the page (tools/survey_page.py).

type Part = 'first' | 'second'
type Answers = Record<string, string>
export type Entry = Readonly<{id: string, part: number, language?: string, kind: string, details?: Answers, answers: Answers}>
export type Sent = {result: string, retryAt?: string | number | null}
export type Send = (entry: Entry) => Promise<Sent>

type Settings = {
  language: string, locale: string, timeFormat: Intl.DateTimeFormatOptions, noKind: string, enough: string[],
  finishes: string, returns: string, unclear: string, messages: Record<Part, Record<string, string[]>>, withoutTime: string,
  empty: Record<Part, string>, tooLong: string, sending: string, tried: Record<Part, string>
}
type Field = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement
type Written = HTMLInputElement | HTMLTextAreaElement
type Problem = {group: HTMLElement, text: string}

export const start = (send?: Send) => {
  const root = document.querySelector<HTMLElement>('[data-survey]')!
  const one = <T extends HTMLElement>(selector: string) => root.querySelector<T>(selector)!
  const page = JSON.parse(one('[data-settings]').textContent!) as Settings
  const forms = {first: one<HTMLFormElement>('[data-form=first]'), second: one<HTMLFormElement>('[data-form=second]')}
  const second = one('[data-second]'), more = one('[data-links]'), asked = one('[data-first]')
  const kinds = [...root.querySelectorAll<HTMLElement>('[data-for]')]
  const waiting: Partial<Record<Part, Entry>> = {}
  const refused: Partial<Record<Part, Problem>> = {}
  let kind = page.noKind
  let busy = false

  /*───── Reading the form ─────────────────────────────────────────────*/

  const groups = (within: ParentNode, selector: string) => [...within.querySelectorAll<HTMLElement>(`${selector} [data-question]`)]
  const written = (group: ParentNode) => group.querySelector<Written>('input[type=text], textarea')
  const chosen = (group: ParentNode) => group.querySelector<Field>('input:checked, select')?.value

  const read = (all: HTMLElement[]): Answers => Object.fromEntries(all
    .map(group => [group.dataset.question!, written(group)?.value.trim() || chosen(group)] as const)
    .filter((pair): pair is [string, string] => !!pair[1]))

  const showDetails = () => {
    kind = chosen(asked) || page.noKind
    for (const group of kinds) group.hidden = !group.dataset.for!.split(' ').includes(kind)
  }

  /*───── Messages ─────────────────────────────────────────────────────*/

  const paragraph = (text: string) => {
    const p = document.createElement('p')
    p.textContent = text
    return p
  }

  const linkTo = (target: HTMLElement, text: string) => {
    const p = document.createElement('p'), link = document.createElement('a')
    link.href = `#${target.id}`
    link.textContent = text
    link.addEventListener('click', event => {
      event.preventDefault()
      const field = target.matches('fieldset') ? target.querySelector<HTMLElement>('input, select, textarea') : target
      target.scrollIntoView()
      field!.focus({preventScroll: true})
    })
    p.append(link)
    return p
  }

  const tell = (part: Part, ...content: HTMLElement[]) => {
    const place = one(`[data-said=${part}]`)
    place.replaceChildren(...content)
    place.hidden = false
    place.focus()
  }

  const clear = (part: Part) => {
    delete refused[part]
    one(`[data-said=${part}]`).hidden = true
    for (const error of forms[part].querySelectorAll('.error')) {
      const group = error.closest('fieldset')!
      const field = written(group)
      for (const element of [group, field]) {
        const others = element?.getAttribute('aria-describedby')?.split(' ').filter(id => id !== error.id).join(' ')
        if (others) element!.setAttribute('aria-describedby', others)
        else element?.removeAttribute('aria-describedby')
      }
      field?.removeAttribute('aria-invalid')
      error.remove()
    }
  }

  // The error stands at its question, and the message at the button leads there.
  const refuse = (part: Part, problem: Problem) => {
    const {group, text} = problem
    refused[part] = problem
    const error = paragraph(text), field = written(group)
    error.className = 'error'
    error.id = `${group.id}-error`
    group.querySelector('legend')!.after(error)
    for (const element of [group, field]) element?.setAttribute('aria-describedby', [element.getAttribute('aria-describedby'), error.id].filter(Boolean).join(' '))
    field?.setAttribute('aria-invalid', 'true')
    tell(part, paragraph(text), linkTo(group, group.querySelector('legend')!.textContent!))
  }

  const withTime = (text: string, at: Sent['retryAt']) => {
    if (!text.includes('{time}')) return text
    const time = new Date(at || NaN)
    return isNaN(time.getTime()) ? page.withoutTime : text.replace('{time}', time.toLocaleString(page.locale, page.timeFormat))
  }

  /*───── The way through the page ─────────────────────────────────────*/

  const lock = (part: Part, locked: boolean) => {
    for (const field of forms[part].querySelectorAll<Field | HTMLButtonElement>('fieldset :is(input, select, textarea, button)')) field.disabled = locked
  }

  const finish = (part: Part) => {
    delete waiting[part]
    forms[part].reset()
    forms[part].remove()
    if (part === 'first') second.hidden = false
    else {
      kind = page.noKind
      more.hidden = false
    }
  }

  const goOn = (part: Part, texts: string[]) => {
    finish(part)
    const title = second.querySelector('h2')!
    tell(part, ...texts.map(paragraph), ...(part === 'first' ? [linkTo(title, title.textContent!)] : []))
  }

  const asks = (part: Part) => ({all: groups(forms[part], '[data-answers]'), details: groups(forms[part], '[data-for]:not([hidden])')})

  // Why the form cannot be sent as it is.
  const check = (part: Part): Problem | undefined => {
    const {all, details} = asks(part)
    const long = [...all, ...details].find(group => {
      const field = written(group)
      return field && field.value.length > field.maxLength
    })
    if (long) return {group: long, text: page.tooLong}
    const answers = read(all)
    if (!(part === 'first' ? page.enough : Object.keys(answers)).some(id => id in answers)) return {group: all[0], text: page.empty[part]}
    return
  }

  // An error goes away as soon as its reason is gone. A new one comes only with the next try.
  const review = (part: Part) => {
    const shown = refused[part]
    if (!shown) return
    const now = check(part)
    if (now?.group !== shown.group || now.text !== shown.text) clear(part)
  }

  // The entry, or nothing if the check refuses it.
  const make = (part: Part): Entry | undefined => {
    clear(part)
    const problem = check(part)
    if (problem) {
      refuse(part, problem)
      return
    }
    const {all, details} = asks(part), answers = read(all)
    const id = send ? crypto.randomUUID() : ''
    return part === 'first' ? {id, part: 1, language: page.language, kind, details: read(details), answers} : {id, part: 2, kind, answers}
  }

  const submit = async (part: Part) => {
    if (busy) return
    const entry = waiting[part] || make(part)
    if (!entry) return
    if (!send) {
      goOn(part, [page.tried[part]])
      return
    }
    // The entry is made once. Until it has arrived, each further try hands over this same one, so nobody counts twice.
    waiting[part] = entry
    busy = true
    lock(part, true)
    one(`[data-said=${part}]`).hidden = true
    const progress = one(`[data-progress=${part}]`)
    progress.textContent = page.sending
    let sent: Sent = {result: page.unclear}
    try {
      sent = await send(entry)
    } catch { /* No answer: nobody knows whether it has arrived. */ }
    progress.textContent = ''
    busy = false
    const said = page.messages[part]
    const result = sent.result in said ? sent.result : page.unclear
    const texts = said[result].map(text => withTime(text, sent.retryAt))
    if (result === page.finishes) {
      goOn(part, texts)
      return
    }
    if (result === page.returns) {
      delete waiting[part]
      lock(part, false)
    }
    tell(part, ...texts.map(paragraph))
  }

  /*───── Nothing stays ────────────────────────────────────────────────*/

  // A browser can keep a page that somebody leaves and show it again. Then it is empty.
  const forget = () => {
    for (const part of ['first', 'second'] as const) {
      delete waiting[part]
      forms[part].reset()
      clear(part)
      lock(part, false)
    }
    if (!forms.first.isConnected && forms.second.isConnected) {
      second.hidden = true
      finish('second')
    }
    showDetails()
  }

  /*───── Start ────────────────────────────────────────────────────────*/

  for (const part of ['first', 'second'] as const) {
    forms[part].addEventListener('submit', event => event.preventDefault())
    forms[part].querySelector('[data-send]')!.addEventListener('click', () => void submit(part))
  }
  asked.addEventListener('change', showDetails)
  one('[data-skip]').addEventListener('click', () => {
    if (busy) return
    clear('second')
    finish('second')
    more.querySelector('h2')!.focus()
  })
  for (const group of root.querySelectorAll<HTMLElement>('[data-question]')) {
    const field = written(group), radios = [...group.querySelectorAll<HTMLInputElement>('input[type=radio]')]
    const free = () => radios.forEach(radio => { radio.checked = false })
    group.querySelector('[data-remove]')?.addEventListener('click', () => {
      free()
      radios[0].focus()
    })
    if (!field) continue
    // A text and a choice beside it take each other's place.
    field.addEventListener('input', free)
    for (const radio of radios) radio.addEventListener('change', () => { field.value = '' })
  }
  // After the listeners above, which can change the form themselves
  for (const part of ['first', 'second'] as const) for (const event of ['input', 'change']) forms[part].addEventListener(event, () => review(part))
  addEventListener('pagehide', forget)
  showDetails()
  for (const button of root.querySelectorAll('button')) button.disabled = false
  for (const missing of root.querySelectorAll('[data-missing]')) missing.remove()
}
