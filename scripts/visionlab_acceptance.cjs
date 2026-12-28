// End-to-end acceptance. Only launch via visionlab_acceptance.py.
const {chromium, request} = require("playwright-core");
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {deflateSync, crc32} = require("node:zlib");
const {setTimeout: delay} = require("node:timers/promises");
const {VISIONLAB_CI_PORT: port, VISIONLAB_TEST_PROJECT: stack, VISIONLAB_QA_PASSWORD: password} = process.env;
assert.match(stack, /^visionlab-ci-[a-f0-9]{16}$/);
assert.ok(password && Number(port) > 1024 && !["8080","18080"].includes(port));
const compose = (...args) => execFileSync("docker",["compose","-p",stack,"-f","compose.visionlab.ci.yml",...args],
  {encoding:"utf8",timeout:60000}).trim();
const host = "http://127.0.0.1:" + port;
assert.equal(compose("port","nginx","8085"),"127.0.0.1:"+port);
const school = "/visionlab/school/";
const runs = id => "/visionlab/projects/"+id+"/experiments/";
const ready = "/visionlab/ready/?trainer=1";
const pass = (id, data) => console.log("AT-"+String(id).padStart(2,"0"),"PASS", JSON.stringify(data));
async function waitFor(test, seconds=100) {
  const end = Date.now()+seconds*1000;
  do {
    const value = await test();
    if(value) return value;
    await delay(350);
  } while(Date.now()<end);
  throw Error("Timeout: "+test.toString().slice(0,120));
}
function word(n) {
  const b = Buffer.alloc(4);
  b.writeUInt32BE(n);
  return b;
}
function chunk(type, bytes) {
  const data = Buffer.concat([Buffer.from(type),bytes]);
  return Buffer.concat([word(bytes.length),data,word(crc32(data))]);
}
function png(i,kind) {
  const raw=Buffer.alloc(96*289,210+i);
  for(let y=0;y<96;y++){
    raw[y*289]=0;
    for(let x=0;x<96;x++){
      const left = x>=10 && x<38 && y>=10 && y<38;
      const right = x>=58 && x<86 && y>=58 && y<86;
      if(kind ? left||right : (i%2 ? right:left)){
        const pos=y*289+1+x*3;
        raw.set(right?[225,10+i,10]:[10,10+i,225],pos);
      }
    }
  }
  return Buffer.concat([Buffer.from("89504e470d0a1a0a","hex"),
    chunk("IHDR",Buffer.concat([word(96),word(96),Buffer.from([8,2,0,0,0])])),
    chunk("IDAT",deflateSync(raw)),chunk("IEND",Buffer.alloc(0))]);
}
async function auth(name) {
  const http=await request.newContext({baseURL:host,timeout:15000});
  const csrf=async()=> (await http.storageState()).cookies.find(c=>c.name.includes("csrf")).value;
  const loginPage=await http.get("/user/login/");
  assert.equal(loginPage.headers()["x-frame-options"],"DENY");
  const login=await http.post("/user/login/",{maxRedirects:0,form:{email:name+"@example.test",password,csrfmiddlewaretoken:await csrf()}});
  assert.equal(login.status(),302);
  const dashboard=await http.get(school,{headers:{Origin:"https://unrelated.example.test"}});
  assert.equal(dashboard.status(),200);
  assert.equal(dashboard.headers()["access-control-allow-origin"],undefined);
  assert.match(dashboard.headers()["cache-control"],/no-store/);
  async function send(path, options={}, status=200) {
    const res=await http.fetch(path,{...options,headers:{"X-CSRFToken":await csrf(),...options.headers}});
    assert.equal(res.status(),status,path+" "+res.status()+" "+(await res.text()).slice(0,160));
    const data=await res.json();
    if(status>=400) assert.ok(data.code && data.message);
    return data;
  }
  return {http,get:(path,code)=>send(path,{},code),
    post:(path,data,code=200,key)=>send(path,{method:"POST",data,headers:key?{"Idempotency-Key":key}:{}},code),
    upload:(project,images)=>send(school,{method:"POST",multipart:{project:String(project),images}})};
}
const config=(task,epochs=3)=>({source:"project",task,epochs,widths:[16,32],activation:"ReLU",schema_version:1});
function answer(kind,i){
  if(!kind)return [{type:"choices",value:{choices:[i%2?"Red":"Blue"]}}];
  return [10,60].map((x,k)=>{
    const label=[k?"Red":"Blue"];
    if(kind===1)return {type:"rectanglelabels",value:{rectanglelabels:label,x,y:x,width:30,height:30}};
    return {type:"polygonlabels",value:{polygonlabels:label,points:[[x,x],[x+30,x],[x+30,x+30],[x,x+30]]}};
  });
}
async function state(user,pid,id,expected,attempt=1) {
  return waitFor(async()=>{
    const r=(await user.get(runs(pid))).runs.find(v=>v.id===id);
    assert.ok(r,"Missing run "+id);
    if(r.state==="failed")throw Error(r.error);
    return r.state===expected && (r.attempt||1)>=attempt && r;
  },300);
}
async function main(browser){
  const teacher=await auth("tutor"), student=await auth("anna"), other=await auth("second");
  const admin=await auth("adminqa");
  await admin.get(school);
  const setup=await browser.newPage({storageState:await teacher.http.storageState()});
  await setup.goto(host+"/?school=1&view=teacher&panel=new");
  const preset=setup.getByLabel("Шаблон проекта");
  for(const [id,kind,labels] of [
    ["animal-boxes","1","Кошка, Собака, Птица, Другое"],
    ["animals","0","Кошка, Собака, Птица"],
    ["","0","Круг, Квадрат"],
  ]){
    await preset.selectOption(id);
    await setup.waitForFunction(value=>document.querySelector('input[name="labels"]')?.value===value,labels);
    assert.equal(await setup.getByLabel("Тип задачи").inputValue(),kind);
    assert.equal(await setup.locator('input[name="labels"]').inputValue(),labels);
    assert.equal(Boolean(await setup.locator('textarea[name="description"]').inputValue()),Boolean(id));
  }
  await setup.close();
  console.log("Animal templates and reset PASS");
  const people=(await teacher.get(school)).people;
  const uid=n=>people.find(p=>p.email===n+"@example.test").id;
  await teacher.post(school,{action:"group",title:"Acceptance",students:[uid("anna")]});
  const group=(await teacher.get(school)).groups.find(g=>g.title==="Acceptance").id;
  const projects=[];
  for(const kind of [0,1,2,0]){
    const index=projects.length, title="Acceptance "+index;
    await teacher.post(school,{action:"create",title,kind,labels:["Blue","Red"],groups:index===3?[]:[group],
      students:index===3?[uid("second")]:[],epochs:kind?50:5,channels:64,blocks:3,
      template:{epochs:3,widths:[16,32],activation:"ReLU",...(kind===2?{size:96}:{})}});
    const course=(await teacher.get(school)).projects.find(p=>p.title===title);
    const pid=course.id;
    projects.push(pid);
    if(!index){
      assert.deepEqual(course.groups,[group]);
      assert.equal(course.epochs,5);
      assert.deepEqual(course.labels,["Blue","Red"]);
      const edit=await browser.newPage({storageState:await teacher.http.storageState(),viewport:{width:1366,height:768}});
      const editUrl=host+"/?school=1&view=teacher&panel=edit&project="+pid;
      await edit.goto(editUrl);
      const cap=edit.getByLabel("Одновременных заданий в проекте");
      await cap.fill("0");
      assert.equal(await cap.evaluate(input=>input.checkValidity()),false);
      await cap.fill("1");
      const saved=edit.waitForResponse(r=>r.url()===host+school&&r.request().method()==="POST");
      await edit.getByRole("button",{name:"Сохранить",exact:true}).click();
      assert.equal((await saved).status(),200);
      await edit.goto(editUrl);
      await cap.waitFor();
      assert.equal(await cap.inputValue(),"1");
      await edit.close();
      pass(1,{pid,group,limit:course.epochs,parallelLimit:1});
    }
    const u=index===3?other:student;
    const count=kind===2?15:kind===1?30:10;
    const form=new FormData();
    form.set("project",String(pid));
    for(let i=0;i<count;i++)form.append("images",new Blob([png(i,kind)],{type:"image/png"}),i+".png");
    const result=await teacher.http.post(school,{multipart:form,headers:{"X-CSRFToken":(await teacher.http.storageState()).cookies.find(c=>c.name.includes("csrf")).value}});
    const files=(await result.json()).files;
    assert.equal(files.filter(f=>f.status==="added").length,count);
    for(const [i,file] of files.entries()){
      await u.post(school,{action:"answer",project:pid,task:file.id,result:answer(kind,i)});
    }
    const saved=(await u.get(school+"?project="+pid)).answers;
    for(const [i,file] of files.entries())assert.deepEqual(saved[file.id],answer(kind,i));
    const quality=await u.get(school+"?project="+pid+"&quality=1");
    assert.deepEqual(quality.errors,[]);
    if(!index){
      assert.equal((await student.get(school)).projects.find(p=>p.id===pid).done,count);
      pass(2,{answers:count,split:quality.sizes});
      await other.get(runs(pid),404);
      await other.get(school+"?project="+pid,404);
      await other.get(school+pid+"/images/"+files[0].id+"/",404);
      assert.ok(!(await other.get(school)).projects.some(p=>p.id===pid));
    }
    if(kind){
      const changed=answer(kind,0);
      if(kind===1)changed[0].value.x+=2;
      else changed[0].value.points[0][0]+=2;
      const save=result=>u.post(school,{action:"answer",project:pid,task:files[0].id,result});
      await save(changed);
      assert.deepEqual((await u.get(school+"?project="+pid)).answers[files[0].id],changed);
      await save(saved[files[0].id]);
    }
    if(kind===2){
      const bad=await teacher.upload(pid,{name:"broken.png",mimeType:"image/png",buffer:Buffer.from("bad")});
      assert.equal(bad.files[0].status,"error");
      const wrong=answer(2,0);
      wrong[0].value.points=[[0,0],[1,1],[2,2]];
      const error=await u.post(school,{action:"answer",project:pid,task:files[0].id,result:wrong},400);
      assert.deepEqual((await u.get(school+"?project="+pid)).answers,saved);
      pass(15,{upload:bad.files[0].status,annotation:error.message});
    }
  }
  const [cls,box,mask,second]=projects;
  const page=await browser.newPage({storageState:await student.http.storageState()});
  page.setDefaultTimeout(15000);
  await page.route("**/*",route=>new URL(route.request().url()).origin===host?route.continue():route.abort());
  const open=(pid,stage)=>page.goto(host+"/?school=1&view=student&project="+pid+"&stage="+stage);
  await open(cls,"train");
  const input=page.locator("#vl-draft-status").locator("..").locator("input[type=number]").first();
  const start=page.getByRole("button",{name:"Начать обучение"});
  await start.waitFor();
  await input.fill("51");
  assert.ok(await start.isDisabled());
  const invalid=await student.post(runs(cls),config(0,51),400);
  pass(9,invalid.message);
  const quota=await student.post(runs(cls),config(0,6),400);
  assert.equal((await student.get(runs(cls))).runs.length,0);
  pass(10,quota.message);
  await input.fill("3");
  const [response]=await Promise.all([
    page.waitForResponse(r=>r.url().endsWith(runs(cls)) && r.request().method()==="POST"),
    start.click(),
  ]);
  assert.equal(response.status(),202);
  const first=(await response.json()).runs[0];
  assert.equal(first.state,"queued");
  assert.deepEqual(first.config.widths,[16,32]);
  const trained=await state(student,cls,first.id,"done");
  const history=trained.events.map(e=>e.state);
  assert.deepEqual(history,["queued","preparing","running","done"]);
  assert.equal(trained.parallelLimit,1);
  assert.deepEqual(trained.events.map(e=>e.actor),["user","scheduler","trainer","trainer"]);
  assert.equal(trained.events[0].actorId,uid("anna"));
  assert.ok(trained.events.every(e=>e.reason));
  assert.ok(trained.createdAt<=trained.trainingStartedAt&&trained.trainingStartedAt<=trained.finished);
  assert.ok(Number.isFinite(trained.durationSeconds)&&trained.durationSeconds>=0);
  pass(3,{id:first.id,history});
  const examples=async(pid,id)=>(await student.get(runs(pid)+"?examples="+id)).samples;
  const samples=await examples(cls,first.id);
  assert.ok(samples.length>0&&samples.every(v=>v.predicted && v.expected));
  assert.equal(trained.metrics.length,3);
  assert.ok(trained.metrics.every(v=>Number.isFinite(v.loss)&&Number.isFinite(v.accuracy)));
  pass(4,{epochs:trained.metrics.length,accuracy:trained.testAccuracy,samples:samples.length});
  await other.get(runs(cls)+"?download="+first.id,404);
  pass(13,{project:cls,history:404,image:404,weights:404});
  const prediction=await student.http.post(host+runs(cls)+"?predict="+first.id,{
    multipart:{image:{name:"new.png",mimeType:"image/png",buffer:png(20,0)}},
    headers:{"X-CSRFToken": (await student.http.storageState()).cookies.find(c=>c.name.includes("csrf")).value}});
  assert.equal(prediction.status(),200);
  assert.equal((await prediction.json()).items.length,2);
  console.log("Prediction OK",first.id,"roles=adminqa,tutor,anna,second");
  const previous=await auth("anna");
  assert.equal((await previous.get(runs(cls))).runs[0].id,first.id);
  const logout=await previous.http.post("/logout/",{maxRedirects:0,
    headers:{"X-CSRFToken":(await previous.http.storageState()).cookies.find(c=>c.name.includes("csrf")).value}});
  assert.equal(logout.status(),302);
  await previous.get(runs(cls),401);
  const again=await auth("anna");
  const restored=(await again.get(runs(cls))).runs[0];
  assert.deepEqual(restored,trained);
  pass(5,{logout:302,expired:401,id:restored.id,version:restored.dataset.version});
  const key="acceptance-"+stack;
  const next=(await student.post(runs(cls),config(0,5),202,key)).runs[0];
  const replay=await student.post(runs(cls),config(0,5),200,key);
  assert.equal(replay.runs.length,2);
  assert.equal(replay.runs[0].id,next.id);
  await student.post(runs(cls),config(0,4),409,key);
  pass(14,{id:next.id,conflict:409});
  const finished=await state(student,cls,next.id,"done");
  assert.equal(finished.dataset.version,trained.dataset.version);
  await open(cls,"results");
  await page.getByRole("heading",{name:/5 из 5 эпох · 100%/}).waitFor();
  await page.getByText("История обучения",{exact:true}).click();
  const timeline=await page.locator(".vl-history").innerText();
  for(const key of ["Пользователь","Диспетчер","Сервис обучения","Время обучения","Начало обучения","Завершение"])
    assert.ok(timeline.includes(key),key);
  await page.getByLabel("Сравнить с экспериментом").selectOption(first.id);
  await page.getByText(/Разница по метрике/).waitFor();
  const diff=await page.locator("tr.vl-diff").filter({hasText:"Эпохи"}).first().innerText();
  assert.ok(diff.includes("3")&&diff.includes("5"));
  pass(6,{diff,ids:[first.id,next.id]});
  for (const [pid,task] of [[box,1],[mask,2]]){
    const run=(await student.post(runs(pid),config(task,task===1?50:20),202)).runs[0];
    const done=await state(student,pid,run.id,"done");
    const result=await examples(pid,run.id);
    assert.ok(result.length>0 && [done.testAccuracy,done.secondary].every(v=>Number.isFinite(v)&&v>=0&&v<=1));
    if(task===1)assert.ok(result.every(v=>v.targets.length===2&&Array.isArray(v.boxes)));
    else{
      assert.ok(result.every(v=>v.targetMask&&v.mask));
      assert.equal(result.length,done.sizes.test);
      const scores=await page.evaluate(async rows=>{
        async function pixels(src){
          const img=new Image();
          img.src=src;
          await img.decode();
          const canvas=document.createElement("canvas");
          canvas.width=img.width;
          canvas.height=img.height;
          const ctx=canvas.getContext("2d");
          ctx.drawImage(img,0,0);
          return new Uint32Array(ctx.getImageData(0,0,img.width,img.height).data.buffer);
        }
        const counts=new Map();
        for(const row of rows){
          const a=await pixels(row.targetMask),b=await pixels(row.mask);
          for(let i=0;i<a.length;i++){
            for(const color of new Set([a[i],b[i]])){
              if(!color)continue;
              const pair=counts.get(color)||[0,0];
              pair[0]+=Number(a[i]===b[i]);
              pair[1]++;
              counts.set(color,pair);
            }
          }
        }
        return [...counts.values()].reduce(([m,d],[i,u])=>
          [m+i/u/counts.size,d+2*i/(i+u)/counts.size],[0,0]);
      },result);
      assert.ok(Math.abs(scores[0]-done.testAccuracy)<1e-6 && Math.abs(scores[1]-done.secondary)<1e-6);
      await open(pid,"results");
      const slider=page.locator('input[type=range]').first();
      await slider.fill("65");
      assert.equal(await slider.inputValue(),"65");
    }
    pass(6+task,{id:run.id,primary:done.testAccuracy,secondary:done.secondary,examples:result.length,boxes:task===1?result.map(v=>v.boxes.length):undefined});
  }
  const saved=await student.get(school+"?project="+cls);
  await teacher.post(school,{action:"reset",project:cls,user:uid("anna"),run:first.id});
  assert.deepEqual(await student.get(school+"?project="+cls),saved);
  assert.deepEqual((await student.get(runs(cls))).runs.map(r=>r.id),[next.id]);
  pass(18,{archived:first.id,answers:Object.keys(saved.answers).length});
  await page.close();
  const heavy={...config(2,50),size:96,widths:[32,64]};
  const long=(await student.post(runs(mask),heavy,202)).runs[0];
  await state(student,mask,long.id,"running");
  const health=async()=>{try{return (await student.http.get(ready,{timeout:4000})).status()}catch{return 0}};
  compose("restart","app");
  await waitFor(async()=>await health()===200);
  const resumed=(await student.get(runs(mask))).runs.filter(r=>r.id===long.id);
  assert.equal(resumed.length,1);
  assert.ok(["running","done"].includes(resumed[0].state));
  const completed=await state(student,mask,long.id,"done");
  assert.equal(completed.events.filter(e=>e.state==="done").length,1);
  assert.equal(completed.metrics.length,50);
  pass(11,{id:long.id,state:resumed[0].state,epoch:resumed[0].metrics.length,final:50});
  const current=(await student.post(runs(mask),heavy,202)).runs[0];
  await state(student,mask,current.id,"running");
  const queued=(await other.post(runs(second),config(0),202)).runs[0];
  assert.equal(queued.state,"queued");
  await delay(500);
  assert.equal((await other.get(runs(second))).runs[0].state,"queued");
  await student.post(runs(mask),{cancel:current.id});
  const cancelled=await state(student,mask,current.id,"cancelled");
  assert.ok(cancelled.events.some(e=>e.state==="stopping"&&e.actor==="user"&&e.actorId===uid("anna")));
  await state(other,second,queued.id,"done");
  pass(16,{id:current.id,state:cancelled.state});
  pass(17,{id:queued.id,queued:true,finished:true});
  const lost=(await student.post(runs(mask),heavy,202)).runs[0];
  await state(student,mask,lost.id,"running");
  compose("stop","-t","1","trainer");
  try{
    await waitFor(async()=>await health()===503,50);
    assert.equal((await student.http.get("/visionlab/ready/")).status(),200);
    assert.equal((await student.get(runs(mask))).runs[0].offline,true);
  }finally{compose("start","trainer")}
  await waitFor(async()=>await health()===200);
  const retry=await state(student,mask,lost.id,"running",2);
  assert.ok(retry.events.some(e=>e.state==="interrupted"&&e.reason==="worker_lost"));
  assert.equal(retry.attempt,2);
  const final=await state(student,mask,lost.id,"done");
  assert.equal(final.events.filter(e=>e.state==="done").length,1);
  pass(12,{id:lost.id,attempt:final.attempt,history:final.events.map(e=>e.state),strict:503});
}
(async()=>{
  const browser=await chromium.launch();
  try{await main(browser)}finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
