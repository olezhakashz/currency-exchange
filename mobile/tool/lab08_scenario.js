// Lab 08 evidence run: drives the real Flutter app (web build, Pixel 7 screen)
// against the running service, the database and the NBP test substitute.
// Coordinates are CSS pixels for that screen.
// Setup (from backend/, .env as in docs/m2-evidence.md section 2):
//   python tools/fake_nbp.py --port 8090 --mode down
//   python seed.py --reset --no-sample
//   uvicorn app.main:create_app --factory --port 8000 2>&1 | tee server.log   (CORS_ORIGINS=http://127.0.0.1:8080)
//   app: flutter build web --no-web-resources-cdn --dart-define=API_BASE_URL=http://127.0.0.1:8000
//        python -m http.server 8080 --bind 127.0.0.1   (in build/web)
//   run: SERVER_LOG=server.log DEMO_PASSWORD=... node lab08_scenario.js
// Needs Node with Playwright and Chromium. Uses lib.js from Lab 06.
const { execSync } = require('child_process');
const { start, shot } = require('./lib');
const LOG = require('path').resolve(process.env.SERVER_LOG || 'server.log');
const FAKE = process.env.FAKE_NBP || 'http://127.0.0.1:8090';
const WAIT = Number(process.env.NBP_REFRESH_SECONDS || 5) + 1;
const sh = (cmd) => execSync(cmd, { encoding: 'utf8' }).trim();
const mark = (t) => execSync(`echo "=== CLIENT STEP: ${t} ===" >> ${LOG}`);
const nbp = (mode, lag) => { mark(`NBP substitute: mode ${mode}, lag ${lag}`);
  sh(`curl -s ${FAKE}/_lag/${lag}; curl -s ${FAKE}/_mode/${mode}; sleep ${WAIT}`); };
const tab = { rates: 69, wallet: 206, account: 343 };
(async () => {
  const { b, ctx, p } = await start();
  const tap = async (x, y, wait = 800) => { await p.mouse.click(x, y); await p.waitForTimeout(wait); };
  const back = () => tap(28, 28, 1200);

  mark('1 log in while NBP is down and nothing is saved');
  await tap(206, 247, 300); await p.keyboard.type(process.env.DEMO_PASSWORD || 'demo-pass-2026');
  await tap(206, 315, 2500); await shot(p, '01-rates-source-unavailable');

  mark('2 NBP back (newest table: previous working day); Try again');
  nbp('ok', 1);
  await tap(206, 509, 2500); await shot(p, '02-rates-from-nbp');

  mark('3 EUR history, 30 days');
  await tap(206, 297, 2500); await shot(p, '03-history-30-days');
  mark('4 EUR history, 90 days');
  await tap(309, 172, 2500); await shot(p, '04-history-90-days');
  await back();

  mark('5 NBP publishes today, but is down when the service asks; refresh rates');
  nbp('down', 0);
  await tap(388, 28, 2500); await shot(p, '05-rates-nbp-down-saved');

  mark('6 GBP history while NBP down: only what is saved');
  await tap(206, Number(process.env.GBP_Y || 481), 2500); await shot(p, '06-history-nbp-down');

  mark('7 buy 100 GBP while NBP is down (saved rate; write path does not call NBP)');
  await tap(326, 100, 1500); await shot(p, '07-order-form');
  await tap(206, Number(process.env.SUBMIT_Y || 288), 2500); await shot(p, '08-order-confirmed-nbp-down');
  await back(); await back();

  mark('8 wallet (authenticated read)');
  await tap(tab.wallet, 800, 2500); await shot(p, '09-wallet');

  mark('9 order with the connection lost: result not known (Week 08)');
  await tap(tab.rates, 800, 2500);
  await tap(206, Number(process.env.EUR_Y || 426), 2500);
  await tap(326, 100, 1500);
  await ctx.setOffline(true);
  await tap(206, Number(process.env.SUBMIT_Y || 288), 4000); await shot(p, '10-order-result-unknown');
  await ctx.setOffline(false);
  mark('10 back online: ask the service for the outcome of the same requestId');
  await tap(299, Number(process.env.CHECK_Y || 531), 2500); await shot(p, '11-order-outcome-not-found');
  mark('11 send again with the same requestId');
  await tap(206, Number(process.env.SUBMIT_Y || 288), 2500); await shot(p, '12-order-confirmed-after-retry');
  await back(); await back();

  mark('12 our own service unreachable (phone offline): a different message');
  await ctx.setOffline(true);
  await tap(388, 28, 6000); await shot(p, '13-rates-no-connection-to-service');
  await ctx.setOffline(false);

  mark('13 NBP recovers: refresh gets today\'s table');
  nbp('ok', 0);
  await tap(206, 537, 3000); await shot(p, '14-rates-recovered');
  await b.close();
})();
