// Isolated Chromium test with fake local and remote account responses.
const assert = require('node:assert/strict')
const path = require('node:path')
const { chromium } = require('playwright')

async function test() {
    const browser = await chromium.launch({executablePath: process.env.CHROMIUM_EXECUTABLE})
    try {
        for (const [native, query, language, label, failure] of [
            [false, '', '', 'Login', 'Request failed.'],
            [false, '?l=ko-KR&other=1', '?l=ko', '로그인', '요청을 처리하지 못했습니다.'],
            [true, '', '?l=ja', 'ID 17 · ランク 9', 'リクエストに失敗しました。'],
            [true, '?l=ko', '?l=ko', 'ID 17 · 랭크 9', '요청을 처리하지 못했습니다.'],
        ]) {
            const page = await browser.newPage()
            page.setDefaultTimeout(5000)
            const errors = []
            const requests = []
            page.on('pageerror', err => errors.push(err.message))
            await page.route('**/*', route => {
                const req = route.request()
                const url = new URL(req.url())
                if (url.pathname === '/webui/user/native_accounts') {
                    return native ? route.fulfill({json: {language: 'ja', accounts: [{user_id: 17, rank: 9}]}})
                                  : route.fulfill({status: 403})
                }
                if (url.pathname === '/webui/user/login') {
                    if (req.method() === 'POST') {
                        requests.push(url.search)
                        return route.fulfill({status: 503})
                    }
                    return route.fulfill({path: path.join(__dirname, 'user/login.html')})
                }
                if (url.pathname === '/webui/native_local.js')
                    return route.fulfill({path: path.join(__dirname, 'native_local.js')})
                return route.fulfill({body: ''})
            })
            await page.goto('http://127.0.0.1/webui/user/login' + query)
            const button = page.locator(native ? '#native-account-list button' : '#login_form button')
            await button.waitFor()
            assert.equal(await button.textContent(), label)
            if (!native) await page.fill('#user_id', '17')
            const message = page.waitForEvent('dialog').then(async dialog => {
                await dialog.dismiss()
                return dialog.message()
            })
            await button.click()
            assert.equal(await message, failure + ' (503)')
            assert.deepEqual(requests, [language])
            assert.deepEqual(errors, [])
            await page.close()
        }
        console.log('PASS login language, native rank, request fallback, error messages (4 cases)')
    } finally {
        await browser.close()
    }
}
test().catch(e => { console.error(e); process.exitCode = 1 })
