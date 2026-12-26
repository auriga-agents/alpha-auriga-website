// Interactive focus, keyboard navigation and filters for the projects map.
// Without this script every body links to its text entry and all text is visible. No storage, no requests.
(() => {
  const root = document.currentScript ? document.currentScript.previousElementSibling : null
  if (!root) return
  const all = (sel, scope) => [...scope.querySelectorAll(sel)]
  const make = (tag, text, cls) => {
    const node = document.createElement(tag)
    if (text) node.textContent = text
    if (cls) node.className = cls
    return node
  }
  const atlas = root.querySelector('.atlas')
  const peek = root.querySelector('.peek')
  const controls = root.querySelector('.controls')
  const statusEl = root.querySelector('.status-line')
  const emptyNote = root.querySelector('.empty-note')
  const say = atlas.dataset
  const clearance = Number(say.clearancePx)
  const edgeInset = Number(say.edgePx)
  const px = value => Math.round(value) + 'px'
  const idList = raw => raw ? raw.split(',') : []
  let chosen = null
  let activeGalaxy = ''
  let activeStatus = ''

  // Turn SVG anchor nodes into keyboard buttons; links to full entries remain inside the panel and list.
  for (const link of all('.body-node', atlas)) {
    const node = document.createElementNS(link.namespaceURI, 'g')
    for (const {name, value} of link.attributes) {
      if (name !== 'href') node.setAttribute(name, value)
    }
    node.setAttribute('role', 'button')
    node.setAttribute('tabindex', '0')
    node.append(...link.childNodes)
    link.replaceWith(node)
  }

  const activeMap = () => all('.map', atlas).find(m => m.getClientRects().length > 0)
  const nodeById = (id, map) => map.querySelector(`[data-project="${id}"]`)
  const cardById = id => document.getElementById(say.entryPrefix + id)

  const clearSelection = restoreFocus => {
    atlas.classList.remove('active')
    for (const el of all('.on, .prev, .next', atlas)) el.classList.remove('on', 'prev', 'next')
    peek.classList.remove('above')
    peek.hidden = true
    if (restoreFocus && chosen) chosen.focus({preventScroll: true})
    chosen = null
  }

  // Place the panel inside the visible area, below the header and clear of the chosen body.
  const place = (node, centerFirst) => {
    if (centerFirst) node.scrollIntoView({block: 'center', behavior: 'instant'})
    const header = document.getElementById(say.headerId)
    const headH = header ? Math.max(header.offsetHeight, header.getBoundingClientRect().bottom) : 0
    const topLimit = headH + edgeInset
    peek.classList.remove('above')
    const peekH = peek.offsetHeight
    root.style.setProperty('--peek', px(peekH))
    root.style.setProperty('--peek-top', px(topLimit))

    const nodeR = node.getBoundingClientRect()
    const atlasR = atlas.getBoundingClientRect()
    const roomInAtlasAbove = nodeR.top - atlasR.top - edgeInset - clearance
    const viewAbove = nodeR.top - topLimit
    const viewBelow = innerHeight - nodeR.bottom
    const need = peekH + edgeInset + clearance
    const canAbove = roomInAtlasAbove >= peekH
    const putAbove = canAbove && (viewAbove >= viewBelow || viewBelow < need)
    peek.classList.toggle('above', putAbove)

    if (putAbove) {
      if (viewAbove < need) {
        scrollBy({left: 0, top: viewAbove - need, behavior: 'instant'})
      }
    } else if (viewBelow < need) {
      const shift = need - viewBelow
      const maxShift = Math.max(0, nodeR.top - topLimit - clearance)
      scrollBy({left: 0, top: Math.min(shift, maxShift), behavior: 'instant'})
    }
    const afterNode = node.getBoundingClientRect()
    if (afterNode.top < topLimit) {
      scrollBy({left: 0, top: afterNode.top - topLimit - clearance, behavior: 'instant'})
    }
    peek.scrollTop = 0
  }

  const selectNode = (node, centerFirst) => {
    if (!node || chosen === node) return
    clearSelection(false)
    chosen = node
    const map = node.closest('.map')
    const id = node.dataset.project
    for (const edge of all('.edge[data-from]:not([hidden])', map)) {
      const from = edge.dataset.from
      const to = edge.dataset.to
      if (from !== id && to !== id) continue
      edge.classList.add('on')
      const other = nodeById(from === id ? to : from, map)
      if (!other || other.hasAttribute('hidden')) continue
      other.classList.add(from === id ? 'next' : 'prev')
    }
    node.classList.add('on')
    atlas.classList.add('active')
    const card = cardById(id)
    const head = make('div', '', 'peek-head')
    const titleBox = make('div', '', '')
    const title = make('h3', card.dataset.name, '')
    const badges = card.querySelector('.badges').cloneNode(true)
    titleBox.append(title, badges)
    const closeBtn = make('button', say.closeLabel, '')
    closeBtn.type = 'button'
    closeBtn.addEventListener('click', () => clearSelection(true))
    head.append(titleBox, closeBtn)

    const parts = [head, make('p', card.dataset.purpose, ''), make('p', card.dataset.state, '')]
    const groups = [
      [say.subprojectOfLabel, idList(card.dataset.subprojectOf)],
      [say.incomingLabel, idList(card.dataset.incoming)],
      [say.subprojectsLabel, idList(card.dataset.subprojects)],
      [say.outgoingLabel, idList(card.dataset.outgoing)],
    ]
    let totalLinks = 0
    for (const [label, list] of groups) {
      if (list.length === 0) continue
      totalLinks += list.length
      const row = make('div', '', 'go')
      row.append(make('span', label + ':', 'go-title'))
      for (const otherId of list) {
        const otherCard = cardById(otherId)
        if (!otherCard) continue
        const btn = make('button', otherCard.dataset.name, '')
        btn.type = 'button'
        btn.addEventListener('click', () => {
          const target = nodeById(otherId, activeMap())
          if (target && target.hasAttribute('hidden')) resetFilters()
          const resolved = nodeById(otherId, activeMap())
          if (resolved) {
            selectNode(resolved, true)
            resolved.focus({preventScroll: true})
          }
        })
        row.append(btn)
      }
      parts.push(row)
    }
    if (totalLinks === 0) {
      parts.push(make('p', say.noLinksLabel, ''))
    }
    const linksRow = make('div', '', 'peek-links')
    const more = make('a', say.toEntryLabel, '')
    more.href = '#' + say.entryPrefix + id
    linksRow.append(more)
    for (const ext of all('.public-links a', card)) {
      linksRow.append(ext.cloneNode(true))
    }
    parts.push(linksRow)
    peek.className = 'peek ' + card.dataset.galaxyClass
    peek.replaceChildren(...parts)
    peek.hidden = false
    place(node, centerFirst)
  }

  for (const node of all('.body-node', atlas)) {
    node.addEventListener('click', event => {
      event.preventDefault()
      selectNode(node, false)
    })
    node.addEventListener('keydown', event => {
      const key = event.key
      if (key === ' ' || key === 'Enter') {
        event.preventDefault()
        selectNode(node, false)
        return
      }
      const step = key === 'ArrowRight' || key === 'ArrowDown' ? 1 : key === 'ArrowLeft' || key === 'ArrowUp' ? -1 : 0
      if (step === 0) return
      event.preventDefault()
      const list = all('.body-node:not([hidden])', node.closest('.map'))
      const next = list[(list.indexOf(node) + step + list.length) % list.length]
      if (next) {
        next.focus({preventScroll: true})
        selectNode(next, false)
      }
    })
  }

  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && chosen) clearSelection(true)
  })
  matchMedia(root.dataset.narrowQuery).addEventListener('change', () => clearSelection(false))

  const cards = all('.card[data-project]', root)
  const applyFilters = () => {
    clearSelection(false)
    let shown = 0
    const visible = new Set()
    for (const card of cards) {
      const okGalaxy = activeGalaxy === '' || card.dataset.galaxy === activeGalaxy
      const okStatus = activeStatus === '' || card.dataset.status === activeStatus
      const show = okGalaxy && okStatus
      card.hidden = !show
      if (show) {
        shown += 1
        visible.add(card.dataset.project)
      }
    }
    for (const group of all('.galaxy-group[data-galaxy]', root)) {
      const hasCard = all('.card[data-project]:not([hidden])', group).length > 0
      group.hidden = !hasCard
    }
    for (const node of all('.body-node[data-project]', atlas)) {
      node.toggleAttribute('hidden', !visible.has(node.dataset.project))
    }
    for (const edge of all('.edge[data-from]', atlas)) {
      edge.toggleAttribute('hidden', !(visible.has(edge.dataset.from) && visible.has(edge.dataset.to)))
    }
    for (const btn of all('button[data-filter-galaxy]', controls)) {
      btn.setAttribute('aria-pressed', String(btn.dataset.filterGalaxy === activeGalaxy))
    }
    for (const btn of all('button[data-filter-status]', controls)) {
      btn.setAttribute('aria-pressed', String(btn.dataset.filterStatus === activeStatus))
    }
    emptyNote.hidden = shown > 0
    statusEl.textContent = shown === 0
      ? statusEl.dataset.empty
      : statusEl.dataset.template.replace('{shown}', String(shown)).replace('{total}', String(cards.length))
  }

  const resetFilters = () => {
    const empty = ''
    activeGalaxy = empty
    activeStatus = empty
    applyFilters()
  }

  controls.hidden = false
  controls.addEventListener('click', event => {
    const btn = event.target.closest('button')
    if (!btn) return
    if ('filterGalaxy' in btn.dataset) {
      activeGalaxy = btn.dataset.filterGalaxy
      applyFilters()
    } else if ('filterStatus' in btn.dataset) {
      activeStatus = btn.dataset.filterStatus
      applyFilters()
    } else if ('reset' in btn.dataset) {
      resetFilters()
    }
  })

  // Jumping to a filtered-out project resets filters so the target is visible and receives focus.
  root.addEventListener('click', event => {
    const link = event.target.closest('a[href^="#"]')
    if (!link) return
    const targetId = link.getAttribute('href').slice(1)
    const target = document.getElementById(targetId)
    if (!target || !root.contains(target)) return
    if (target.closest('[hidden]')) resetFilters()
    if (target.dataset.project && activeMap()) {
      const node = nodeById(target.dataset.project, activeMap())
      if (node && !node.hasAttribute('hidden')) selectNode(node, false)
    }
  })

  for (const hint of all('.js-only', root)) hint.hidden = false
  applyFilters()
})()
