const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const out='tmp/landing-motion-qa';fs.mkdirSync(out,{recursive:true});
 try {
  const page=await browser.newPage({viewport:{width:1440,height:1000},reducedMotion:'no-preference',colorScheme:'dark'});
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto('http://127.0.0.1:8001/');await page.evaluate(()=>document.fonts.ready);
  await page.waitForTimeout(1200);
  await page.screenshot({path:out+'/hero-desktop.png'});
  const voice=page.locator('[data-voice-preview]');await voice.scrollIntoViewIfNeeded();
  await page.waitForTimeout(1000);
  const wave=()=>page.locator('.launch-wave i').nth(12).evaluate(el=>getComputedStyle(el).transform);
  const first=await wave();await page.waitForTimeout(230);assert.notEqual(await wave(),first,'waveform moves');
  await page.waitForFunction(()=>document.querySelector('[data-voice-preview]').dataset.voicePhase==='reply');
  await page.waitForTimeout(650);await voice.screenshot({path:out+'/voice-desktop.png'});
  await page.getByRole('button',{name:'Think aloud',exact:true}).click();
  assert.match(await page.locator('[data-voice-line]').textContent(),/small version/);
  // Programmatic click avoids scrolling away from the preview while testing pause.
  await page.locator('[data-motion-toggle]').evaluate(el=>el.click());
  await page.waitForTimeout(100);
  const frozen=await wave(),phase=await voice.getAttribute('data-voice-phase');
  await page.waitForTimeout(5500);assert.equal(await wave(),frozen);assert.equal(await voice.getAttribute('data-voice-phase'),phase);
  assert.equal(await page.locator('[data-motion-toggle]').getAttribute('aria-label'),'Resume animations');
  await page.getByRole('button',{name:'Find focus',exact:true}).click();assert.match(await page.locator('[data-voice-line]').textContent(),/small next step/);
  await page.locator('[data-motion-toggle]').evaluate(el=>el.click());
  await page.waitForTimeout(150);const resumed=await wave();await page.waitForTimeout(250);assert.notEqual(await wave(),resumed);
  await page.evaluate(()=>scrollTo({top:0,behavior:'instant'}));await page.waitForTimeout(400);
  assert.equal(await page.locator('.launch-wave i').first().evaluate(el=>getComputedStyle(el).animationPlayState),'paused','offscreen waveform pauses');
  await page.emulateMedia({reducedMotion:'reduce'});await voice.scrollIntoViewIfNeeded();
  assert.equal(await page.locator('.launch-wave i').first().evaluate(el=>getComputedStyle(el).animationName),'none');
  await page.getByRole('button',{name:'Unwind',exact:true}).click();assert.match(await page.locator('[data-voice-line]').textContent(),/take it slowly/);
  await page.setViewportSize({width:390,height:844});await voice.screenshot({path:out+'/voice-mobile.png'});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  assert.deepEqual(errors,[]);
  const plain=await browser.newPage({javaScriptEnabled:false,viewport:{width:390,height:844}});await plain.goto('http://127.0.0.1:8001/');
  assert(await plain.locator('[data-voice-line]').isVisible());assert(await plain.getByRole('heading',{name:'Big thoughts. Small steps. Your Emora.'}).isVisible());
  const result={animatedWave:true,automaticPhases:true,examples:true,pauseResume:true,offscreenPause:true,reducedMotion:true,noJavaScriptContent:true,errors};
  fs.writeFileSync(out+'/report.json',JSON.stringify(result,null,2));console.log(result);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
