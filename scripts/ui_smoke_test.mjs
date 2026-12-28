#!/usr/bin/env node
/**
 * Browser-level smoke test for the RegulaFlow UI.
 *
 * Drives a real headless Chrome session through every module using the Chrome
 * DevTools Protocol (no extra npm packages required). It exercises the forms,
 * tab switches, actor switching, approval separation of duties, automation
 * runs, audit filtering/export and settings.
 *
 * WARNING: this script creates and deletes records. Run it only against a
 * disposable database and a dedicated backend/Vite pair, never against the
 * workspace whose data matters. See README "Verify the UI end to end".
 *
 * Usage:
 *   node scripts/ui_smoke_test.mjs \
 *     --app-url http://127.0.0.1:5174 \
 *     --api-url http://127.0.0.1:8001/api/v1
 */

import { spawn, spawnSync } from 'node:child_process'
import { existsSync, mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

// ---------------------------------------------------------------------------
// CLI arguments
// ---------------------------------------------------------------------------

function parseArgs(argv) {
  const options = {
    appUrl: 'http://127.0.0.1:5174',
    apiUrl: 'http://127.0.0.1:8001/api/v1',
    cdpPort: 9223,
    chrome: process.env.CHROME_PATH ?? '',
    headed: false,
  }
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index]
    const value = argv[index + 1]
    if (arg === '--app-url' && value) {
      options.appUrl = value
      index += 1
    } else if (arg === '--api-url' && value) {
      options.apiUrl = value
      index += 1
    } else if (arg === '--cdp-port' && value) {
      options.cdpPort = Number(value)
      index += 1
    } else if (arg === '--chrome' && value) {
      options.chrome = value
      index += 1
    } else if (arg === '--headed') {
      options.headed = true
    }
  }
  return options
}

const options = parseArgs(process.argv.slice(2))
const appUrl = options.appUrl.replace(/\/$/, '')
const apiUrl = options.apiUrl.replace(/\/$/, '')

function findChrome() {
  if (options.chrome && existsSync(options.chrome)) return options.chrome
  const candidates = [
    process.env.CHROME_PATH,
    'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
    'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
  ].filter(Boolean)
  const found = candidates.find((candidate) => existsSync(candidate))
  if (!found) {
    throw new Error('Chrome/Edge not found. Pass --chrome <path> or set CHROME_PATH.')
  }
  return found
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

async function waitForHttp(url, timeoutMs, label) {
  const deadline = Date.now() + timeoutMs
  let lastError = null
  while (Date.now() < deadline) {
    try {
      const response = await fetch(url)
      if (response.ok) return response
    } catch (error) {
      lastError = error
    }
    await sleep(250)
  }
  throw new Error(`${label} did not become ready at ${url}: ${lastError ?? 'timeout'}`)
}

// ---------------------------------------------------------------------------
// Minimal Chrome DevTools Protocol client
// ---------------------------------------------------------------------------

class Cdp {
  constructor(wsUrl) {
    this.wsUrl = wsUrl
    this.socket = null
    this.nextId = 1
    this.pending = new Map()
    this.listeners = new Map()
  }

  async connect() {
    this.socket = new WebSocket(this.wsUrl)
    await new Promise((resolve, reject) => {
      const onOpen = () => {
        this.socket.removeEventListener('error', onError)
        resolve()
      }
      const onError = (event) => {
        reject(new Error(`WebSocket connection failed: ${event?.message ?? 'unknown error'}`))
      }
      this.socket.addEventListener('open', onOpen, { once: true })
      this.socket.addEventListener('error', onError, { once: true })
    })
    this.socket.addEventListener('message', (event) => {
      let message
      try {
        message = JSON.parse(typeof event.data === 'string' ? event.data : String(event.data))
      } catch {
        return
      }
      if (message.id && this.pending.has(message.id)) {
        const { resolve, reject } = this.pending.get(message.id)
        this.pending.delete(message.id)
        if (message.error) {
          reject(new Error(`${message.error.message} (${message.error.code})`))
        } else {
          resolve(message.result)
        }
        return
      }
      if (message.method) {
        for (const listener of this.listeners.get(message.method) ?? []) {
          listener(message.params)
        }
      }
    })
    this.socket.addEventListener('close', () => {
      for (const { reject } of this.pending.values()) {
        reject(new Error('DevTools socket closed'))
      }
      this.pending.clear()
    })
  }

  on(method, listener) {
    if (!this.listeners.has(method)) this.listeners.set(method, [])
    this.listeners.get(method).push(listener)
  }

  send(method, params = {}) {
    const id = this.nextId
    this.nextId += 1
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject })
      this.socket.send(JSON.stringify({ id, method, params }))
    })
  }

  close() {
    this.socket?.close()
  }
}

// ---------------------------------------------------------------------------
// In-page helpers (installed before the app loads)
// ---------------------------------------------------------------------------

const PAGE_HELPERS = String.raw`
(() => {
  const norm = (value) => (value ?? '').replace(/\s+/g, ' ').trim()
  const cleanLabel = (value) => norm(value.replace(/\*/g, ''))

  function setNativeValue(element, value) {
    const tag = element.tagName
    const prototype =
      tag === 'TEXTAREA'
        ? HTMLTextAreaElement.prototype
        : tag === 'SELECT'
          ? HTMLSelectElement.prototype
          : HTMLInputElement.prototype
    const descriptor = Object.getOwnPropertyDescriptor(prototype, 'value')
    descriptor.set.call(element, value)
    if (tag === 'SELECT') {
      element.dispatchEvent(new Event('change', { bubbles: true }))
    } else {
      element.dispatchEvent(new Event('input', { bubbles: true }))
      element.dispatchEvent(new Event('change', { bubbles: true }))
    }
  }

  // Card lookups are scoped to the main content area so transient toasts
  // (rendered at the app root, also rounded) never shadow the real cards.
  const scopeRoot = () => document.querySelector('main') ?? document

  const rf = {
    norm,
    bodyText(root = document) {
      return norm((root.body ?? root).innerText)
    },
    dialog() {
      return document.querySelector('[role="dialog"]')
    },
    requireDialog() {
      const dialog = rf.dialog()
      if (!dialog) throw new Error('Expected a modal dialog to be open.')
      return dialog
    },
    findButton(label, root = document) {
      const wanted = norm(label)
      const buttons = Array.from(root.querySelectorAll('button'))
      return (
        buttons.find((button) => norm(button.innerText) === wanted) ??
        buttons.find((button) => norm(button.innerText).includes(wanted)) ??
        null
      )
    },
    clickButton(label, root = document) {
      const button = rf.findButton(label, root)
      if (!button) {
        const available = Array.from(root.querySelectorAll('button'))
          .map((item) => norm(item.innerText))
          .filter(Boolean)
          .slice(0, 40)
          .join(' | ')
        throw new Error('Button not found: ' + label + ' — available: ' + available)
      }
      button.scrollIntoView({ block: 'center' })
      button.click()
      return true
    },
    clickModalButton(label) {
      return rf.clickButton(label, rf.requireDialog())
    },
    clickNav(label) {
      // The Settings entry sits in the sidebar footer, outside <nav>.
      const aside = document.querySelector('aside') ?? document.querySelector('aside nav')
      if (!aside) throw new Error('Sidebar navigation not found.')
      return rf.clickButton(label, aside)
    },
    clickTab(label) {
      const wanted = norm(label)
      const tabs = Array.from(document.querySelectorAll('main [role="tab"]'))
      const match =
        tabs.find((tab) => norm(tab.innerText) === wanted) ??
        tabs.find((tab) => norm(tab.innerText).startsWith(wanted + ' ')) ??
        tabs.find((tab) => norm(tab.innerText).includes(wanted))
      if (!match) {
        throw new Error(
          'Tab not found: ' +
            label +
            ' — available tabs: ' +
            tabs.map((tab) => norm(tab.innerText)).join(' | '),
        )
      }
      match.scrollIntoView({ block: 'center' })
      match.click()
      return true
    },
    findMainButton(label) {
      const main = document.querySelector('main')
      if (!main) throw new Error('Main content not found.')
      const wanted = norm(label)
      return (
        Array.from(main.querySelectorAll('button')).find((button) => norm(button.innerText) === wanted) ??
        null
      )
    },
    clickMainButton(label) {
      const button = rf.findMainButton(label)
      if (!button) {
        const available = Array.from(document.querySelectorAll('main button'))
          .map((item) => norm(item.innerText))
          .filter(Boolean)
          .slice(0, 40)
          .join(' | ')
        throw new Error('Main button not found: ' + label + ' — available: ' + available)
      }
      button.scrollIntoView({ block: 'center' })
      button.click()
      return true
    },
    findField(label, root = document) {
      const wanted = cleanLabel(label)
      for (const labelElement of Array.from(root.querySelectorAll('label'))) {
        const span = labelElement.querySelector(':scope > span')
        if (!span) continue
        if (cleanLabel(span.innerText) !== wanted) continue
        const control = labelElement.querySelector('input, select, textarea')
        if (control) return control
      }
      return null
    },
    setField(label, value, root = document) {
      const element = rf.findField(label, root)
      if (!element) {
        const labels = Array.from(root.querySelectorAll('label'))
          .map((item) => norm(item.innerText))
          .slice(0, 30)
          .join(' | ')
        throw new Error('Field not found: ' + label + ' — labels: ' + labels)
      }
      if (element.tagName === 'SELECT') {
        const wanted = norm(value)
        const match =
          Array.from(element.options).find((option) => norm(option.textContent) === wanted) ??
          Array.from(element.options).find((option) => norm(option.textContent).includes(wanted)) ??
          Array.from(element.options).find((option) => option.value === String(value))
        if (!match) {
          throw new Error(
            'Option not found in ' +
              label +
              ': ' +
              wanted +
              ' — options: ' +
              Array.from(element.options)
                .map((option) => norm(option.textContent))
                .join(' | '),
          )
        }
        setNativeValue(element, match.value)
        return match.textContent
      }
      if (element.type === 'checkbox') {
        if (element.checked !== Boolean(value)) element.click()
        return element.checked
      }
      setNativeValue(element, String(value))
      return element.value
    },
    setModalField(label, value) {
      return rf.setField(label, value, rf.requireDialog())
    },
    setDialogSelectByAria(label, value) {
      const element = document.querySelector('[role="dialog"] select[aria-label="' + label + '"]')
      if (!element) throw new Error('Select not found: ' + label)
      setNativeValue(element, value)
      return element.value
    },
    smallestCard(selector, text) {
      const wanted = norm(text)
      const matches = Array.from(scopeRoot().querySelectorAll(selector)).filter((element) =>
        norm(element.innerText).includes(wanted),
      )
      if (matches.length === 0) throw new Error('No ' + selector + ' containing: ' + text)
      matches.sort((a, b) => a.innerText.length - b.innerText.length)
      return matches[0]
    },
    matchingCards(selector, text) {
      const wanted = norm(text)
      const matches = Array.from(scopeRoot().querySelectorAll(selector)).filter((element) =>
        norm(element.innerText).includes(wanted),
      )
      matches.sort((a, b) => a.innerText.length - b.innerText.length)
      return matches
    },
    clickCardButton(selector, cardText, buttonLabel) {
      const cards = rf.matchingCards(selector, cardText)
      if (cards.length === 0) throw new Error('No ' + selector + ' containing: ' + cardText)
      const card = cards.find((candidate) => rf.findButton(buttonLabel, candidate))
      if (!card) {
        throw new Error(
          'No card containing ' + cardText + ' has button ' + buttonLabel + ' — cards: ' +
            cards.length,
        )
      }
      return rf.clickButton(buttonLabel, card)
    },
    cardButtonLabels(selector, cardText) {
      const card = rf.smallestCard(selector, cardText)
      return Array.from(card.querySelectorAll('button')).map((button) => norm(button.innerText))
    },
    selectInCard(selector, cardText, value) {
      const cards = rf.matchingCards(selector, cardText)
      const card = cards.find((candidate) => candidate.querySelector('select'))
      if (!card) throw new Error('No select inside card containing: ' + cardText)
      const element = card.querySelector('select')
      const wanted = norm(value)
      const match =
        Array.from(element.options).find((option) => norm(option.textContent).includes(wanted)) ??
        Array.from(element.options).find((option) => option.value === String(value))
      if (!match) throw new Error('Option not found in card select: ' + wanted)
      setNativeValue(element, match.value)
      return match.textContent
    },
    cardText(selector, cardText) {
      return norm(rf.smallestCard(selector, cardText).innerText)
    },
    row(text) {
      const wanted = norm(text)
      const rows = Array.from(document.querySelectorAll('tbody tr')).filter((row) =>
        norm(row.innerText).includes(wanted),
      )
      if (rows.length === 0) throw new Error('No table row containing: ' + text)
      return rows[0]
    },
    clickRowButton(rowText, buttonLabel) {
      return rf.clickButton(buttonLabel, rf.row(rowText))
    },
    setRowSelect(rowText, value) {
      const select = rf.row(rowText).querySelector('select')
      if (!select) throw new Error('No select in row containing: ' + rowText)
      setNativeValue(select, value)
      return select.value
    },
    toastText() {
      return norm(document.querySelector('div.fixed.bottom-4')?.innerText ?? '')
    },
    formError() {
      return norm(document.querySelector('[role="dialog"] [role="alert"]')?.innerText ?? '')
    },
    selectAria(label, value) {
      const element = document.querySelector('select[aria-label="' + label + '"]')
      if (!element) throw new Error('Select not found by aria-label: ' + label)
      const wanted = norm(value)
      const match =
        Array.from(element.options).find((option) => norm(option.textContent).includes(wanted)) ??
        Array.from(element.options).find((option) => option.value === String(value))
      if (!match) throw new Error('Option not found in ' + label + ': ' + wanted)
      setNativeValue(element, match.value)
      return match.textContent
    },
  }

  window.__rf = rf
})()
`

// ---------------------------------------------------------------------------
// Page driver
// ---------------------------------------------------------------------------

class Driver {
  constructor() {
    this.errors = []
    this.serverErrors = []
    this.steps = 0
  }

  async attach(cdp) {
    this.cdp = cdp
    cdp.on('Runtime.exceptionThrown', (params) => {
      const details = params.exceptionDetails
      this.errors.push(
        `Uncaught exception: ${details.exception?.description ?? details.text ?? 'unknown'}`,
      )
    })
    cdp.on('Runtime.consoleAPICalled', (params) => {
      if (params.type !== 'error') return
      const text = params.args.map((arg) => arg.value ?? arg.description ?? '').join(' ')
      this.errors.push(`console.error: ${text}`)
    })
    cdp.on('Log.entryAdded', (params) => {
      if (params.entry.level !== 'error') return
      // The duplicate-mapping step deliberately triggers one 409 Conflict via
      // the UI; that expected rejection is not an application error.
      if (
        params.entry.url?.includes('/controls/mappings') &&
        params.entry.text.includes('409')
      ) {
        this.expectedRejections = (this.expectedRejections ?? 0) + 1
        return
      }
      this.errors.push(`browser log error: ${params.entry.text}`)
    })
    cdp.on('Network.responseReceived', (params) => {
      if (params.response.status >= 500) {
        this.serverErrors.push(`${params.response.status} ${params.response.url}`)
      }
    })
    await cdp.send('Page.enable')
    await cdp.send('Runtime.enable')
    await cdp.send('Log.enable')
    await cdp.send('Network.enable')
    await cdp.send('Page.addScriptToEvaluateOnNewDocument', { source: PAGE_HELPERS })
  }

  async goto(url) {
    await this.cdp.send('Page.navigate', { url })
  }

  async reload() {
    await this.cdp.send('Page.reload', { ignoreCache: true })
  }

  async eval(expression) {
    const result = await this.cdp.send('Runtime.evaluate', {
      expression,
      awaitPromise: true,
      returnByValue: true,
      userGesture: true,
    })
    if (result.exceptionDetails) {
      const details = result.exceptionDetails
      throw new Error(
        details.exception?.description ??
          `${details.text ?? 'Evaluation failed'}: ${details.exception?.value ?? ''}`,
      )
    }
    return result.result.value
  }

  async waitFor(expression, { timeout = 15000, label = expression } = {}) {
    const deadline = Date.now() + timeout
    let lastError = null
    while (Date.now() < deadline) {
      try {
        const value = await this.eval(`Boolean(${expression})`)
        if (value) return
      } catch (error) {
        lastError = error
      }
      await sleep(100)
    }
    const body = await this.eval('document.body?.innerText?.slice(0, 1500) ?? ""').catch(
      () => '(page text unavailable)',
    )
    throw new Error(
      `Timed out waiting for ${label}` +
        (lastError ? ` (last eval error: ${lastError.message})` : '') +
        `\n--- page text ---\n${body}`,
    )
  }

  // Visible text comparisons are case-insensitive because Tailwind `uppercase`
  // styling changes innerText casing (e.g. "PLATFORM MODULES").
  async waitForText(text, timeout = 15000) {
    await this.waitFor(
      `document.body && document.body.innerText.toLowerCase().includes(${JSON.stringify(text.toLowerCase())})`,
      { timeout, label: `text ${JSON.stringify(text)}` },
    )
  }

  async waitForNoText(text, timeout = 15000) {
    await this.waitFor(
      `document.body && !document.body.innerText.toLowerCase().includes(${JSON.stringify(text.toLowerCase())})`,
      { timeout, label: `text to disappear ${JSON.stringify(text)}` },
    )
  }

  async waitForToast(text, timeout = 15000) {
    await this.waitFor(
      `window.__rf.toastText().includes(${JSON.stringify(text)})`,
      { timeout, label: `toast containing ${JSON.stringify(text)}` },
    )
  }

  async waitForDialogClosed(timeout = 15000) {
    await this.waitFor('!document.querySelector(\'[role="dialog"]\')', {
      timeout,
      label: 'dialog to close',
    })
  }

  async waitForMainButton(label, timeout = 15000) {
    await this.waitFor(
      `(() => { try { return Boolean(window.__rf.findMainButton(${JSON.stringify(label)})); } catch { return false; } })()`,
      { timeout, label: `main button ${JSON.stringify(label)}` },
    )
  }

  async clickMainButton(label) {
    await this.waitForMainButton(label)
    await this.act('clickMainButton', label)
  }

  async waitForTab(label, timeout = 15000) {
    await this.waitFor(
      `Array.from(document.querySelectorAll('main [role="tab"]')).some((tab) => window.__rf.norm(tab.innerText).startsWith(${JSON.stringify(label + ' ')}))`,
      { timeout, label: `tab ${JSON.stringify(label)}` },
    )
  }

  async clickTab(label) {
    await this.waitForTab(label)
    await this.act('clickTab', label)
  }

  async waitForCardButton(selector, cardText, buttonLabel, timeout = 15000) {
    const expression = `(() => {
      try {
        const cards = window.__rf.matchingCards(${JSON.stringify(selector)}, ${JSON.stringify(cardText)});
        return cards.some((card) => Boolean(window.__rf.findButton(${JSON.stringify(buttonLabel)}, card)));
      } catch {
        return false;
      }
    })()`
    await this.waitFor(expression, {
      timeout,
      label: `button ${JSON.stringify(buttonLabel)} in card containing ${JSON.stringify(cardText)}`,
    })
  }

  async waitForCardText(selector, cardText, text, timeout = 15000) {
    const expression = `(() => {
      try {
        return window.__rf
          .smallestCard(${JSON.stringify(selector)}, ${JSON.stringify(cardText)})
          .innerText.includes(${JSON.stringify(text)});
      } catch {
        return false;
      }
    })()`
    await this.waitFor(expression, {
      timeout,
      label: `card containing ${JSON.stringify(cardText)} to include ${JSON.stringify(text)}`,
    })
  }

  async waitForNoCardText(selector, cardText, text, timeout = 15000) {
    const expression = `(() => {
      try {
        return !window.__rf
          .smallestCard(${JSON.stringify(selector)}, ${JSON.stringify(cardText)})
          .innerText.includes(${JSON.stringify(text)});
      } catch {
        return false;
      }
    })()`
    await this.waitFor(expression, {
      timeout,
      label: `card containing ${JSON.stringify(cardText)} not to include ${JSON.stringify(text)}`,
    })
  }

  async waitForNoCardButton(selector, cardText, buttonLabel, timeout = 15000) {
    const expression = `(() => {
      try {
        const card = window.__rf.smallestCard(${JSON.stringify(selector)}, ${JSON.stringify(cardText)});
        return !window.__rf.findButton(${JSON.stringify(buttonLabel)}, card);
      } catch {
        return false;
      }
    })()`
    await this.waitFor(expression, {
      timeout,
      label: `no button ${JSON.stringify(buttonLabel)} in card containing ${JSON.stringify(cardText)}`,
    })
  }

  async waitForDialogText(text, timeout = 15000) {
    await this.waitFor(
      `(document.querySelector('[role="dialog"]')?.innerText ?? '').includes(${JSON.stringify(text)})`,
      { timeout, label: `dialog text ${JSON.stringify(text)}` },
    )
  }

  text() {
    return this.eval('window.__rf.bodyText()')
  }

  act(call, ...args) {
    return this.eval(`window.__rf.${call}(${args.map((arg) => JSON.stringify(arg)).join(', ')})`)
  }

  async step(name, action) {
    this.steps += 1
    const started = Date.now()
    try {
      await action()
      const elapsed = Date.now() - started
      console.log(`  [ok] ${name} (${elapsed} ms)`)
    } catch (error) {
      console.error(`  [FAIL] ${name}`)
      throw error
    }
  }

  assert(condition, message) {
    if (!condition) throw new Error(`Assertion failed: ${message}`)
  }

  async assertText(text, label = text) {
    const body = (await this.text()).toLowerCase()
    this.assert(body.includes(text.toLowerCase()), `expected page to contain ${JSON.stringify(label)}`)
  }

  async assertNoText(text) {
    const body = (await this.text()).toLowerCase()
    this.assert(!body.includes(text.toLowerCase()), `expected page NOT to contain ${JSON.stringify(text)}`)
  }
}

/** Select an acting user in the header; resolves to true when a switch occurred. */
async function switchActor(driver, name) {
  const current = await driver.eval(
    'document.querySelector(\'select[aria-label="Acting user"]\').selectedOptions[0].textContent',
  )
  if (current.includes(name)) return false
  await driver.act('selectAria', 'Acting user', name)
  await driver.waitForToast(`Now acting as ${name}`)
  await sleep(80)
  return true
}

// ---------------------------------------------------------------------------
// API helpers (for independent verification of UI results)
// ---------------------------------------------------------------------------

async function api(path, { method = 'GET', body, actorId, organizationId } = {}) {
  const headers = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (actorId) headers['X-Actor-Id'] = actorId
  if (organizationId) headers['X-Organization-Id'] = organizationId
  const response = await fetch(`${apiUrl}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const text = await response.text()
  let payload = null
  if (text) {
    try {
      payload = JSON.parse(text)
    } catch {
      payload = text
    }
  }
  if (!response.ok) {
    throw new Error(`${method} ${path} failed with ${response.status}: ${JSON.stringify(payload)}`)
  }
  return payload
}

// ---------------------------------------------------------------------------
// Launch Chrome
// ---------------------------------------------------------------------------

async function launchChrome() {
  const chromePath = findChrome()
  const profileDir = mkdtempSync(join(tmpdir(), 'regulaflow-ui-smoke-'))
  const chromeArgs = [
    options.headed ? '--new-window' : '--headless=new',
    '--disable-gpu',
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-background-networking',
    '--disable-features=Translate,MediaRouter',
    '--window-size=1440,1000',
    `--remote-debugging-port=${options.cdpPort}`,
    '--remote-allow-origins=*',
    `--user-data-dir=${profileDir}`,
    'about:blank',
  ]
  const child = spawn(chromePath, chromeArgs, { stdio: 'ignore', windowsHide: true })
  try {
    await waitForHttp(`http://127.0.0.1:${options.cdpPort}/json/version`, 20000, 'Chrome DevTools')
  } catch (error) {
    try {
      child.kill()
    } catch {
      // ignore
    }
    throw error
  }
  const targetResponse = await fetch(
    `http://127.0.0.1:${options.cdpPort}/json/new?about:blank`,
    { method: 'PUT' },
  )
  const target = await targetResponse.json()
  const cdp = new Cdp(target.webSocketDebuggerUrl)
  await cdp.connect()

  async function shutdown() {
    try {
      await cdp.send('Browser.close')
    } catch {
      // ignore — we force-kill below if needed
    }
    cdp.close()
    await sleep(300)
    if (process.platform === 'win32' && child.pid) {
      spawnSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore' })
    } else {
      try {
        child.kill('SIGKILL')
      } catch {
        // ignore
      }
    }
    try {
      rmSync(profileDir, { recursive: true, force: true })
    } catch {
      // Chrome can hold a lock briefly; the temp folder is disposable.
    }
  }

  return { cdp, shutdown }
}

// ---------------------------------------------------------------------------
// Test data
// ---------------------------------------------------------------------------

const stamp = Date.now().toString().slice(-6)
const SMOKE = {
  circularTitle: `UI Smoke – Outsourcing Resilience Direction ${stamp}`,
  circularRef: `RBI/UI-SMOKE/${stamp}`,
  documentTitle: `UI Smoke – Cloud Outsourcing Guidelines ${stamp}`,
  documentRef: `UI-SMOKE-DOC-${stamp}`,
  requirementOneRef: `US.${stamp}.1`,
  requirementTwoRef: `US.${stamp}.2`,
  obligationName: `UI Smoke – Maintain outsourcing exit plans ${stamp}`,
  controlName: `UI Smoke – Annual Exit Plan Review ${stamp}`,
  gapTitle: `UI Smoke – Exit plan register not evidenced ${stamp}`,
  taskName: `UI Smoke – Obtain signed exit plan register ${stamp}`,
  evidenceTitle: `UI Smoke – Signed exit plan register extract ${stamp}`,
  approvalTitle: `UI Smoke – Approve revised outsourcing exit plan procedure ${stamp}`,
  approvalComment: 'Smoke approval: procedure meets outsourcing requirements.',
  rejectionTitle: `UI Smoke – Retire legacy outsourcing tracker ${stamp}`,
  rejectionComment: 'Smoke rejection: retention evidence is still missing.',
  obligationId: null,
  requirementOneId: null,
  controlId: null,
  gapId: null,
  taskId: null,
  evidenceId: null,
  assessmentId: null,
  approvalId: null,
  rejectionId: null,
  documentId: null,
  circularId: null,
  users: {},
  organizationId: null,
}

// ---------------------------------------------------------------------------
// Main flow
// ---------------------------------------------------------------------------

async function main() {
  console.log('RegulaFlow UI smoke test')
  console.log(`  app: ${appUrl}`)
  console.log(`  api: ${apiUrl}`)

  // Preconditions: backend + disposable seed, Vite serving the app.
  const meta = await api('/meta')
  const initialDashboard = await api('/dashboard')
  const before = initialDashboard.counts
  SMOKE.organizationId = meta.organization.id
  for (const user of meta.users) SMOKE.users[user.full_name] = user
  console.log(
    `  seeded: ${before.circulars} circulars, ${before.documents} documents, ${before.obligations} obligations, ${before.open_gaps} open gaps`,
  )

  const { cdp, shutdown } = await launchChrome()
  const driver = new Driver()
  let failure = null
  try {
    await driver.attach(cdp)
    await driver.goto(`${appUrl}/`)
    await driver.waitForText('Platform modules', 30000)
    await driver.waitForText('API connected', 20000)

    // Clear any stale acting-user preference and start as the seeded analyst.
    await driver.eval('window.localStorage.clear()')
    await driver.reload()
    await driver.waitForText('Platform modules', 30000)
    await driver.waitForText('Welcome back, Vikram', 15000)

    await testDashboard(driver, before)
    await testLibrary(driver)
    await testObligations(driver)
    await testControls(driver)
    await testAssessments(driver)
    await testEvidence(driver)
    await testApprovals(driver)
    await testAutomation(driver)
    await testAudit(driver)
    await testSettings(driver)
    await testFinalDashboard(driver, before)

    // Give React a beat to surface any late errors from the last interactions.
    await sleep(500)
    if (driver.errors.length > 0) {
      throw new Error(`Browser errors detected:\n- ${driver.errors.join('\n- ')}`)
    }
    if (driver.serverErrors.length > 0) {
      throw new Error(`Server errors detected:\n- ${driver.serverErrors.join('\n- ')}`)
    }

    console.log(`\nPASS — ${driver.steps} UI checks across 10 modules, no browser or server errors.`)
  } catch (error) {
    failure = error
    const pageDump = await driver
      .eval('document.body?.innerText ?? "(no page text)"')
      .catch(() => '(page text unavailable)')
    console.error('\nFAILED:', error.message)
    console.error('\n--- page text at failure ---\n' + pageDump.slice(0, 6000))
    if (driver.errors.length > 0) {
      console.error('\n--- browser errors ---\n- ' + driver.errors.join('\n- '))
    }
    if (driver.serverErrors.length > 0) {
      console.error('\n--- server errors ---\n- ' + driver.serverErrors.join('\n- '))
    }
  } finally {
    await shutdown()
  }
  if (failure) process.exit(1)
}

// ---------------------------------------------------------------------------
// Module flows
// ---------------------------------------------------------------------------

async function testDashboard(driver, before) {
  console.log('\nDashboard')
  await driver.step('renders live seeded data and no placeholders', async () => {
    await driver.assertNoText('API pending')
    await driver.assertText('Platform modules')
    await driver.assertText('Regulatory circulars')
    await driver.assertText('Compliance posture')
    await driver.assertText('Recent activity')
    await driver.assertText('Aurora Bank')
    await driver.assertText(`${before.circulars} circulars · ${before.documents} documents · ${before.requirements} requirements`)
    await driver.assertText(`${before.controls} controls · ${before.mappings} mappings`)
    // Module card navigation works.
    await driver.act('clickButton', 'Open audit log')
    await driver.waitForText('Export CSV')
    const hash = await driver.eval('window.location.hash')
    driver.assert(hash === '#/audit', `expected navigation to #/audit, got ${hash}`)
    // Dashboard nav returns to the dashboard.
    await driver.act('clickNav', 'Dashboard')
    await driver.waitForText('Platform modules')
  })
}

async function testLibrary(driver) {
  console.log('\nRegulatory Library')
  await driver.act('clickNav', 'Regulatory Library')
  await driver.waitForText('Ingest circular')

  await driver.step('ingests a circular and persists it', async () => {
    await driver.act('clickButton', 'Ingest circular')
    await driver.waitForDialogText('Ingest circular')
    await driver.act('setModalField', 'Title', SMOKE.circularTitle)
    await driver.act('setModalField', 'Reference number', SMOKE.circularRef)
    await driver.act('setModalField', 'Source URL', 'https://example.test/ui-smoke')
    await driver.act('setModalField', 'Summary', 'Created by the browser smoke test. Disposable data.')
    await driver.act('clickModalButton', 'Ingest circular')
    await driver.waitForToast('ingested')
    await driver.waitForDialogClosed()
    await driver.waitForText(SMOKE.circularRef)
    const circulars = await api('/library/circulars')
    const created = circulars.find((item) => item.reference_number === SMOKE.circularRef)
    driver.assert(created, 'circular should exist via API')
    SMOKE.circularId = created.circular_id
    driver.assert(created.title === SMOKE.circularTitle, 'circular title round-trips')
  })

  await driver.step('adds a versioned document to the new circular', async () => {
    await driver.clickTab('Documents')
    // The page action button switches to the Documents tab action once mounted.
    await driver.waitForText('Add document')
    await driver.act('clickButton', 'Add document')
    await driver.waitForDialogText('Add document')
    await driver.act('setModalField', 'Circular', SMOKE.circularRef)
    await driver.act('setModalField', 'Document title', SMOKE.documentTitle)
    await driver.act('setModalField', 'Internal reference code', SMOKE.documentRef)
    await driver.act('clickModalButton', 'Add document')
    await driver.waitForToast('created with version 1')
    await driver.waitForDialogClosed()
    await driver.waitForText(SMOKE.documentRef)
    const documents = await api('/library/documents')
    const created = documents.find((item) => item.reference_code === SMOKE.documentRef)
    driver.assert(created, 'document should exist via API')
    SMOKE.documentId = created.document_id
    driver.assert(created.title === SMOKE.documentTitle, 'document title round-trips')
    driver.assert(created.current_version === 1, 'document starts at version 1')
  })

  await driver.step('extracts two requirements from the new document', async () => {
    const rowButton = `Requirement`
    // Row-scoped click: the new document row has a "Requirement" action.
    await driver.eval(`(() => {
      const row = window.__rf.row(${JSON.stringify(SMOKE.documentRef)});
      return window.__rf.clickButton(${JSON.stringify(rowButton)}, row);
    })()`)
    await driver.waitForDialogText('Extract requirement')
    const selectedDocument = await driver.eval(`(() => {
      const select = window.__rf.findField('Document', window.__rf.requireDialog());
      return select.options[select.selectedIndex].textContent;
    })()`)
    driver.assert(selectedDocument.includes(SMOKE.documentTitle), 'requirement modal prefilled the new document')
    await driver.act('setModalField', 'Requirement reference', SMOKE.requirementOneRef)
    await driver.act('setModalField', 'Section reference', 'Chapter IV, Para 4.1')
    await driver.act(
      'setModalField',
      'Clause text',
      'The bank shall maintain exit plans for all material outsourcing arrangements and review them annually.',
    )
    await driver.act('clickModalButton', 'Extract requirement')
    await driver.waitForToast(`Requirement ${SMOKE.requirementOneRef} extracted`)
    await driver.waitForDialogClosed()
    await driver.waitForText(SMOKE.requirementOneRef)

    // Second requirement via the same row action.
    await driver.eval(`(() => {
      const row = window.__rf.row(${JSON.stringify(SMOKE.documentRef)});
      return window.__rf.clickButton('Requirement', row);
    })()`)
    await driver.waitForDialogText('Extract requirement')
    await driver.act('setModalField', 'Requirement reference', SMOKE.requirementTwoRef)
    await driver.act('setModalField', 'Section reference', 'Chapter IV, Para 4.2')
    await driver.act(
      'setModalField',
      'Clause text',
      'Exit plans shall be tested at least annually and reported to the Outsourcing Risk Committee.',
    )
    await driver.act('clickModalButton', 'Extract requirement')
    await driver.waitForToast(`Requirement ${SMOKE.requirementTwoRef} extracted`)
    await driver.waitForDialogClosed()

    const requirements = await api('/library/requirements')
    const first = requirements.find((item) => item.reference_code === SMOKE.requirementOneRef)
    const second = requirements.find((item) => item.reference_code === SMOKE.requirementTwoRef)
    driver.assert(first && second, 'both requirements should exist via API')
    SMOKE.requirementOneId = first.requirement_id
    driver.assert(
      requirements.filter((item) => item.reference_code === SMOKE.requirementTwoRef).length === 1,
      'requirements are unique',
    )
  })

  await driver.step('links the two requirements with a relationship', async () => {
    await driver.clickTab('Relationships')
    // The header action button on the Relationships tab is "Link requirements".
    await driver.clickMainButton('Link requirements')
    await driver.waitForDialogText('Link requirements')
    await driver.act('setModalField', 'Source requirement', SMOKE.requirementOneRef)
    await driver.act('setModalField', 'Relationship type', 'clarifies')
    await driver.act('setModalField', 'Target requirement', SMOKE.requirementTwoRef)
    await driver.act('clickModalButton', 'Create relationship')
    await driver.waitForToast('clarifies')
    await driver.waitForDialogClosed()
    await driver.waitForText(`${SMOKE.requirementOneRef}`)
    await driver.waitForText('clarifies')
    const relationships = await api('/library/relationships')
    driver.assert(
      relationships.some(
        (item) =>
          item.source_reference === SMOKE.requirementOneRef &&
          item.target_reference === SMOKE.requirementTwoRef &&
          item.relationship_type === 'clarifies',
      ),
      'relationship should exist via API',
    )
  })
}

async function testObligations(driver) {
  console.log('\nObligations')
  await driver.act('clickNav', 'Obligations')
  await driver.waitForText('New obligation')

  await driver.step('creates an obligation from the new requirement', async () => {
    await driver.act('clickButton', 'New obligation')
    await driver.waitForDialogText('New obligation')
    await driver.act('setModalField', 'Obligation name', SMOKE.obligationName)
    await driver.act('setModalField', 'Source requirement', SMOKE.requirementOneRef)
    await driver.act('setModalField', 'Risk level', 'high')
    await driver.act(
      'setModalField',
      'Description',
      'Maintain and annually review exit plans for all material outsourcing arrangements.',
    )
    await driver.act('clickModalButton', 'Create obligation')
    await driver.waitForToast('created')
    await driver.waitForDialogClosed()
    await driver.waitForText(SMOKE.obligationName)
    const obligations = await api('/obligations')
    const created = obligations.find((item) => item.name === SMOKE.obligationName)
    driver.assert(created, 'obligation should exist via API')
    SMOKE.obligationId = created.id
    driver.assert(created.risk_level === 'high', 'obligation risk level is high')
    driver.assert(created.requirement_reference === SMOKE.requirementOneRef, 'source requirement linked')
    driver.assert(created.control_count === 0, 'new obligation starts unmapped')
  })

  await driver.step('edits risk level and description', async () => {
    await driver.eval(`window.__rf.clickRowButton(${JSON.stringify(SMOKE.obligationName)}, 'Edit')`)
    await driver.waitForDialogText('Edit obligation')
    await driver.act('setModalField', 'Risk level', 'medium')
    await driver.act(
      'setModalField',
      'Description',
      'Maintain, test and annually review exit plans for all material outsourcing arrangements.',
    )
    await driver.act('clickModalButton', 'Save changes')
    await driver.waitForToast('updated')
    await driver.waitForDialogClosed()
    await driver.waitForText('test and annually review')
    const obligations = await api('/obligations')
    const updated = obligations.find((item) => item.id === SMOKE.obligationId)
    driver.assert(updated.risk_level === 'medium', 'risk updated to medium via UI')
    driver.assert(updated.description.includes('test and annually review'), 'description updated via UI')
  })

  await driver.step('maps a control from the obligation row', async () => {
    await driver.eval(`window.__rf.clickRowButton(${JSON.stringify(SMOKE.obligationName)}, 'Map control')`)
    await driver.waitForDialogText('Map control to obligation')
    const selectedObligation = await driver.eval(`(() => {
      const select = window.__rf.findField('Obligation', window.__rf.requireDialog());
      return select.options[select.selectedIndex].textContent;
    })()`)
    driver.assert(selectedObligation === SMOKE.obligationName, 'map modal prefilled from row')
    await driver.act('setModalField', 'Control', 'Periodic KYC Review')
    await driver.act('setModalField', 'Weight', '7')
    await driver.act('setModalField', 'Mapping notes', 'Exit plan review performed with KYC refresh cycle.')
    await driver.act('clickModalButton', 'Create mapping')
    await driver.waitForToast('mapped to')
    await driver.waitForDialogClosed()
    const obligations = await api('/obligations')
    const updated = obligations.find((item) => item.id === SMOKE.obligationId)
    driver.assert(updated.control_count === 1, 'control_count increments to 1')
    // Row should reflect updated coverage.
    const rowText = await driver.eval(`window.__rf.norm(window.__rf.row(${JSON.stringify(SMOKE.obligationName)}).innerText)`)
    driver.assert(rowText.includes('1 control'), 'row shows 1 control')
  })
}

async function testControls(driver) {
  console.log('\nControls & Mappings')
  await driver.act('clickNav', 'Controls & Mappings')
  await driver.waitForText('New control')

  await driver.step('creates a new control', async () => {
    await driver.act('clickButton', 'New control')
    await driver.waitForDialogText('New control')
    await driver.act('setModalField', 'Control name', SMOKE.controlName)
    await driver.act('clickModalButton', 'Create control')
    await driver.waitForToast('created')
    await driver.waitForDialogClosed()
    await driver.clickTab('Controls')
    await driver.waitForText(SMOKE.controlName)
    const controls = await api('/controls')
    const created = controls.find((item) => item.name === SMOKE.controlName)
    driver.assert(created, 'control should exist via API')
    SMOKE.controlId = created.id
    driver.assert(created.mapping_count === 0, 'new control starts unmapped')
  })

  await driver.step('maps the new control to the obligation', async () => {
    // Header "Map control" button (the page header, not a row action).
    await driver.clickMainButton('Map control')
    await driver.waitForDialogText('Map control to obligation')
    await driver.act('setModalField', 'Obligation', SMOKE.obligationName)
    await driver.act('setModalField', 'Control', SMOKE.controlName)
    await driver.act('setModalField', 'Weight', '8')
    await driver.act('setModalField', 'Mapping notes', 'Annual testing of exit plans by second line.')
    await driver.act('clickModalButton', 'Create mapping')
    await driver.waitForToast('mapped to')
    await driver.waitForDialogClosed()
    await driver.clickTab('Mappings')
    await driver.waitForText('Annual testing of exit plans by second line.')
    const mappings = await api('/controls/mappings')
    driver.assert(
      mappings.some(
        (item) => item.obligation_id === SMOKE.obligationId && item.control_id === SMOKE.controlId,
      ),
      'new mapping should exist via API',
    )
  })

  await driver.step('shows the API duplicate-mapping error in the form', async () => {
    await driver.clickMainButton('Map control')
    await driver.waitForDialogText('Map control to obligation')
    await driver.act('setModalField', 'Obligation', SMOKE.obligationName)
    await driver.act('setModalField', 'Control', SMOKE.controlName)
    await driver.act('clickModalButton', 'Create mapping')
    await driver.waitFor(
      `window.__rf.formError().toLowerCase().includes('already mapped')`,
      { label: 'duplicate mapping error in dialog' },
    )
    await driver.act('clickModalButton', 'Cancel')
    await driver.waitForDialogClosed()
    // Mapping still exists and no duplicate was created.
    const mappings = await api('/controls/mappings')
    driver.assert(
      mappings.filter(
        (item) => item.obligation_id === SMOKE.obligationId && item.control_id === SMOKE.controlId,
      ).length === 1,
      'duplicate mapping was rejected',
    )
  })

  await driver.step('removes the mapping from the mappings table', async () => {
    // The UI asks for confirmation before deleting; approve it for this test.
    await driver.eval('window.confirm = () => true')
    await driver.eval(`window.__rf.clickRowButton(${JSON.stringify(SMOKE.controlName)}, 'Remove')`)
    await driver.waitForToast('removed')
    // The removed row should disappear once the list reloads.
    await driver.waitFor(
      `!Array.from(document.querySelectorAll('tbody tr')).some((row) => row.innerText.includes(${JSON.stringify('Annual testing of exit plans by second line.')}))`,
      { label: 'removed mapping row to disappear' },
    )
    const mappings = await api('/controls/mappings')
    driver.assert(
      !mappings.some(
        (item) => item.obligation_id === SMOKE.obligationId && item.control_id === SMOKE.controlId,
      ),
      'mapping removed via API',
    )
  })
}

async function testAssessments(driver) {
  console.log('\nAssessments & Gaps')
  await driver.act('clickNav', 'Assessments & Gaps')
  await driver.waitForText('Record assessment')

  await driver.step('records an assessment against the obligation', async () => {
    await driver.act('clickButton', 'Record assessment')
    await driver.waitForDialogText('Record assessment')
    await driver.act('setModalField', 'Obligation', SMOKE.obligationName)
    await driver.act('setModalField', 'Compliance score (%)', '73')
    await driver.act(
      'setModalField',
      'Reviewer notes',
      'Smoke test: exit plan register reviewed; annual testing evidence incomplete.',
    )
    await driver.act('clickModalButton', 'Record assessment')
    await driver.waitForToast('score of 73%')
    await driver.waitForDialogClosed()
    await driver.waitForText('Smoke test: exit plan register reviewed')
    const assessments = await api('/assessments')
    const created = assessments.find(
      (item) => item.obligation_id === SMOKE.obligationId && item.score === 73,
    )
    driver.assert(created, 'assessment should exist via API')
    SMOKE.assessmentId = created.id
  })

  await driver.step('raises a gap, resolves it and reopens it', async () => {
    await driver.clickTab('Gaps')
    // Tab action button is in the page header.
    await driver.clickMainButton('Raise gap')
    await driver.waitForDialogText('Raise compliance gap')
    await driver.act('setModalField', 'Obligation', SMOKE.obligationName)
    await driver.act('setModalField', 'Gap title', SMOKE.gapTitle)
    await driver.act('setModalField', 'Remediation deadline', '2027-01-15')
    await driver.act(
      'setModalField',
      'Description',
      'No signed exit plan register was available for the smoke-tested vendor.',
    )
    await driver.act('clickModalButton', 'Raise gap')
    await driver.waitForToast('raised')
    await driver.waitForDialogClosed()
    await driver.waitForText(SMOKE.gapTitle)
    const gaps = await api('/gaps')
    const created = gaps.find((item) => item.name === SMOKE.gapTitle)
    driver.assert(created, 'gap should exist via API')
    SMOKE.gapId = created.id

    // Resolve.
    await driver.act('clickCardButton', 'div.rounded-xl', SMOKE.gapTitle, 'Mark resolved')
    await driver.waitForToast('resolved')
    await driver.waitFor(
      `window.__rf.cardText('div.rounded-xl', ${JSON.stringify(SMOKE.gapTitle)}).includes('Reopen gap')`,
      { label: 'gap card to show Reopen gap' },
    )
    const afterResolve = (await api('/gaps')).find((item) => item.id === SMOKE.gapId)
    driver.assert(afterResolve.is_resolved === true, 'gap resolved via API')

    // Reopen so the open-gap views and gap triage agent see it.
    await driver.act('clickCardButton', 'div.rounded-xl', SMOKE.gapTitle, 'Reopen gap')
    await driver.waitForToast('reopened')
    await driver.waitFor(
      `window.__rf.cardText('div.rounded-xl', ${JSON.stringify(SMOKE.gapTitle)}).includes('Mark resolved')`,
      { label: 'gap card to show Mark resolved' },
    )
    const afterReopen = (await api('/gaps')).find((item) => item.id === SMOKE.gapId)
    driver.assert(afterReopen.is_resolved === false, 'gap reopened via API')
  })

  await driver.step('creates a remediation task and advances its status to done', async () => {
    await driver.clickTab('Remediation tasks')
    await driver.clickMainButton('New task')
    await driver.waitForDialogText('New remediation task')
    await driver.act('setModalField', 'Compliance gap', SMOKE.gapTitle)
    await driver.act('setModalField', 'Task name', SMOKE.taskName)
    await driver.act('setModalField', 'Assignee', 'Ananya Rao')
    await driver.act('setModalField', 'Status', 'pending')
    await driver.act('setModalField', 'Due date', '2027-01-10')
    await driver.act('clickModalButton', 'Create task')
    await driver.waitForToast('created')
    await driver.waitForDialogClosed()
    await driver.waitForText(SMOKE.taskName)
    const tasks = await api('/remediation-tasks')
    const created = tasks.find((item) => item.name === SMOKE.taskName)
    driver.assert(created, 'task should exist via API')
    SMOKE.taskId = created.id
    driver.assert(created.assignee_name === 'Ananya Rao', 'task assignee round-trips')

    // Move pending -> in_progress -> done via the inline status select.
    await driver.act('setRowSelect', SMOKE.taskName, 'in_progress')
    await driver.waitForToast('in progress')
    await driver.waitFor(
      `window.__rf.row(${JSON.stringify(SMOKE.taskName)}).querySelector('select').value === 'in_progress'`,
      { label: 'task row to show in_progress' },
    )
    await driver.act('setRowSelect', SMOKE.taskName, 'done')
    await driver.waitForToast('done')
    await driver.waitFor(
      `window.__rf.row(${JSON.stringify(SMOKE.taskName)}).innerText.includes('Completed')`,
      { label: 'task row to show completed date' },
    )
    const updated = (await api('/remediation-tasks')).find((item) => item.id === SMOKE.taskId)
    driver.assert(updated.status === 'done', 'task status is done via API')
    driver.assert(Boolean(updated.completed_at), 'completed_at is set via API')
  })
}

async function testEvidence(driver) {
  console.log('\nEvidence')
  await driver.act('clickNav', 'Evidence')
  await driver.waitForText('Add evidence')

  await driver.step('validates that evidence needs an obligation or assessment', async () => {
    await driver.act('clickButton', 'Add evidence')
    await driver.waitForDialogText('Add evidence')
    await driver.act('setModalField', 'Title', `UI Smoke – orphan evidence ${stamp}`)
    await driver.act('clickModalButton', 'Add evidence')
    await driver.waitFor(
      `window.__rf.formError().includes('at least one obligation or assessment')`,
      { label: 'client-side evidence link validation' },
    )
    await driver.act('clickModalButton', 'Cancel')
    await driver.waitForDialogClosed()
  })

  await driver.step('adds evidence linked to assessment, control and source document', async () => {
    await driver.act('clickButton', 'Add evidence')
    await driver.waitForDialogText('Add evidence')
    await driver.act('setModalField', 'Title', SMOKE.evidenceTitle)
    await driver.act(
      'setModalField',
      'Description',
      'Extract of the signed vendor exit plan register reviewed during smoke testing.',
    )
    await driver.act('setModalField', 'Obligation', SMOKE.obligationName)
    await driver.act('setModalField', 'Assessment', `#${SMOKE.assessmentId} · ${SMOKE.obligationName}`)
    await driver.act('setModalField', 'Control', SMOKE.controlName)
    await driver.act('setModalField', 'Regulatory source document', SMOKE.documentTitle)
    await driver.act('setModalField', 'File reference', '/evidence/ui-smoke-exit-plan-register.pdf')
    await driver.act('setModalField', 'File type', 'application/pdf')
    await driver.act('clickModalButton', 'Add evidence')
    await driver.waitForToast('added')
    await driver.waitForDialogClosed()
    await driver.waitForText(SMOKE.evidenceTitle)
    await driver.waitForText('/evidence/ui-smoke-exit-plan-register.pdf')
    const evidence = await api('/evidence')
    const created = evidence.find((item) => item.title === SMOKE.evidenceTitle)
    driver.assert(created, 'evidence should exist via API')
    SMOKE.evidenceId = created.id
    driver.assert(created.obligation_id === SMOKE.obligationId, 'evidence linked to obligation')
    driver.assert(created.assessment_id === SMOKE.assessmentId, 'evidence linked to assessment')
    driver.assert(created.control_id === SMOKE.controlId, 'evidence linked to control')
    driver.assert(created.source_document_id === SMOKE.documentId, 'evidence linked to source document')
    const card = await driver.act('cardText', 'div.rounded-xl', SMOKE.evidenceTitle)
    driver.assert(card.includes('73%'), 'evidence card shows assessment score')
    driver.assert(card.includes(SMOKE.controlName), 'evidence card shows control name')
    driver.assert(card.includes(SMOKE.documentTitle), 'evidence card shows source document')
  })
}

async function testApprovals(driver) {
  console.log('\nApprovals')
  // Make sure we start as the analyst, regardless of prior state.
  await switchActor(driver, 'Vikram Mehra')
  await driver.act('clickNav', 'Approvals')
  await driver.waitForText('Requests you raised')

  await driver.step('creates an approval request assigned to another user', async () => {
    await driver.act('clickButton', 'New request')
    await driver.waitForDialogText('New approval request')
    await driver.act('setModalField', 'Title', SMOKE.approvalTitle)
    await driver.act(
      'setModalField',
      'Description',
      'Approve the revised outsourcing exit plan procedure and annual testing cadence.',
    )
    // Requester cannot select themselves in the UI; list excludes current actor.
    const approverOptions = await driver.eval(`(() => {
      const select = window.__rf.findField('Approver', window.__rf.requireDialog());
      return Array.from(select.options).map((option) => option.textContent);
    })()`)
    driver.assert(
      !approverOptions.some((item) => item.includes('Vikram Mehra')),
      'requester is excluded from approver options',
    )
    await driver.act('setModalField', 'Approver', 'Ananya Rao')
    await driver.act('clickModalButton', 'Submit for approval')
    await driver.waitForToast('Approval request sent to Ananya Rao')
    await driver.waitForDialogClosed()
    await driver.waitForText(SMOKE.approvalTitle)
    const approvals = await api('/approvals')
    const created = approvals.find((item) => item.title === SMOKE.approvalTitle)
    driver.assert(created, 'approval should exist via API')
    SMOKE.approvalId = created.id
    driver.assert(created.status === 'pending', 'new approval is pending')
    driver.assert(created.requester_name === 'Vikram Mehra', 'requester is Vikram')
    driver.assert(created.assignee_name === 'Ananya Rao', 'assignee is Ananya')
    const card = await driver.act('cardText', 'div.rounded-xl', SMOKE.approvalTitle)
    driver.assert(card.includes('You requested'), 'card marks requester')
    driver.assert(card.includes('Waiting on Ananya Rao'), 'requester sees waiting hint')
    const labels = await driver.act('cardButtonLabels', 'div.rounded-xl', SMOKE.approvalTitle)
    driver.assert(
      !labels.includes('Approve') && !labels.includes('Reject'),
      'requester has no decision buttons',
    )
  })

  await driver.step('a non-assignee cannot decide; the assignee can approve with history', async () => {
    // Sneha is neither requester nor assignee: only the assignee hint is shown.
    await switchActor(driver, 'Sneha Iyer')
    await driver.waitForText('Only Ananya Rao can decide this request.')
    const snehaLabels = await driver.act('cardButtonLabels', 'div.rounded-xl', SMOKE.approvalTitle)
    driver.assert(!snehaLabels.includes('Approve'), 'non-assignee sees no Approve button')
    driver.assert(!snehaLabels.includes('Reject'), 'non-assignee sees no Reject button')

    // Ananya is the assignee and can decide.
    await switchActor(driver, 'Ananya Rao')
    await driver.waitForCardButton('div.rounded-xl', SMOKE.approvalTitle, 'Approve')
    const ananyaLabels = await driver.act('cardButtonLabels', 'div.rounded-xl', SMOKE.approvalTitle)
    driver.assert(ananyaLabels.includes('Approve'), 'assignee sees Approve button')
    driver.assert(ananyaLabels.includes('Reject'), 'assignee sees Reject button')
    await driver.act('clickCardButton', 'div.rounded-xl', SMOKE.approvalTitle, 'Approve')
    await driver.waitForDialogText('Approve request')
    await driver.act('setModalField', 'Comments', SMOKE.approvalComment)
    await driver.act('clickModalButton', 'Approve request')
    await driver.waitForToast('approved')
    await driver.waitForDialogClosed()

    const approvals = await api('/approvals')
    const decided = approvals.find((item) => item.id === SMOKE.approvalId)
    driver.assert(decided.status === 'approved', 'approval is approved via API')
    driver.assert(decided.decision_comments === SMOKE.approvalComment, 'decision comment saved')
    await driver.waitForText('Approved by Ananya Rao')
    await driver.waitForText(SMOKE.approvalComment)

    // History auto-expands after a decision; verify timeline content and toggle.
    await driver.waitForCardButton('div.rounded-xl', SMOKE.approvalTitle, 'Hide history')
    await driver.waitForCardText('div.rounded-xl', SMOKE.approvalTitle, 'changed status')
    await driver.waitForCardText('div.rounded-xl', SMOKE.approvalTitle, SMOKE.approvalComment)
    await driver.act('clickCardButton', 'div.rounded-xl', SMOKE.approvalTitle, 'Hide history')
    await driver.waitForCardButton('div.rounded-xl', SMOKE.approvalTitle, 'View history')
    await driver.waitForNoCardText('div.rounded-xl', SMOKE.approvalTitle, 'changed status')
    await driver.act('clickCardButton', 'div.rounded-xl', SMOKE.approvalTitle, 'View history')
    await driver.waitForCardButton('div.rounded-xl', SMOKE.approvalTitle, 'Hide history')
    await driver.waitForCardText('div.rounded-xl', SMOKE.approvalTitle, 'changed status')
    const history = await api(`/approvals/${SMOKE.approvalId}/history`)
    driver.assert(history.length === 2, 'approval history has submit and decision entries')
    driver.assert(history[0].new_status === 'pending', 'history starts pending')
    driver.assert(history[1].new_status === 'approved', 'history records approval')
    driver.assert(history[1].actor_name === 'Ananya Rao', 'history actor is assignee')
  })

  await driver.step('supports rejection by the assigned approver', async () => {
    // Ananya raises a request assigned to Sneha, then Sneha rejects it.
    await driver.act('clickButton', 'New request')
    await driver.waitForDialogText('New approval request')
    await driver.act('setModalField', 'Title', SMOKE.rejectionTitle)
    await driver.act('setModalField', 'Description', 'Retire the legacy outsourcing tracker this quarter.')
    await driver.act('setModalField', 'Approver', 'Sneha Iyer')
    await driver.act('clickModalButton', 'Submit for approval')
    await driver.waitForToast('Approval request sent to Sneha Iyer')
    await driver.waitForDialogClosed()
    let approvals = await api('/approvals')
    const created = approvals.find((item) => item.title === SMOKE.rejectionTitle)
    driver.assert(created, 'rejection test approval exists via API')
    SMOKE.rejectionId = created.id

    await switchActor(driver, 'Sneha Iyer')
    await driver.waitForCardButton('div.rounded-xl', SMOKE.rejectionTitle, 'Reject')
    const labels = await driver.act('cardButtonLabels', 'div.rounded-xl', SMOKE.rejectionTitle)
    driver.assert(labels.includes('Approve') && labels.includes('Reject'), 'assignee sees both decision buttons')
    await driver.act('clickCardButton', 'div.rounded-xl', SMOKE.rejectionTitle, 'Reject')
    await driver.waitForDialogText('Reject request')
    await driver.act('setModalField', 'Comments', SMOKE.rejectionComment)
    await driver.act('clickModalButton', 'Reject request')
    await driver.waitForToast('rejected')
    await driver.waitForDialogClosed()
    approvals = await api('/approvals')
    const rejected = approvals.find((item) => item.id === SMOKE.rejectionId)
    driver.assert(rejected.status === 'rejected', 'approval is rejected via API')
    await driver.waitForText('Rejected by Sneha Iyer')
    await driver.waitForText(SMOKE.rejectionComment)
  })

  await driver.step('requester can read decision history but cannot re-decide', async () => {
    // Switch back to Vikram (requester) and inspect the decided requests.
    await switchActor(driver, 'Vikram Mehra')
    await driver.waitForCardButton('div.rounded-xl', SMOKE.approvalTitle, 'View history')
    await driver.act('clickCardButton', 'div.rounded-xl', SMOKE.approvalTitle, 'View history')
    await driver.waitForCardButton('div.rounded-xl', SMOKE.approvalTitle, 'Hide history')
    await driver.waitForCardText('div.rounded-xl', SMOKE.approvalTitle, 'changed status')
    await driver.waitForText(SMOKE.approvalComment)
    const labels = await driver.act('cardButtonLabels', 'div.rounded-xl', SMOKE.approvalTitle)
    driver.assert(
      !labels.includes('Approve') && !labels.includes('Reject'),
      'requester cannot re-decide an approved request',
    )
    const card = await driver.act('cardText', 'div.rounded-xl', SMOKE.approvalTitle)
    driver.assert(card.includes('Approved'), 'approved status visible to requester')
    await driver.waitForText(SMOKE.rejectionComment)
  })
}

async function testAutomation(driver) {
  console.log('\nAutomation')
  await driver.act('clickNav', 'Automation')
  await driver.waitForText('Run history')
  await driver.waitForText('Obligation derivation')

  await driver.step('runs obligation derivation and shows suggestions', async () => {
    await driver.act('clickCardButton', 'div.rounded-xl', 'Obligation derivation', 'Run agent')
    await driver.waitForToast('Obligation derivation completed in 3 steps')
    await driver.waitForText('Suggested obligations')
    await driver.waitForText(SMOKE.requirementTwoRef)
    await driver.waitForText(`Comply with`)
    await driver.waitForText('Steps')
    await driver.waitForText('Draft obligations')
    const runs = await api('/agents/runs')
    const run = runs.find((item) => item.agent_name === 'obligation_derivation' && item.status === 'completed')
    driver.assert(run, 'obligation derivation run should exist via API')
    const detail = await api(`/agents/runs/${run.run_id}`)
    driver.assert(detail.steps.length === 3, 'agent run has 3 persisted steps')
    const suggestion = detail.output_payload.suggestions.find(
      (item) => item.reference_code === SMOKE.requirementTwoRef,
    )
    driver.assert(suggestion, 'suggestion for the uncovered requirement exists')
    await driver.waitForText(suggestion.suggested_name)
  })

  await driver.step('runs gap triage and shows the new gap prioritised', async () => {
    await driver.act('clickCardButton', 'div.rounded-xl', 'Gap triage', 'Run agent')
    await driver.waitForToast('Gap triage completed in 2 steps')
    await driver.waitForText('Open gaps')
    await driver.waitForText(SMOKE.gapTitle)
    await driver.waitForText('Due within 14 days')
    await driver.waitForText('Prioritise by deadline')
    const runs = await api('/agents/runs')
    const run = runs.find((item) => item.agent_name === 'gap_triage' && item.status === 'completed')
    driver.assert(run, 'gap triage run should exist via API')
  })

  await driver.step('runs impact analysis for the new document', async () => {
    await driver.eval(`(() => {
      // Pick the agent card (it has the document select), not a run-history card.
      const card = window.__rf
        .matchingCards('div.rounded-xl', 'Impact analysis')
        .find((candidate) => candidate.querySelector('select'));
      if (!card) throw new Error('Impact analysis agent card with select not found');
      const select = card.querySelector('select');
      const option = Array.from(select.options).find((item) => item.textContent.includes(${JSON.stringify(SMOKE.documentTitle)}));
      if (!option) throw new Error('New document option missing in impact analysis');
      const descriptor = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
      descriptor.set.call(select, option.value);
      select.dispatchEvent(new Event('change', { bubbles: true }));
      return option.textContent;
    })()`)
    await driver.act('clickCardButton', 'div.rounded-xl', 'Impact analysis', 'Run agent')
    await driver.waitForToast('Impact analysis completed in 3 steps')
    await driver.waitForText('Requirements in scope')
    await driver.waitForText('Affected obligations')
    await driver.waitForText('Requirements with no obligation yet')
    await driver.waitForText(SMOKE.requirementTwoRef)
    await driver.waitForText('Check control coverage')
    await driver.waitForText('Unmapped obligations')
    const runs = await api('/agents/runs')
    const run = runs.find((item) => item.agent_name === 'impact_analysis' && item.status === 'completed')
    driver.assert(run, 'impact analysis run should exist via API')
    const detail = await api(`/agents/runs/${run.run_id}`)
    driver.assert(detail.input_payload.document_id === SMOKE.documentId, 'document_id sent to agent')
    driver.assert(detail.output_payload.requirements_in_scope === 2, 'two requirements in scope')
    driver.assert(detail.output_payload.affected_obligations.length === 1, 'one affected obligation')
    driver.assert(
      detail.output_payload.requirements_without_obligation.some(
        (item) => item.reference_code === SMOKE.requirementTwoRef,
      ),
      'uncovered requirement reported by impact analysis',
    )
  })
}

async function testAudit(driver) {
  console.log('\nAudit Log')
  await driver.act('clickNav', 'Audit Log')
  await driver.waitForText('Export CSV')
  await driver.waitForText('approval.approved')

  await driver.step('shows events from every UI action', async () => {
    const expectedActions = [
      'circular.ingested',
      'document.created',
      'requirement.extracted',
      'relationship.created',
      'obligation.created',
      'obligation.updated',
      'control.created',
      'mapping.created',
      'mapping.deleted',
      'assessment.created',
      'gap.created',
      'gap.resolved',
      'gap.reopened',
      'task.created',
      'task.updated',
      'evidence.created',
      'approval.requested',
      'approval.approved',
      'approval.rejected',
      'agent_run.completed',
    ]
    // The UI table should surface every action performed in this run.
    const body = await driver.text()
    for (const action of expectedActions) {
      driver.assert(body.includes(action), `audit page should display ${action}`)
    }
    // Independently confirm the backend persisted the events.
    const logs = await api('/audit-logs?limit=500')
    for (const action of expectedActions) {
      driver.assert(
        logs.some((entry) => entry.action === action),
        `API audit log contains ${action}`,
      )
    }
  })

  await driver.step('filters by search, target type and exports CSV', async () => {
    const totalRows = await driver.eval('document.querySelectorAll("tbody tr").length')
    driver.assert(totalRows > 20, `expected seeded + UI audit rows, got ${totalRows}`)
    const search = await driver.eval(`(() => {
      const input = document.querySelector('input[aria-label="Search audit log"]');
      if (!input) throw new Error('Audit search input missing');
      const descriptor = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
      descriptor.set.call(input, 'approval.approved');
      input.dispatchEvent(new Event('input', { bubbles: true }));
      return input.value;
    })()`)
    driver.assert(search === 'approval.approved', 'search input accepted value')
    await driver.waitFor(
      `Array.from(document.querySelectorAll('tbody tr')).every((row) => row.innerText.includes('approval.approved'))`,
      { label: 'audit rows filtered to approval.approved' },
    )
    const filteredRows = await driver.eval('document.querySelectorAll("tbody tr").length')
    driver.assert(filteredRows >= 1 && filteredRows < totalRows, 'search narrowed results')

    // Clear search then filter by target type chip.
    await driver.eval(`(() => {
      const input = document.querySelector('input[aria-label="Search audit log"]');
      const descriptor = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
      descriptor.set.call(input, '');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    })()`)
    await driver.waitFor(
      `document.querySelectorAll('tbody tr').length === ${totalRows}`,
      { label: 'audit rows restored after clearing search' },
    )
    await driver.eval(`(() => {
      const buttons = Array.from(document.querySelectorAll('main button'));
      const chip = buttons.find((b) => window.__rf.norm(b.innerText).startsWith('Approval '));
      if (!chip) throw new Error('Approval target filter chip missing');
      chip.click();
    })()`)
    await driver.waitFor(
      `Array.from(document.querySelectorAll('tbody tr')).length > 0 && Array.from(document.querySelectorAll('tbody tr')).every((row) => row.innerText.includes('Approval'))`,
      { label: 'audit rows filtered to approval target type' },
    )
    const typeRows = await driver.eval('document.querySelectorAll("tbody tr").length')
    driver.assert(typeRows >= 3, `expected approval target rows, got ${typeRows}`)

    // Export the filtered view as CSV.
    await driver.act('clickButton', 'Export CSV')
    await driver.waitForToast(`Exported ${typeRows} audit event`)
    driver.assert((await driver.act('toastText')).includes('to CSV.'), 'CSV export toast shown')

    // Reset filter.
    await driver.eval(`(() => {
      const buttons = Array.from(document.querySelectorAll('main button'));
      const chip = buttons.find((b) => window.__rf.norm(b.innerText).startsWith('All targets '));
      if (!chip) throw new Error('All targets chip missing');
      chip.click();
    })()`)
    await driver.waitFor(
      `document.querySelectorAll('tbody tr').length === ${totalRows}`,
      { label: 'audit rows restored' },
    )
  })
}

async function testSettings(driver) {
  console.log('\nSettings')
  await driver.act('clickNav', 'Settings')
  await driver.waitForText('Development access mode')
  await driver.waitForText('31 tables')

  await driver.step('displays workspace, database and access disclosures', async () => {
    await driver.assertText('Aurora Bank')
    await driver.assertText('Not enabled yet')
    await driver.assertText('Dev actor switcher only')
    await driver.assertText('Users & roles')
    await driver.assertText('Bank context')
    await driver.assertText('PostgreSQL')
  })

  await driver.step('switches actor from the settings table and persists it', async () => {
    const actorBefore = await driver.eval(`(() => {
      const select = document.querySelector('select[aria-label="Acting user"]');
      return select.options[select.selectedIndex].textContent.trim();
    })()`)
    driver.assert(actorBefore.includes('Vikram Mehra'), `expected Vikram before switch, got ${actorBefore}`)
    // Click the Switch button in Sneha's row.
    await driver.eval(`(() => {
      const row = window.__rf.row('Sneha Iyer');
      return window.__rf.clickButton('Switch', row);
    })()`)
    await driver.waitForText('Now acting as Sneha Iyer')
    await driver.waitFor(
      `document.querySelector('select[aria-label="Acting user"]').selectedOptions[0].textContent.includes('Sneha Iyer')`,
      { label: 'header actor select reflects Sneha' },
    )
    await driver.waitForText('Sneha Iyer · Compliance Reviewer')
    const stored = await driver.eval('window.localStorage.getItem("regulaflow.actorId")')
    const meta = await api('/meta')
    driver.assert(
      stored === meta.users.find((user) => user.full_name === 'Sneha Iyer').id,
      'actor id persisted in localStorage',
    )
    // Reload: stays in Settings as Sneha.
    await driver.reload()
    await driver.waitForText('Development access mode', 30000)
    await driver.waitFor(
      `document.querySelector('select[aria-label="Acting user"]').selectedOptions[0].textContent.includes('Sneha Iyer')`,
      { label: 'actor persists after reload' },
    )
    // Return to Vikram for the remaining checks.
    await driver.act('selectAria', 'Acting user', 'Vikram Mehra')
    await driver.waitForText('Now acting as Vikram Mehra')
    await driver.waitForText('Vikram Mehra · Operations Analyst')
  })
}

async function testFinalDashboard(driver, before) {
  console.log('\nFinal dashboard consistency')
  await driver.act('clickNav', 'Dashboard')
  await driver.waitForText('Platform modules')
  const summary = await api('/dashboard')
  const counts = summary.counts
  await driver.step('dashboard counts reflect every mutation made through the UI', async () => {
    await driver.assertText(`${counts.circulars} circulars · ${counts.documents} documents · ${counts.requirements} requirements`)
    await driver.assertText(`${counts.obligations} active obligations`)
    await driver.assertText(`${counts.controls} controls · ${counts.mappings} mappings`)
    await driver.assertText(`${counts.assessments} assessments · ${counts.open_gaps} open gaps`)
    await driver.assertText(`${counts.evidence} evidence items`)
    await driver.assertText(`${counts.agent_runs} agent runs`)
    driver.assert(counts.circulars === before.circulars + 1, 'one circular added')
    driver.assert(counts.documents === before.documents + 1, 'one document added')
    driver.assert(counts.requirements === before.requirements + 2, 'two requirements added')
    driver.assert(counts.obligations === before.obligations + 1, 'one obligation added')
    driver.assert(counts.controls === before.controls + 1, 'one control added')
    driver.assert(counts.mappings === before.mappings + 1, 'net one mapping added after delete')
    driver.assert(counts.assessments === before.assessments + 1, 'one assessment added')
    driver.assert(counts.open_gaps === before.open_gaps + 1, 'one open gap added')
    driver.assert(counts.evidence === before.evidence + 1, 'one evidence item added')
    driver.assert(counts.agent_runs === before.agent_runs + 3, 'three agent runs added')
    driver.assert(counts.audit_events > before.audit_events + 10, 'audit log grew')
    await driver.assertText('Recent activity')
  })
}

main().catch((error) => {
  console.error('Fatal error:', error)
  process.exit(1)
})
