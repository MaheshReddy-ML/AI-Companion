const {chromium}=require('playwright');
const fs=require('node:fs'),assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});const reports=[];
 const out='tmp/meet-response-motion-qa';fs.mkdirSync(out,{recursive:true});
 try{for(const mode of ['voice','text','failed-voice']){
  const page=await browser.newPage({viewport:{width:1280,height:850}});const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>localStorage.setItem('token','isolated-qa'));
  // Expose only in this fixture; the product still uses its real module/API.
  await page.route('**/emora-avatar-stage.js*',async route=>{
   const response=await route.fetch();const body=await response.text();
   await route.fulfill({response,body:body+'\nconst qaCreate=createEmoraAvatarStage;createEmoraAvatarStage=(...args)=>{const stage=qaCreate(...args);window.qaStage=stage;return stage;};'});
  });
  await page.route('**/api/**',async route=>{
   const path=new URL(route.request().url()).pathname; if(/chat|voices/.test(path)) console.log(mode,path);
   if(path==='/api/auth/verify')return route.fulfill({json:{verified:true,user:{id:'qa',name:'QA',access:{entitlements:mode==='text'?[]:['voice']}}}});
   if(path==='/api/chat/stream'){
    const text=mode==='failed-voice'?'Congratulations, you did it!':'We can work through this together.';
    return route.fulfill({contentType:'application/x-ndjson',body:[{event:'sentence',text},{event:'complete',response:{aiMessage:{content:text}}}].map(x=>JSON.stringify(x)).join('\n')+'\n'});
   }
   if(path==='/api/voices/speak'){
    if(mode==='failed-voice')return route.fulfill({status:429,body:'fixture voice unavailable'});
    const pcm=Buffer.alloc(24000*2*5);for(let i=0;i<pcm.length/2;i++)pcm.writeInt16LE(Math.round(Math.sin(i*2*Math.PI*220/24000)*3000),i*2);
    return route.fulfill({contentType:'audio/L16;rate=24000;channels=1',body:pcm});
   }
   return route.fulfill({json:{}});
  });
  await page.goto((process.env.EMORA_QA_BASE||'http://127.0.0.1:8002')+'/your-emora');
  await page.waitForFunction(()=>window.qaStage?.getDiagnostics().runtime.vrma.loaded===93,null,{timeout:45000});
  await page.waitForTimeout(300);
  const greeting=await page.evaluate(()=>qaStage.getDiagnostics().runtime.vrma);assert.match(greeting.active,/^rb-wave/);assert(greeting.duration>=5,'greeting reaches actual wave');
  await page.evaluate(()=>qaStage.setSpeaking(false));await page.waitForTimeout(350);
  await page.locator('#emora-message-input').fill('Can you help me with this?');await page.locator('#emora-message-input').press('Enter');
  await page.waitForFunction(mode=>{const active=window.qaStage.getDiagnostics().runtime.vrma.active || '';return mode==='failed-voice'?/^overte-happy/.test(active):/idle-talking/.test(active);},mode,{timeout:15000}).catch(async error=>{console.log(mode,await page.locator('#emora-status').textContent(),await page.locator('.emora-transcript').textContent(),await page.evaluate(()=>qaStage.getDiagnostics().runtime.vrma));throw error;});
  await page.waitForTimeout(800);
  const during=await page.evaluate(()=>qaStage.getDiagnostics().runtime.vrma);
  assert.match(during.active,mode==='failed-voice'?/^overte-happy/:/idle-talking/,'actual response triggers VRMA');
  await page.locator('.emora-character-crop').screenshot({path:`${out}/${mode}-early.png`});
  await page.waitForTimeout(1000);
  await page.locator('.emora-character-crop').screenshot({path:`${out}/${mode}-later.png`});
  if(mode==='voice'){
   await page.locator('#emora-interrupt-button').click();await page.waitForTimeout(350);
   assert.equal(await page.evaluate(()=>qaStage.getDiagnostics().runtime.vrma.active),null,'stop interrupts response motion');
  }
  assert.deepEqual(errors,[]);reports.push({mode,greeting:greeting.active,greetingDuration:greeting.duration,active:during.active,duration:during.duration,errors});await page.close();
 }fs.writeFileSync(out+'/report.json',JSON.stringify(reports,null,2));console.log(reports);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
