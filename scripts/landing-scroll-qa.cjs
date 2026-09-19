const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
(async()=>{
const browser=await chromium.launch({channel:'chrome',headless:true});
const out='tmp/landing-scroll-qa';fs.mkdirSync(out,{recursive:true});const reports=[];
try{for(const width of [390,1440]){
 const page=await browser.newPage({viewport:{width,height:900},reducedMotion:'no-preference'});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto('http://127.0.0.1:8001/');await page.evaluate(()=>document.fonts.ready);
 const start=await page.locator('.launch-talk').evaluate(el=>el.getBoundingClientRect().top+scrollY);
 const sample=()=>page.locator('.launch-talk').evaluate(el=>{const s=getComputedStyle(el);return {translate:s.translate,scale:s.scale,opacity:s.opacity}});
 await page.evaluate(y=>scrollTo({top:y,behavior:'instant'}),start-780);await page.waitForTimeout(200);const entering=await sample();
 await page.mouse.wheel(0,510);await page.waitForTimeout(1200);const settled=await sample();
 assert.notDeepEqual(entering,settled,'section progresses with scroll');
 await page.screenshot({path:`${out}/scroll-${width}.png`});
 const progress=await page.locator('.launch-reading-progress').evaluate(el=>getComputedStyle(el).scale);assert.notEqual(progress,'0 1');
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 await page.locator('[data-motion-toggle]').evaluate(el=>el.click());
 assert.equal(await page.locator('.launch-talk').evaluate(el=>getComputedStyle(el).animationName),'none');
 await page.emulateMedia({reducedMotion:'reduce'});
 assert.equal(await page.locator('.launch-paper').evaluate(el=>getComputedStyle(el).animationName),'none');
 assert.deepEqual(errors,[]);reports.push({width,entering,settled,progress,errors});await page.close();
}fs.writeFileSync(out+'/report.json',JSON.stringify(reports,null,2));console.log(reports);
}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
