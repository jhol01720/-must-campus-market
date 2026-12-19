/* Screenshot of the book photo shown by a real browser for the labeled test set. */
const fs = require("node:fs");
const {chromium} = require("../web/node_modules/playwright-core");
(async () => {
    const [source, destination] = process.argv.slice(2);
    const browser = await chromium.launch({
        executablePath: process.env.PLAYWRIGHT_BROWSER_PATH ||
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        headless: true,
    });
    try {
        const page = await browser.newPage({viewport: {width: 640, height: 480}});
        await page.setContent('<body style="margin:0;background:white;text-align:center"><img height="480" src="data:image/jpeg;base64,' +
            fs.readFileSync(source).toString("base64") + '"></body>');
        await page.locator("img").evaluate(im => im.decode());
        await page.screenshot({path: destination});
    } finally {
        await browser.close();
    }
})().catch(e => { console.error(e); process.exitCode = 1; });
