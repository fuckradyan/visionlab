// Run against the dedicated local QA fixtures only. See VISIONLAB_CHECKS.md.
const {chromium, firefox, webkit} = require("playwright-core");
const assert = require("node:assert/strict");
const port = Number(process.env.VISIONLAB_CI_PORT ?? 18080);
assert.ok(Number.isInteger(port) && port > 1024 && port <= 65535 && port !== 8080);
const url = `http://127.0.0.1:${port}/`;
async function login(browser, account) {
  const context = await browser.newContext({viewport:{width:1280,height:840}});
  await context.route("**/*",route => new URL(route.request().url()).origin === new URL(url).origin
    ? route.continue() : route.abort());
  const page = await context.newPage();
  page.setDefaultTimeout(20000);
  page.on("pageerror", e => errors.push(e.message));
  await page.goto(url);
  await page.locator('input[type=email], input[name=email]').first().fill(account+"@example.test");
  await page.locator('input[type=password]').fill(process.env.VISIONLAB_QA_PASSWORD);
  await page.getByText("Войти",{exact:true}).click();
  if (account==="adminqa") await page.getByText("Учебные кабинеты",{exact:true}).click();
  await page.getByText("Shapes QA",{exact:true}).first().waitFor();
  const worker = await page.evaluate(async () => {
    if (!("serviceWorker" in navigator)) return false;
    return Boolean(await navigator.serviceWorker.getRegistration());
  });
  assert.equal(worker, false, "Classroom should use direct authenticated requests");
  return page;
}

const errors = [];
const text = (page, name) => page.getByText(name, {exact:true}).first();
const picture = ".school-picture";
const shape = ".school-picture g > :is(rect,polygon)";
const coords = page => page.locator(shape).evaluateAll(nodes => nodes.map(node =>
  node.tagName.toLowerCase() === "rect"
    ? ["x","y","width","height"].map(key => Number(node.getAttribute(key)))
    : node.getAttribute("points").split(/[ ,]+/).map(Number)));

async function scan(page, account) {
  await page.evaluate(require("node:fs").readFileSync(require.resolve("axe-core/axe.min.js"), "utf8"));
  const results = await page.evaluate(async () => (await window.axe.run(document,{
    runOnly:{type:"tag",values:["wcag2a","wcag2aa","wcag21a","wcag21aa"]},
  })).violations.map(v => [v.id,v.nodes.length,v.nodes[0].target]));
  assert.deepEqual(results, [], account + " " + JSON.stringify(results));
  for (const width of [640,320,1280]) {
    await page.setViewportSize({width,height:840});
    const overflow = await page.evaluate(() => [document.documentElement,document.querySelector(".vl.school")]
      .map(e => e.scrollWidth - e.clientWidth));
    assert.ok(overflow.every(x => x <= 1), account+" overflow "+width+" "+overflow);
  }
  console.log(account, "axe + reflow OK");
}

async function scale(page, zoom) {
  await page.evaluate(z => { document.documentElement.style.zoom = String(z); }, zoom);
  const img = page.locator(picture+" img");
  await img.scrollIntoViewIfNeeded();
  await page.waitForFunction(() => document.querySelector(".school-picture img")?.naturalWidth === 320);
  const box = await img.boundingBox();
  const svg = await page.locator(picture+" svg").boundingBox();
  for (const k of ["x","y","width","height"]) assert.ok(Math.abs(box[k]-svg[k]) < 1, k);
  return box;
}

async function reopen(page) {
  if (page.context().browser().browserType().name() === "firefox") {
    // Check a new document and the actual editor instead of the Firefox load event.
    const old = await page.evaluate(() => performance.timeOrigin);
    await page.reload({waitUntil:"commit"});
    await page.waitForFunction(origin => performance.timeOrigin !== origin, old);
  } else {
    await page.reload();
  }
  await page.locator(shape).first().waitFor();
  return page;
}

async function save(page) {
  await text(page,"Сохранить ответ").click();
  await text(page,"Сохранено").waitFor();
  return reopen(page);
}

async function spatial(page, polygon) {
  const title = polygon ? "Focus Polygon" : "Focus Box";
  await page.getByRole("link",{name:new RegExp(title)}).click();
  await page.locator(shape).first().waitFor();
  const initial = [polygon ? [20,20,80,20,50,80] : [20,20,60,60]];
  assert.deepEqual(await coords(page),initial,"Unexpected fixture, stopping before changes");
  const vertices = polygon ? [[10,10],[70,10],[40,70]] : [[10,10],[70,70]];
  const expected = polygon ? vertices.flat() : [10,10,60,60];
  let maxError = 0;
  for (const zoom of [1,1.25,1.5,2]) {
    const box = await scale(page,zoom);
    assert.ok(box.width >= 319 && box.width <= 320*zoom+1 && Math.abs(box.width/box.height-4/3)<0.01, title+" width "+box.width+" at "+zoom);
    for(const [x,y] of vertices) {
      const current = await page.locator(picture).boundingBox();
      assert.ok(Math.abs(current.y-box.y)<1 && Math.abs(current.x-box.x)<1, title+' moved during drawing');
      await page.mouse.click(current.x+current.width*x/100,current.y+current.height*y/100);
    }
    if(polygon) await text(page,"Замкнуть полигон").click();
    const [first,added] = await coords(page);
    assert.deepEqual(first,initial[0]);
    assert.equal(added.length, expected.length);
    added.forEach((v,i) => {
      const px = Math.abs(v-expected[i])*(i%2 ? 240 : 320)/100;
      maxError=Math.max(maxError,px);
      assert.ok(px<=1.01, title+" error "+px+"px");
    });
    await page.getByRole("button",{name:/^Убрать .* · 2$/}).click();
  }
  await scale(page,1);
  const summary = text(page,"Координаты с клавиатуры");
  await summary.focus();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  for (const [x,y] of vertices) {
    const form = page.locator(".vl-coordinates form").first();
    assert.ok(await form.locator("input[name=x]").evaluate(e => e===document.activeElement && parseFloat(getComputedStyle(e).outlineWidth)>0));
    await page.keyboard.press("Control+a");
    await page.keyboard.type(String(x));
    await page.keyboard.press("Tab");
    await page.keyboard.press("Control+a");
    await page.keyboard.type(String(y));
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await page.keyboard.press("Shift+Tab");
    await page.keyboard.press("Shift+Tab");
  }
  if(polygon) await text(page,"Замкнуть полигон").press("Enter");
  assert.deepEqual(await coords(page),[...initial,expected]);
  try {
    page = await save(page);
    await scale(page,2);
    assert.deepEqual(await coords(page),[...initial,expected]);
    await text(page,"Координаты области 2").press("Enter");
    await text(page,"X 10%, Y 10%").waitFor();
    assert.match(await page.locator(".school-editor").ariaSnapshot(), /X 10%, Y 10%/);
    await text(page,"Изменить область 2").click();
    await text(page,"Координаты с клавиатуры").press("Enter");
    const edit = page.locator(".vl-coordinates form").first();
    await edit.locator("input[name=x]").fill("12.5");
    await edit.locator("input[name=y]").fill("15");
    await text(page,"Применить точку 1").press("Enter");
    await text(page,"К рисованию").click();
    const changed = polygon ? [12.5,15,70,10,40,70] : [12.5,15,57.5,55];
    assert.deepEqual(await coords(page),[...initial,changed]);
  } finally {
    page = await reopen(page);
    if (JSON.stringify(await coords(page))===JSON.stringify([...initial,expected])) {
      await page.getByRole("button",{name:/^Убрать .* · 2$/}).click();
      page = await save(page);
      assert.deepEqual(await coords(page),initial);
    } else assert.deepEqual(await coords(page),initial,"Check synthetic QA annotation");
  }
  console.log(title,"keyboard + reopen + restore OK, max error px",maxError);
  return page;
}

async function test(engine) {
  const browser = await engine.launch();
  try {
    console.log(engine.name(),browser.version());
    for (const account of ["adminqa","tutor","anna"]) {
      let page = await login(browser,account);
      if (account==="adminqa") {
        await text(page,"Пользователи и журнал").click();
        await text(page,"Обновить показатели").waitFor();
      } else {
        assert.equal(await text(page,"Пользователи и журнал").count(),0);
        await page.getByRole("link",{name:/Shapes QA/}).click();
        if (account==="tutor") await text(page,"Редактировать проект").waitFor();
        else {
          await page.locator(picture+" img").waitFor();
          assert.equal(await text(page,"Редактировать проект").count(),0);
        }
      }
      await scan(page,account);
      if(account==="anna") {
        page = await spatial(page,false);
        page = await spatial(page,true);
      }
      await page.context().close();
    }
  } finally { await browser.close(); }
}

(async()=>{
  assert.ok(process.env.VISIONLAB_QA_PASSWORD,"Set VISIONLAB_QA_PASSWORD for synthetic accounts");
  for (const engine of [chromium,firefox,webkit]) await test(engine);
  assert.deepEqual(errors,[]);
})().catch(error => { console.error(error); process.exitCode=1; });
