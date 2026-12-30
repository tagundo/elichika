// Isolated browser contract test; all account and password responses are fake.
// Run: NODE_PATH=<playwright installation> node webui/native_local_browser_test.js
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require('playwright')

const root = path.resolve(__dirname)
const origin = 'http://127.0.0.1:18942'
const generatedPassword = 'SifasQa123456789'
let revealCount = 0
let setCount = 0
let loginCount = 0
let managed = false
let nativeAuthorized = true
let nativeLanguageMode = 'normal'
// what the server is set to (the Android app writes its own language there and opens the pages without ?l=)
const serverLanguage = 'ko'

// logged_in_user.html the way the server renders it: its language is ?l=, else the one of the server
function userPage(url, panel) {
    const requested = url.searchParams.get('l')
    const lang = ['en', 'ko', 'ja'].includes(requested) ? requested : serverLanguage
    return fs.readFileSync(path.join(root, 'user/logged_in_user.html'), 'utf8').replace('{{ .body | noescape }}', panel)
        .replace('{{ $lang := "" }}{{ with .lang }}{{ $lang = . }}{{ end }}', '').replaceAll('{{ $lang }}', lang).replace(/\{\{ T \$lang "([^"]*)" \}\}/g, '$1')
}

async function main() {
    const browser = await chromium.launch({executablePath: process.env.CHROMIUM_EXECUTABLE || undefined, headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage']})
    try {
        const page = await browser.newPage()
        const errors = []
        page.on('pageerror', error => errors.push(error.message))
        await page.addInitScript(() => {
            Object.defineProperty(navigator, 'clipboard', {value: {writeText: async text => { window.fixtureCopiedText = text }}})
        })
        const fixture = async route => {
            const request = route.request()
            const url = new URL(request.url())
            let body
            let contentType = 'application/json'
            if (url.pathname === '/webui/user/native_accounts') {
                if (!nativeAuthorized) { await route.fulfill({status: 403, body: ''}); return }
                body = JSON.stringify({accounts: [{user_id: 123456789, rank: 42}, {user_id: 222222222, rank: 9}], language: serverLanguage})
            }
            else if (url.pathname === '/webui/user/login' && request.method() === 'POST') {
                loginCount++
                assert.match(request.postData(), /123456789/)
                assert(!request.postData().includes(generatedPassword))
                body = JSON.stringify({response: 'fixture-session-key', error: null})
            } else if (url.pathname === '/webui/user/login') {
                contentType = 'text/html'; body = fs.readFileSync(path.join(root, 'user/login.html'), 'utf8')
            } else if (url.pathname === '/webui/native_local.js') {
                if (nativeLanguageMode === 'missing') { await route.fulfill({status: 404, body: ''}); return }
                if (nativeLanguageMode === 'throwing') { await route.fulfill({status: 200, contentType: 'text/javascript', body: 'function apply_native_language(){throw new Error("optional translation fixture failure")}'}); return }
                contentType = 'text/javascript'; body = fs.readFileSync(path.join(root, 'native_local.js'), 'utf8')
            } else if (url.pathname === '/webui/webui.css') {
                contentType = 'text/css'; body = fs.readFileSync(path.join(root, 'webui.css'), 'utf8')
            } else if (url.pathname === '/webui/user/native_connection') body = JSON.stringify({user_id: 123456789, server_address: 'http://127.0.0.1:8080', address_note: 'fixture reachable address', has_managed_password: managed, server_public_key: '-----BEGIN PUBLIC KEY-----\nfixture\n-----END PUBLIC KEY-----'})
            else if (url.pathname === '/webui/user/native_password/set') {
                setCount++
                assert.match(request.postData(), /confirm_password_change/)
                managed = true
                body = JSON.stringify({has_managed_password: true})
            } else if (url.pathname === '/webui/user/native_password/reveal') {
                revealCount++
                body = JSON.stringify({password: generatedPassword})
            } else if (url.pathname === '/webui/user' || url.pathname === '/webui/user/client_connection') {
                contentType = 'text/html'
                const panel = url.pathname.endsWith('client_connection') ? fs.readFileSync(path.join(root, 'user/native_connection.html'), 'utf8') : '<p id="fixture-account-hub">Account hub</p>'
                body = userPage(url, panel)
            } else if (url.pathname === '/webui/admin/native_access') body = JSON.stringify({native_local: true})
            else if (url.pathname === '/webui/admin/config_editor') {
                contentType = 'text/html'
                body = fs.readFileSync(path.join(root, 'admin/logged_in_admin.html'), 'utf8').replace('{{ .body | noescape }}', '<input id="fixture-config" value="existing">').replace(/\{\{ T \.lang "([^"]*)" \}\}/g, '$1')
            } else if (request.method() === 'POST') body = JSON.stringify({response: 'fixture answer', error: null})
            else { body = ''; contentType = 'text/css' }
            await route.fulfill({status: 200, contentType, body})
        }
        await page.route(origin + '/**', fixture)
        await page.goto(origin + '/webui/user/login?l=en')
        await page.locator('body[data-elichika-local-access="true"]').waitFor()
        assert.equal(await page.locator('#login_form').isVisible(), false)
        await page.locator('#native-account-filter').fill('123')
        assert.equal(await page.locator('#native-account-list button:visible').count(), 1)
        await page.locator('#native-account-list button:visible').click()
        await page.locator('#fixture-account-hub').waitFor()
        assert.equal(loginCount, 1)
        await page.goto(origin + '/webui/user/client_connection?l=en')
        await page.waitForFunction(() => document.getElementById('native-client-address').value !== '')
        assert.equal(revealCount, 0)
        assert.equal(setCount, 0)
        assert.equal(await page.locator('#native-client-password').inputValue(), '')
        assert.equal(await page.locator('#native-client-password').getAttribute('type'), 'password')
        assert.equal(await page.locator('#native-reveal-password').isDisabled(), true)
        await page.locator('details').first().locator('summary').click()
        await page.getByRole('button', {name: 'Set / generate client login password', exact: true}).click()
        assert.equal(setCount, 0)
        await page.locator('#native-confirm-password').check()
        await page.locator('#native-new-password').fill('Abcd_1234')
        await page.getByRole('button', {name: 'Set / generate client login password', exact: true}).click()
        assert.equal(setCount, 0)
        await page.locator('#native-new-password').fill('Abcdé1234')
        await page.getByRole('button', {name: 'Set / generate client login password', exact: true}).click()
        assert.equal(setCount, 0)
        await page.locator('#native-new-password').fill('')
        await page.getByRole('button', {name: 'Set / generate client login password', exact: true}).click()
        await page.waitForFunction(() => !document.getElementById('native-reveal-password').disabled)
        assert.equal(setCount, 1)
        assert.equal(revealCount, 0)
        await page.locator('#native-reveal-password').click()
        await page.waitForFunction(() => document.getElementById('native-client-password').type === 'text')
        assert.equal(await page.locator('#native-client-password').inputValue(), generatedPassword)
        await page.locator('#native-reveal-password').click()
        assert.equal(await page.locator('#native-client-password').inputValue(), '')
        await page.locator('#native-copy-connection').click()
        await page.waitForFunction(() => !!window.fixtureCopiedText)
        const copied = await page.evaluate(() => window.fixtureCopiedText)
        assert(copied.includes('http://127.0.0.1:8080') && copied.includes('123456789') && copied.includes(generatedPassword))
        assert(!copied.includes('0.0.0.0') && !copied.includes('PUBLIC KEY'))
        assert.equal(await page.evaluate(() => Object.values(localStorage).some(value => value.includes('SifasQa123456789')) || Object.values(sessionStorage).some(value => value.includes('SifasQa123456789'))), false)
        await page.goto(origin + '/webui/user/client_connection?l=ko')
        await page.getByRole('heading', {name: '다른 기기·앱에서 이어하기'}).waitFor()
        // on a phone every field and button is high enough for a finger, and nothing needs sideways scrolling
        await page.setViewportSize({width: 390, height: 844})
        const small = await page.evaluate(() => {
            document.querySelectorAll('details').forEach(details => { details.open = true })
            const found = []
            document.querySelectorAll('input:not([type=checkbox]), select, button, textarea, summary').forEach(node => {
                const box = node.getBoundingClientRect()
                if (box.width > 0 && box.height > 0 && box.height < 44) found.push(node.outerHTML.slice(0, 80) + ' ' + box.height)
            })
            document.querySelectorAll('input[type=checkbox]').forEach(node => {
                const box = node.getBoundingClientRect()
                if (box.width > 0 && box.height < 24) found.push(node.outerHTML.slice(0, 80) + ' ' + box.height)
            })
            if (document.documentElement.scrollWidth > innerWidth) found.push('the page scrolls sideways')
            document.querySelectorAll('details').forEach(details => { details.open = false })
            return found
        })
        assert.deepEqual(small, [])
        await page.setViewportSize({width: 1280, height: 720})
        assert.equal(new URL(page.url()).searchParams.get('l'), 'ko')
        assert.equal(revealCount, 2)
        assert.equal(await page.locator('#native-client-password').inputValue(), '')
        await page.goto(origin + '/webui/admin/config_editor?l=en')
        await page.locator('body[data-elichika-local-access="true"]').waitFor()
        assert.equal(await page.locator('#fixture-config').isVisible(), true)
        // the answer to a form is in the language of the page: every request carries its ?l=, once
        for (const [address, action, expected] of [
            ['/webui/admin/config_editor?l=ko', './edit_config', '/webui/admin/edit_config?l=ko'],
            ['/webui/admin/config_editor?l=ja', './add_notice?l=ja', '/webui/admin/add_notice?l=ja'],
            ['/webui/user/client_connection?l=ja', 'transfer', '/webui/user/transfer?l=ja'],
        ]) {
            await page.goto(origin + address)
            const [request] = await Promise.all([page.waitForRequest(request => request.method() === 'POST' && !request.url().includes('native_')),
                page.evaluate(action => { alert = () => {}; submit_form(null, action) }, action)])
            assert.equal(request.url(), origin + expected)
        }
        for (const mode of ['missing', 'throwing']) {
            nativeLanguageMode = mode
            await page.goto(origin + '/webui/user/login?l=en')
            await page.locator('body[data-elichika-local-access="true"]').waitFor()
            assert.equal(await page.locator('#login_form').isVisible(), false)
            assert.equal(await page.locator('#user_password').evaluate(input => input.getClientRects().length), 0)
            assert.equal(await page.locator('#native-account-picker').isVisible(), true)
        }
        nativeLanguageMode = 'normal'
        nativeAuthorized = false
        await page.goto(origin + '/webui/user/login?l=en')
        await page.locator('#login_form:visible').waitFor()
        assert.equal(await page.locator('#native-account-picker').isVisible(), false)
        assert.equal(await page.locator('#user_password').isVisible(), true)
        // An app that opens the pages without ?l= (Android) gets the language of the server, also when the
        // page had stored "en" by itself before. A language the user picks in the page is kept.
        nativeAuthorized = true
        const context = await browser.newContext()
        const fresh = await context.newPage()
        fresh.on('pageerror', error => errors.push(error.message))
        await fresh.route(origin + '/**', fixture)
        await fresh.goto(origin + '/webui/user/login')
        await fresh.getByRole('heading', {name: '이 기기의 계정 선택'}).waitFor()
        // a page that needs a login first passes its ?l= on to it
        await fresh.goto(origin + '/webui/user?l=ja')
        await fresh.waitForURL(url => url.pathname === '/webui/user/login')
        await fresh.getByRole('heading', {name: 'この端末のアカウントを選択'}).waitFor({timeout: 5000})
        await fresh.goto(origin + '/webui/user/login')
        await fresh.evaluate(() => {
            localStorage.setItem('user_locale', 'en')
            sessionStorage.setItem('user_session_key', 'fixture-session-key')
            sessionStorage.setItem('user_id', '123456789')
        })
        await fresh.reload()
        await fresh.getByRole('heading', {name: '이 기기의 계정 선택'}).waitFor()
        await fresh.goto(origin + '/webui/user')
        await fresh.waitForURL(url => url.searchParams.get('l') === 'ko')
        await fresh.locator('#fixture-account-hub').waitFor()
        assert.equal(await fresh.locator('#user_locale').inputValue(), 'ko')
        assert.equal(await fresh.evaluate(() => document.documentElement.lang), 'ko')
        assert(!(await fresh.content()).includes('{{'))
        await fresh.locator('#user_locale').selectOption('ja')
        await fresh.waitForURL(url => url.searchParams.get('l') === 'ja')
        await fresh.goto(origin + '/webui/user')
        await fresh.waitForURL(url => url.searchParams.get('l') === 'ja')
        await fresh.goto(origin + '/webui/user/login')
        await fresh.getByRole('heading', {name: 'この端末のアカウントを選択'}).waitFor()
        // a language picked in a version that did not mark it as picked is kept as well
        await fresh.evaluate(() => { localStorage.clear(); localStorage.setItem('user_locale', 'ja') })
        await fresh.goto(origin + '/webui/user')
        await fresh.waitForURL(url => url.searchParams.has('l'))
        assert.equal(new URL(fresh.url()).searchParams.get('l'), 'ja')
        await context.close()
        assert.equal(errors.length, 0, errors.join('\n'))
        console.log(JSON.stringify({ok: true, accountClickLogin: loginCount === 1, explicitPasswordChange: setCount === 1, lazyPasswordReads: revealCount === 2, plaintextBrowserStorage: false, nativeAdminWithoutPassword: true}))
    } finally { await browser.close() }
}
main().catch(error => { console.error(error.stack); process.exitCode = 1 })
