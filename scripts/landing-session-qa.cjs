const {chromium}=require('playwright'),assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({channel:'chrome',headless:true});try{
for(const mode of ['guest','signed-in','token-only','onboarding','expired','offline']){
 const context=await browser.newContext({reducedMotion:'reduce'});
 await context.addInitScript(mode=>{if(mode!=='guest'){localStorage.setItem('token','fixture');if(mode!=='token-only')localStorage.setItem('user',JSON.stringify({name:'QA',onboardingRequired:mode==='onboarding'}));}},mode);
 const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/api/**',route=>{if(route.request().url().endsWith('/auth/verify'))return route.fulfill({status:mode==='expired'?401:mode==='offline'?503:200,contentType:'application/json',body:JSON.stringify({user:{name:'QA',onboardingRequired:mode==='onboarding'}})});return route.fulfill({contentType:'application/json',body:'{}'});});
 await page.goto('http://127.0.0.1:8001/');await page.waitForTimeout(300);
 const signed=!['guest','expired'].includes(mode);
 for(const width of [390,768,1440]){
  await page.setViewportSize({width,height:900});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,`${mode} ${width} overflow`);
  const cta=page.locator('.launch-nav-cta');assert.equal(await cta.getAttribute('href'),signed?mode==='onboarding'?'/onboarding':'/dashboard':'/register');
  assert.equal((await cta.textContent()).includes('Start free'),!signed);
 }
 if(signed){assert.equal(await page.locator('a[href^="/register"]').count(),0);assert.equal(await page.locator('[data-guest-nav]').isVisible(),false);}
 if(mode==='signed-in'){
  assert.equal(await page.locator('#demo-reflect a').getAttribute('href'),'/journal');
  const other=await context.newPage();await other.goto('http://127.0.0.1:8001/');await other.evaluate(()=>localStorage.removeItem('token'));
  await page.waitForFunction(()=>document.querySelector('.launch-nav-cta').getAttribute('href')==='/register');await other.close();
 }
 assert.deepEqual(errors,[]);console.log(mode+' passed');await context.close();
}
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1});
