// The form of the survey: what it shows, checks, hands over and forgets. It sends nothing itself: the page gives it the
// function that sends, and a preview gives it none. All texts and settings come from the page (tools/survey_page.py).

type Part = 'first' | 'second'
type Answers = Record<string, string>
export type Entry = Readonly<{id: string, part: number, language?: string, kind: string, details?: Answers, answers: Answers}>
export type Sent = {result: string, retryAt?: string | number | null}
export type Send = (entry: Entry) => Promise<Sent>

type Settings = {
  language: string, locale: string, timeFormat: Intl.DateTimeFormatOptions, noKind: string, enough: string[],
  finishes: string, unlocks: string[], unclear: string, messages: Record<Part, Record<string, string[]>>, withoutTime: Record<string, string>,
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
  const parts = ['first', 'second'] as const
  let kind = page.noKind
  // Counts how often somebody has left the page. What was still on its way then belongs to an earlier stay.
  let stay = 0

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
    p.append(link)
    return p
  }

  // For each place in the page, the link that somebody has used to come there
  const came = new Map<HTMLElement, HTMLElement>()

  // A jump inside the page. The address stays as it is: it would tell how far somebody has come, and cost a press of "back".
  const jump = (event: MouseEvent) => {
    // Quarto writes the name of the page in front of "#", so the aim decides, not the form of the address.
    const link = (event.target as Element).closest('a')
    if (!link?.hash) return
    const aim = document.getElementById(link.hash.slice(1))
    if (!aim || !root.contains(aim)) return
    event.preventDefault()
    if (event.type !== 'click') return
    // The way back from a source leads to the number that was used last. Without one it keeps its own aim, the title of the part.
    const target = 'back' in link.dataset && came.get(link.closest('li')!) || aim
    came.set(aim, link)
    const field = target.matches('fieldset') ? target.querySelector<HTMLElement>('input, select, textarea') : target
    target.scrollIntoView()
    field!.focus({preventScroll: true})
  }

  const tell = (part: Part, ...content: HTMLElement[]) => {
    const place = one(`[data-said=${part}]`)
    place.replaceChildren(...content)
    place.hidden = false
    place.focus()
  }

  const clear = (part: Part) => {
    delete refused[part]
    const place = one(`[data-said=${part}]`)
    place.hidden = true
    place.replaceChildren()
    for (const error of forms[part].querySelectorAll('.error')) {
      const group = error.closest('fieldset')!
      const described = written(group) || group
      const others = described.getAttribute('aria-describedby')!.split(' ').filter(id => id !== error.id).join(' ')
      if (others) described.setAttribute('aria-describedby', others)
      else described.removeAttribute('aria-describedby')
      described.removeAttribute('aria-invalid')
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
    // A text field says it itself. If its group said it too, it would be read twice.
    const described = field || group
    described.setAttribute('aria-describedby', [described.getAttribute('aria-describedby'), error.id].filter(Boolean).join(' '))
    field?.setAttribute('aria-invalid', 'true')
    tell(part, paragraph(text), linkTo(group, group.querySelector('legend')!.textContent!))
  }

  const withTime = (text: string, at: Sent['retryAt']) => {
    if (!text.includes('{time}')) return text
    const time = new Date(at || NaN)
    return isNaN(time.getTime()) ? page.withoutTime[text] : text.replace('{time}', time.toLocaleString(page.locale, page.timeFormat))
  }

  /*───── The way through the page ─────────────────────────────────────*/

  const lock = (part: Part, locked: boolean) => {
    for (const field of forms[part].querySelectorAll<Field | HTMLButtonElement>('fieldset :is(input, select, textarea, button)')) field.disabled = locked
  }

  // While something is on its way, no button takes a press.
  const pause = (paused: boolean) => {
    for (const button of root.querySelectorAll<HTMLButtonElement>('[data-send], [data-skip]')) button.disabled = paused
  }

  const finish = (part: Part) => {
    delete waiting[part]
    forms[part].reset()
    forms[part].hidden = true
    if (part === 'first') second.hidden = false
    else {
      showDetails()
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
    const entry = waiting[part] || make(part)
    if (!entry) return
    if (!send) {
      goOn(part, [page.tried[part]])
      return
    }
    // The entry is made once. Until it has arrived, each further try hands over this same one, so nobody counts twice.
    waiting[part] = entry
    const now = stay
    pause(true)
    lock(part, true)
    clear(part)
    const progress = one(`[data-progress=${part}]`)
    progress.textContent = page.sending
    let sent: Sent | undefined
    try {
      sent = await send(entry)
    } catch { /* No answer: nobody knows whether it has arrived. */ }
    if (now !== stay) return
    progress.textContent = ''
    pause(false)
    const said = page.messages[part]
    const result = sent && Object.hasOwn(said, sent.result) ? sent.result : page.unclear
    const texts = said[result].map(text => withTime(text, sent?.retryAt))
    if (result === page.finishes) {
      goOn(part, texts)
      return
    }
    if (page.unlocks.includes(result)) {
      delete waiting[part]
      lock(part, false)
    }
    tell(part, ...texts.map(paragraph))
  }

  /*───── Nothing stays ────────────────────────────────────────────────*/

  // A link in a new tab, or a saved address, can bring a fragment. It would tell how far somebody has come.
  const clean = () => history.replaceState(history.state, '', document.URL.split('#')[0])

  // A browser can keep a page that somebody leaves and show it again. Then it is the empty survey from its beginning.
  const forget = () => {
    stay++
    for (const part of parts) {
      delete waiting[part]
      forms[part].reset()
      forms[part].hidden = false
      clear(part)
      lock(part, false)
      one(`[data-progress=${part}]`).textContent = ''
    }
    pause(false)
    second.hidden = true
    more.hidden = true
    for (const folded of root.querySelectorAll('details')) folded.open = false
    came.clear()
    clean()
    showDetails()
  }

  /*───── Start ────────────────────────────────────────────────────────*/

  for (const part of parts) {
    forms[part].addEventListener('submit', event => event.preventDefault())
    forms[part].querySelector('[data-send]')!.addEventListener('click', () => void submit(part))
  }
  asked.addEventListener('change', showDetails)
  one('[data-skip]').addEventListener('click', () => {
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
  for (const part of parts) for (const event of ['input', 'change']) forms[part].addEventListener(event, () => review(part))
  root.addEventListener('click', jump)
  root.addEventListener('auxclick', jump)
  addEventListener('pagehide', forget)
  addEventListener('pageshow', event => { if (event.persisted) scrollTo(0, 0) })
  clean()
  showDetails()
  for (const button of root.querySelectorAll('button')) button.disabled = false
  for (const missing of root.querySelectorAll('[data-missing]')) missing.remove()
}
