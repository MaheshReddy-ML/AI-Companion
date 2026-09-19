const assert = require('node:assert/strict');
(async () => {
  const {speechGestureCues, speechCueTime, consumedAudioSeconds} = await import('../app/static/js/emora-speech-gestures.js');
  const {MOTION_ROLES, selectMotion, characterMotionProfile, motionFamily} = await import('../app/static/js/emora-motion-catalog.js');
  const gesture = text => speechGestureCues(text)[0]?.gesture;
  const cases = [
    ['Hello, Mahesh!', 'greeting'], ['Congratulations, you did it!', 'applause'],
    ['Yay, we did it!', 'celebration'], ['Click this button.', 'pointing'],
    ['Click the button on the right.', 'open_palm'], ['Because the input changed, the result changed.', 'explanation'],
    ["I'm sorry, that sounds painful.", 'concern'], ["I'm not sure yet.", 'thinking'],
    ['Exactly, that is correct.', 'acknowledgment'], ['No, those values differ.', 'disagreeing'],
    ["I don't know yet.", 'shrug'], ['Haha, you made me laugh.', 'laugh'],
    ["Let's stretch our arms.", 'stretch'], ['May I ask a question?', 'raise_hand'],
    ['Take care, see you soon.', 'goodbye'], ['Please stop, that is not okay.', 'firm'], ['Okay.', undefined],
    ['Do not clap for this.', undefined], ["Don't wave at them.", undefined],
    ['She said "congratulations".', undefined], ['`congratulations()`', undefined],
    ['The word happy.', undefined], ['That was not great work.', undefined],
    ['She said congratulations.', undefined], ['The phrase well done.', undefined],
    ['If you win, congratulations.', undefined], ['Imagine we did it!', undefined],
    ["She said 'congratulations'.", undefined], ['She said ‘well done’.', undefined],
    ["That doesn't add up.", 'disbelief'],
  ];
  for (const [text, expected] of cases) assert.equal(gesture(text), expected, text);
  const cues = speechGestureCues('Hello there, it is nice to see you today! Click the button on the right.');
  assert.equal(cues.length, 2);
  assert(cues[1].atMs > cues[0].atMs);
  assert(speechCueTime(cues[1], 9000) > speechCueTime(cues[1], 3000));
  const dense = speechGestureCues('Yes. Yes. Exactly. Absolutely. Yes.');
  assert.equal(dense.length, 1, 'dense fragments should not spam nods');
  const quoted = speechGestureCues('"This is a long quote with words to speak." Congratulations!')[0];
  assert.equal(quoted.gesture, 'applause');
  assert.equal(quoted.wordIndex, 9, 'quoted words consume audio time');
  assert(speechCueTime(quoted, 6000) > 5000, 'gesture waits until actual praise after the quote');
  const ranges = [{start:1,end:2}, {start:5,end:7}];
  assert.equal(consumedAudioSeconds(ranges, 1.5), .5);
  assert.equal(consumedAudioSeconds(ranges, 4), 1, 'network gaps must not advance gestures');
  assert.equal(consumedAudioSeconds(ranges, 6), 2);
  const manifest = require('../app/static/animations/meet/manifest.json');
  const available = new Set(Object.keys(manifest.clips));
  for (const [role, clips] of Object.entries(MOTION_ROLES)) {
    for (const clip of clips) assert(available.has(clip), `${role}: missing ${clip}`);
    assert(selectMotion(role, available));
    if (clips.length > 1) assert.notEqual(selectMotion(role, available, 0), selectMotion(role, available, 1));
  }
  assert(MOTION_ROLES.wave.every(name => name.startsWith('rb-wave')), 'a held hand is not a wave');
  assert.equal(motionFamily('rb-wave'), 'rocketbox');
  assert.equal(motionFamily('overte-point'), 'overte');
  assert.equal(new Set(['female-yuna','rose','robert','male-haru'].map(id => characterMotionProfile(id).rocketbox)).size, 4);
  console.log('Speech gestures: semantic cases, negation/quotes, cue spacing, audio timing, distinct profiles and complete catalog passed.');
})().catch(error => {console.error(error);process.exitCode=1;});
