// Local synthetic replies. No native credentials, game, or OS clipboard.
const assert = require('node:assert/strict')
const path = require('node:path')
const { chromium } = require('playwright')

async function test() {
    const browser = await chromium.launch({executablePath: process.env.CHROMIUM_EXECUTABLE})
    try {
        for (const [lang, retry, script] of [
            ['ko', '다시 시도', /[가-힣]/], ['ja', '再試行', /[ぁ-ン]/], ['en', 'Try again', /[a-z]/]
        ]) {
            const page = await browser.newPage()
            page.setDefaultTimeout(6000)
            let read = false
            let mode = 'network'
            const errors = []
            page.on('pageerror', err => errors.push(err.message))
            await page.route('**/*', route => {
                const url = new URL(route.request().url())
                switch (url.pathname) {
                case '/webui/user/login':
                    return route.fulfill({path: path.join(__dirname, 'user/login.html')})
                case '/webui/native_local.js':
                    return route.fulfill({path: path.join(__dirname, 'native_local.js')})
                case '/webui/user/native_accounts':
                    if (read) return route.fulfill({json:{language:lang,accounts:[{user_id:17,rank:1}]}})
                    read = true
                    return route.fulfill({status:500,json:{language:lang,code:'accounts_unavailable',error:'raw detail'}})
                case '/webui/user/client_connection':
                    return route.fulfill({contentType:'text/html; charset=utf-8',path:path.join(__dirname,'user/native_connection.html')})
                case '/webui/user/native_connection':
                    return route.fulfill({json:{user_id:17,server_address:'',has_managed_password:true,
                        address_note:'Check the game server address in Server Settings.'}})
                case '/webui/user/native_password/set':
                case '/webui/user/native_password/reveal':
                    if (mode === 'network') return route.abort()
                    if (mode === 'html') return route.fulfill({status:503,body:'raw detail'})
                    if (mode === 'ok') return route.fulfill({json:{password:'mockOnly'}})
                    return route.fulfill({status:400,json:{code:mode,error:'raw detail'}})
                default: return route.fulfill({body:''})
                }
            })
            const base = 'http://127.0.0.1/webui/user/'
            await page.goto(base + 'login')
            const button = page.locator('#native-account-retry button')
            await button.waitFor()
            assert.equal(await button.textContent(), retry)
            assert.equal(await page.isVisible('#login_form'),false)
            await button.click()
            await page.waitForSelector('#native-account-list button')
            await page.evaluate(() => sessionStorage.setItem('user_id','17'))
            await page.goto(base + 'client_connection?l=' + lang)
            await page.waitForFunction(() => document.querySelector('#native-client-id').value === '17')
            assert.match(await page.textContent('#native-address-note'),script)
            const status = page.locator('#native-action-status')
            for (mode of ['network','html','choose_account','confirm_change','save_failed','unknown','no_password']) {
                await page.evaluate(async set => {
                    native_status('')
                    if (!set) return native_reveal_password()
                    document.getElementById('native-confirm-password').checked = true
                    document.getElementById('native-new-password').value = 'mockTest'
                    await native_set_password()
                },mode === 'confirm_change' || mode === 'save_failed')
                const text = await status.textContent()
                assert.match(text,script)
                assert.doesNotMatch(text,/raw detail|mockTest|Failed to fetch/)
                assert.equal(await page.isDisabled('#native-reveal-password'),mode === 'no_password')
                if (mode === 'save_failed') {
                    assert.equal(await page.inputValue('#native-new-password'),'mockTest')
                    assert.match(text,/8.*16/)
                }
            }
            mode = 'ok'
            await page.evaluate(async () => {
                native_password_available(true)
                Object.defineProperty(navigator,'clipboard',{value:{writeText:async () => {throw Error('raw detail')}}})
                document.execCommand = () => {throw Error('raw detail')}
                await native_copy_password()
            })
            assert.match(await status.textContent(),script)
            assert.doesNotMatch(await status.textContent(),/raw detail|mockOnly/)
            assert.equal(await page.locator('textarea:not(#native-public-key)').count(),0)
            assert.deepEqual(errors,[])
            await page.close()
            console.log('PASS',lang,'account retry, address, 7 password failures, clipboard denial and cleanup')
        }
    } finally { await browser.close() }
}
test().catch(error => {console.error(error);process.exitCode = 1})
