// Local-only React/Playwright acceptance harness. W6_WEB_MODULES is W0's installed node_modules.
const assert = require('node:assert/strict')
const {spawn} = require('node:child_process')
const {mkdtemp, rm, writeFile} = require('node:fs/promises')
const net = require('node:net')
const os = require('node:os')
const path = require('node:path')
const {expect} = require(path.join(process.env.W6_WEB_MODULES, '@playwright/test'))
const {chromium} = require(path.join(process.env.W6_WEB_MODULES, 'playwright'))
const {build} = require(path.join(process.env.W6_WEB_MODULES, 'esbuild'))

const root = path.resolve(__dirname, '../..')

async function freePort() {
  const server = net.createServer()
  await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve))
  const port = server.address().port
  await new Promise(resolve => server.close(resolve))
  return port
}

async function accept() {
  const assets = await mkdtemp(path.join(os.tmpdir(), 'scorekeeper-w6-'))
  let server, browser
  try {
    await build({
      stdin: {
        contents: `import React from 'react'; import {createRoot} from 'react-dom/client';
          import {ItineraryWorkspace} from './apps/web/src/itinerary/ItineraryWorkspace';
          createRoot(document.getElementById('root')).render(<ItineraryWorkspace
            suggestion={location.search ? {jobId:"synthetic-job",resultId:"synthetic-result"} : undefined} />);`,
        sourcefile: 'fixture.tsx', loader: 'tsx', resolveDir: root,
      },
      jsx: 'automatic', bundle: true, outfile: path.join(assets, 'fixture.js'),
      nodePaths: [process.env.W6_WEB_MODULES],
    })
    await writeFile(path.join(assets, 'index.html'), '<!doctype html><html lang="en"><meta charset="utf-8">' +
      '<meta name="viewport" content="width=device-width"><title>Synthetic itinerary</title>' +
      '<link rel="stylesheet" href="/fixture.css"><div id="root"></div><script src="/fixture.js"></script></html>')
    const port = await freePort()
    const origin = `http://127.0.0.1:${port}`
    server = spawn('python', ['-m', 'uvicorn', 'browser_fixture:app', '--app-dir', 'tests/itineraries',
      '--host', '127.0.0.1', '--port', String(port), '--no-access-log'], {
      cwd: root, env: {...process.env, W6_FIXTURE_ASSETS: assets}, windowsHide: true,
    })
    server.stderr.pipe(process.stderr)
    for (let attempt = 0; ; attempt += 1) {
      if (attempt === 80 || server.exitCode !== null) throw new Error('The fixture server did not start.')
      const response = await fetch(origin).catch(() => null)
      if (response?.ok) break
      await new Promise(resolve => setTimeout(resolve, 100))
    }
    browser = await chromium.launch({executablePath: process.env.W6_CHROMIUM_EXE})
    const desktop = await browser.newContext({viewport: {width: 1440, height: 950}})
    const page = await desktop.newPage()
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    await page.goto(origin)
    await page.getByLabel('Route name').fill('Synthetic morning route')
    await page.getByLabel('Event ID', {exact: true}).fill('synthetic-a')
    await page.getByRole('button', {name: 'Add assignment'}).click()
    await page.getByLabel('Selection for synthetic-a').selectOption('required')
    await page.getByLabel('Event ID', {exact: true}).fill('synthetic-b')
    await page.getByRole('button', {name: 'Add assignment'}).click()
    await page.getByLabel('Selection for synthetic-b').selectOption('final')
    await page.getByRole('button', {name: 'Save route'}).click()
    await expect(page.getByText('feasible · current', {exact: false})).toBeVisible({timeout: 10000})
    await page.getByRole('button', {name: 'Add estimate'}).click()
    await page.getByLabel('Amount (USD cents)').fill('1800')
    await page.getByRole('button', {name: 'Save expense'}).click()
    await expect(page.getByText('Net $126.77', {exact: true})).toBeVisible({timeout: 10000})

    const focus = page.getByRole('button', {name: 'Review and export'})
    const columns = () => page.locator('.tsw-columns').evaluate(node => {
      const [first, second] = [...node.children].map(child => child.getBoundingClientRect())
      return {adjacent: Math.abs(first.top - second.top) < 2}
    })
    assert.equal((await columns()).adjacent, true)
    await focus.focus()
    await page.setViewportSize({width: 720, height: 850})
    await expect(focus).toBeFocused()
    assert.equal((await columns()).adjacent, false)
    await page.setViewportSize({width: 390, height: 844})
    await expect(focus).toBeFocused()
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
    await page.keyboard.press('Tab')
    await expect(page.getByLabel('Event ID', {exact: true})).toBeFocused()
    await page.keyboard.press('Shift+Tab')
    await page.keyboard.press('Enter')
    const chooser = page.getByRole('dialog', {name: 'Review and export'})
    await chooser.getByLabel('Revision').selectOption('1')
    const file = page.waitForEvent('download')
    await chooser.getByRole('button', {name: 'Download calendar'}).click()
    assert.equal((await file).suggestedFilename(), 'itinerary-r1.ics')
    await page.request.post(origin + '/synthetic/relocate')
    await chooser.getByRole('button', {name: 'Download CSV'}).click()
    await expect(chooser.getByRole('alert')).toContainText('The assessment changed')
    await expect(chooser.getByLabel('Revision')).toHaveValue('')
    await chooser.getByRole('button', {name: 'Close'}).click()
    await expect(page.getByText('Relocation breaks the downstream connection', {exact: false})).toBeVisible({timeout: 10000})
    assert.deepEqual(errors, [])

    const mobile = await browser.newContext({viewport: {width: 390, height: 844}})
    const reopened = await mobile.newPage()
    await reopened.goto(origin)
    await reopened.getByRole('button', {name: 'Synthetic morning route Revision 2'}).click()
    await expect(reopened.getByLabel('Route name')).toHaveValue('Synthetic morning route')
    await reopened.goto(origin + '/?suggestion=1')
    await expect(reopened.getByRole('region', {name: 'Review suggested route'})).toBeVisible()
    await reopened.getByRole('button', {name: 'Adopt suggestion'}).click()
    await expect(reopened.getByRole('button', {name: 'Synthetic optimized trip Revision 1'})).toBeVisible()
    await reopened.reload()
    await expect(reopened.getByRole('button', {name: 'Synthetic morning route Revision 2'})).toBeVisible()
    await expect(reopened.getByRole('button', {name: 'Synthetic optimized trip Revision 1'})).toBeVisible()
    console.log('W6 Chromium passed: save/reprice, 1440/720/390 reflow, focus, calendar, stale export, reopen, adopt.')
  } finally {
    if (browser) await browser.close()
    if (server && server.exitCode === null) {
      const stopped = new Promise(resolve => server.once('exit', resolve))
      server.kill()
      await stopped
    }
    await rm(assets, {recursive: true, force: true})
  }
}

accept().catch(error => { console.error(error); process.exitCode = 1 })
