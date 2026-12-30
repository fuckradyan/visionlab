// Run from visionlab_demo_check.py on a fresh CI deployment only.
const assert = require("node:assert/strict");
const { chromium } = require("playwright-core");
const { setTimeout: delay } = require("node:timers/promises");
const [url, mode] = process.argv.slice(2);
assert.match(url, /^http:\/\/127\.0\.0\.1:\d+\/$/);
assert.ok(!["8080", "18080"].includes(new URL(url).port));
const accounts = JSON.parse(require("node:fs").readFileSync(0, "utf8"));

async function check(browser, role) {
  const page = await browser.newPage({baseURL: url});
  await page.context().route("**/*", route => route.request().url().startsWith(url) ? route.continue() : route.abort());
  await page.goto(url);
  await page.locator('input[type=email], input[name=email]').first().fill("animals-"+role+"@example.test");
  await page.locator('input[type=password]').fill(accounts[role]);
  await page.getByText("Войти", {exact:true}).click();
  if (role === "admin") await page.getByText("Учебные кабинеты", {exact:true}).click();
  await page.getByText("Животные · Кто на фото?", {exact:true}).first().waitFor();
  const api = page.request;
  const response = await api.get("visionlab/school/");
  assert.equal(response.status(), 200);
  const dashboard = await response.json();
  assert.equal(dashboard.role, role === "guest" ? "student" : role);
  const projects = dashboard.projects;
  assert.equal(projects.length, role === "guest" ? 1 : 2);
  for (const project of projects) {
    assert.equal(project.tasks.length, 90);
    assert.deepEqual(project.labels, ["Кошка","Птица","Собака"]);
    const runs = "visionlab/projects/"+project.id+"/experiments/";
    if (role === "guest") {
      assert.equal(project.kind, 0);
      assert.equal(project.done, 0);
      assert.deepEqual((await (await api.get(runs)).json()).runs, []);
    }
    if (role !== "student") continue;
    assert.equal(project.done, 90);
    if (mode === "first") {
      await page.goto(url+"?school=1&view=student&project="+project.id+"&stage=data");
      await page.locator(".school-picture img").first().evaluate(img => img.decode());
      const csrf = (await page.context().cookies()).find(c=>c.name.includes("csrf")).value;
      const start = await api.post(runs, {headers: {"X-CSRFToken": csrf}, data: {
        ...project.template, task:project.kind, source:"project", epochs:1
      }});
      if (start.status() !== 202) throw Error("Start failed: "+start.status()+" "+(await start.text()).slice(0,150));
    }
    const deadline = Date.now()+120000;
    while (true) {
      const history = (await (await api.get(runs)).json()).runs;
      assert.equal(history.length, 1);
      const run = history[0];
      if (run.state === "done") {
        assert.deepEqual(run.sizes,{train:54,validation:18,test:18});
        assert.ok(Number.isFinite(run.testAccuracy));
        assert.match(run.artifact.sha256,/^[a-f0-9]{64}$/);
        break;
      }
      if (run.state === "failed" || Date.now()>deadline) throw Error("Unexpected training state "+run.state);
      await delay(500);
    }
  }
  console.log(mode,role,"OK",projects.length,"projects");
  await page.context().close();
}

(async () => {
  const browser = await chromium.launch();
  try {
    for (const role of ["admin","teacher","student","guest"]) await check(browser,role);
  } finally { await browser.close(); }
})().catch(err=>{console.error(err.message); process.exitCode=1;});
