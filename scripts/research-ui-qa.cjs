const {chromium}=require('playwright'),{AxeBuilder}=require('@axe-core/playwright');
const assert=require('node:assert/strict'),fs=require('node:fs');
(async()=>{const browser=await chromium.launch({channel:'chrome',headless:true});const reports=[];const out='tmp/research-qa';fs.mkdirSync(out,{recursive:true});
try{for(const theme of ['light','dark']){
 const context=await browser.newContext({colorScheme:theme,reducedMotion:'reduce'});
 await context.addInitScript(()=>localStorage.setItem('token','qa'));
 const page=await context.newPage(),errors=[];let empty=false;
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/api/**',route=>{const path=new URL(route.request().url()).pathname;return route.fulfill({json:path==='/api/auth/verify'?{verified:true,user:{name:'Research QA',access:{plan:'pro',planName:'Pro',entitlements:['research_studio']}}}:path==='/api/workspace/research-shelf'?{items:empty?[]:[{id:'source-1',domain:'example.org',url:'https://example.org/evidence',title:'A saved source with a longer title for checking readable wrapping',note:'A private note about the evidence and its limitations.',tags:['evidence','follow-up'],availability:'unverified'}]}:{}});});
 for(const width of [320,390,768,1440]){
  await page.setViewportSize({width,height:1000});await page.goto('http://127.0.0.1:8002/research');await page.locator('[data-shelf-item]').waitFor();await page.evaluate(()=>document.fonts.ready);
  await page.locator('#research-studio-question').fill('Compare current evidence');
  await page.getByRole('checkbox',{name:'Conflicting-source notes'}).uncheck();assert.equal(await page.getByRole('checkbox',{name:'Conflicting-source notes'}).isChecked(),false);
  await page.getByRole('button',{name:'02 Sources',exact:true}).click();assert.equal(await page.getByRole('button',{name:'02 Sources',exact:true}).getAttribute('aria-pressed'),'true');
  await page.evaluate(()=>scrollTo(0,0));await page.screenshot({path:`${out}/${theme}-${width}.png`,fullPage:true});
  const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1);
  const violations=(await new AxeBuilder({page}).analyze()).violations.map(v=>({id:v.id,nodes:v.nodes.map(n=>({html:n.html,summary:n.failureSummary}))}));
  reports.push({theme,width,overflow,violations});
 }
 empty=true;await page.reload();await page.locator('.research-shelf-empty').waitFor();assert(await page.locator('.research-shelf-empty a').isVisible());
 await page.route('**/chat?**',r=>r.fulfill({contentType:'text/html',body:'<p>Research conversation destination fixture</p>'}));
 await page.locator('#research-studio-question').fill('Compare current evidence');await page.getByRole('button',{name:'Open Research conversation'}).click();await page.waitForURL('**/chat?**');assert(new URL(page.url()).searchParams.get('prompt').includes('Compare current evidence'));
 assert.deepEqual(errors,[]);await context.close();
}fs.writeFileSync(out+'/report.json',JSON.stringify(reports,null,2));console.log(JSON.stringify(reports,null,2));assert(reports.every(r=>!r.overflow&&!r.violations.length));
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
