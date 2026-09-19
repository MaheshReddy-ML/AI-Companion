const { chromium } = require('playwright');
const fs = require('node:fs');
const assert = require('node:assert/strict');
(async () => {
 const browser = await chromium.launch({channel:'chrome',headless:true});
 try {
  const page = await browser.newPage();
  await page.route('**/retarget-qa', r => r.fulfill({contentType:'text/html',body:`<script type="importmap">{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.180.0/build/three.module.js","three/addons/":"https://cdn.jsdelivr.net/npm/three@0.180.0/examples/jsm/","@pixiv/three-vrm":"https://cdn.jsdelivr.net/npm/@pixiv/three-vrm@3.5.5/lib/three-vrm.module.min.js","@pixiv/three-vrm-animation":"https://cdn.jsdelivr.net/npm/@pixiv/three-vrm-animation@3.5.5/lib/three-vrm-animation.module.min.js"}}</script>`}));
  await page.goto((process.env.EMORA_QA_BASE || 'http://127.0.0.1:8000')+'/retarget-qa');
  const results = await page.evaluate(async () => {
   const THREE = await import('three');
   const {GLTFLoader} = await import('three/addons/loaders/GLTFLoader.js');
   const {VRMLoaderPlugin} = await import('@pixiv/three-vrm');
   const {createVRMAGestureController} = await import('/static/js/emora-vrma-controller.js?v=20260919-playback');
   const {solveArmReach} = await import('/static/js/emora-arm-retarget.js?v=20260919-playback');
   const check = (value, message) => {if (!value) throw new Error(message);};
   const root = new THREE.Object3D(), upper = new THREE.Object3D(), lower = new THREE.Object3D(), hand = new THREE.Object3D();
   root.add(upper); upper.add(lower); lower.add(hand); lower.position.x=.3; hand.position.x=.25;
   root.rotation.y=.4; root.updateMatrixWorld(true);
   const orientation = hand.getWorldQuaternion(new THREE.Quaternion());
   const target = new THREE.Vector3(.35,.1,.12);
   check(solveArmReach(upper,lower,hand,target), 'IK accepts reachable target');
   check(hand.getWorldPosition(new THREE.Vector3()).distanceTo(target)<1e-5,'IK endpoint accuracy');
   check(hand.getWorldQuaternion(new THREE.Quaternion()).angleTo(orientation)<1e-5,'IK preserves palm orientation');
   check(Math.abs(lower.position.length()-.3)<1e-8 && Math.abs(hand.position.length()-.25)<1e-8,'IK cannot stretch bone lengths');
   solveArmReach(upper,lower,hand,new THREE.Vector3(10,0,0));
   check(hand.getWorldPosition(new THREE.Vector3()).length()<=.551,'unreachable targets remain within arm reach');
   const loader = new GLTFLoader(); loader.register(parser=>new VRMLoaderPlugin(parser));
   const controller = await createVRMAGestureController({characterPosture:true});
   const reports=[];
   for (const model of ['female-yuna','male-haru','rose','robert']) {
    const gltf = await loader.loadAsync('/static/images/companions/'+model+'.vrm');
    const vrm=gltf.userData.vrm; vrm.userData ||= {}; vrm.userData.emoraCharacterId=model; controller.attach(vrm);
    controller.beginFrame(); controller.update(0,{speaking:true});
    const bone = name=>vrm.humanoid.getNormalizedBoneNode(name);
    const position = name=>bone(name).getWorldPosition(new THREE.Vector3());
    const height=position('head').distanceTo(position('leftFoot'));
    const bones=Object.values(vrm.humanoid.normalizedHumanBones).map(b=>b.node);
    const localPositions=bones.map(b=>b.position.clone());
    let maxWristStep=0,frames=0;
    const perClip=[];
    for (const clip of controller.diagnostics().available) {
     controller.playClip(clip,{force:true});
     let previous=['leftHand','rightHand'].map(position), peak=0;
     const duration=controller.diagnostics().duration;
     for(let frame=0;frame<Math.ceil((duration+.5)*60);frame++) {
      controller.beginFrame();controller.update(1/60,{speaking:true});
      const current=['leftHand','rightHand'].map(position);
      const step=Math.max(...current.map((p,i)=>p.distanceTo(previous[i])));
      peak=Math.max(peak,step);previous=current;frames++;
      check(current.every(p=>p.toArray().every(Number.isFinite)),model+' '+clip+' finite wrist coordinates');
      for(let i=0;i<bones.length;i++) {
       check(Math.abs(bones[i].quaternion.lengthSq()-1)<.001,model+' '+clip+' normalized rotation');
       check(bones[i].position.distanceTo(localPositions[i])<1e-8,model+' '+clip+' preserves bone positions');
      }
     }
     perClip.push({clip,peakWristStepMeters:peak});maxWristStep=Math.max(maxWristStep,peak);
    }
    reports.push({model,height,clips:perClip.length,frames,maxWristStepMeters:maxWristStep,maxStepBodyHeightRatio:maxWristStep/height,clearance:controller.diagnostics().armClearance,perClip});
    // Deliberately report motion quality separately from mathematical validity.
    // The bound flags teleports; it is not a claim that every motion is natural.
    check(maxWristStep/height < .2,model+' wrist teleport: '+maxWristStep/height);
    console.log(model+' checked');
   }
   controller.dispose();return {ik:{reachableTarget:true,palmOrientation:true,fixedBoneLengths:true,unreachableTarget:true},reports};
  });
  fs.mkdirSync('tmp/meet-qa',{recursive:true});fs.writeFileSync('tmp/meet-qa/retarget-report.json',JSON.stringify(results,null,2));
  assert(results.reports.every(r=>r.clips===93));
  console.log(JSON.stringify({ik:results.ik,models:results.reports.map(({perClip,...r})=>r)},null,2));
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
