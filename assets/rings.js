// Highlights an answer in all rings and shows its counts by group. Without this script the page has the same content.
// tools/results.py writes it into the results page. All texts come from the page.
(() => {
  const root = document.querySelector('.aa-rings')
  const counts = root.querySelector('output')
  const parts = [...root.querySelectorAll('g[data-answers]')]
  const buttons = [...root.querySelectorAll('.aa-legend [data-answers]')].map(item => {
    const button = document.createElement('button')
    button.type = 'button'
    Object.assign(button.dataset, item.dataset)
    button.append(...item.childNodes)
    item.replaceWith(button)
    return button
  })
  // A part of a ring by group can stand for two answers, because these rings join the two forms of yes.
  const answers = element => element.dataset.answers.split(' ')
  let chosen = []
  const lit = element => answers(element).some(answer => chosen.includes(answer))
  const show = () => {
    for (const part of parts) part.classList.toggle('aa-dim', chosen.length > 0 && !lit(part))
    for (const button of buttons) button.setAttribute('aria-pressed', lit(button))
    counts.textContent = [...new Set(buttons.filter(lit).map(button => button.dataset.counts))].join(' ')
  }
  root.addEventListener('click', event => {
    const element = event.target.closest('[data-answers]')
    if (!element) return
    chosen = lit(element) ? [] : answers(element)
    show()
  })
  root.classList.add('aa-ready')
  show()
})()
