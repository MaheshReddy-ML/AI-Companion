// Semantic roles, not filename guesses. Keep each source's base and gesture together.
export const MOTION_ROLES = {
  wave: ['rb-wave', 'rb-wave-2'],
  goodbye: ['rb-wave-2', 'rb-wave'],
  point: ['overte-point'],
  raise_hand: ['overte-raise-hand', 'overte-raise-hand-2'],
  open_palm: ['rb-idle-talking-2', 'rb-idle-talking-3', 'overte-idle-talking-7', 'overte-idle-talking-6'],
  explain: ['rb-idle-talking', 'rb-idle-talking-2', 'rb-idle-talking-3', 'overte-idle-talking', 'overte-idle-talking-4', 'overte-idle-talking-5', 'overte-idle-talking-6', 'overte-idle-talking-7'],
  concern: ['overte-world-sit-sad', 'rb-sad', 'overte-sad'],
  excited: ['rb-happy', 'rb-happy-2', 'rb-happy-3'],
  applause: ['overte-happy', 'overte-happy-2', 'overte-happy-3', 'overte-happy-6'],
  shrug: ['rb-shrug', 'rb-shrug-2'],
  laugh: ['rb-laugh'],
  think: ['rb-think', 'rb-think-2', 'overte-think', 'overte-think-2'],
  listen: ['rb-listen', 'rb-listen-2', 'rb-listen-3'],
  nod: ['overte-world-sit-nod-2', 'rb-nod', 'rb-nod-2', 'rb-nod-3', 'overte-nod', 'overte-nod-3', 'overte-nod-4'],
  acknowledge: ['overte-world-sit-ack', 'rb-nod-2', 'overte-nod-2', 'overte-nod-5', 'overte-neutral-2'],
  disagree: ['overte-world-sit-shake', 'rb-shake', 'rb-shake-2', 'rb-shake-3', 'overte-angry-2', 'overte-shake'],
  disbelief: ['overte-world-sit-disbelief'],
  firm: ['rb-angry', 'rb-angry-2', 'overte-angry'],
  stretch: ['rb-relaxed', 'overte-relaxed'],
  tired: ['rb-relaxed-3'],
  relax: ['rb-relaxed-2', 'rb-relaxed-4', 'overte-relaxed-2', 'overte-relaxed-3'],
  look_around: ['rb-neutral', 'rb-neutral-2', 'rb-neutral-3', 'overte-neutral'],
  self_touch: ['rb-neutral-4', 'rb-neutral-5'],
};

export const CHARACTER_MOTION = {
  'female-yuna': { index: 0, rocketbox: 'rb-idle-2', overte: 'overte-idle-2', phase: 2 },
  rose: { index: 1, rocketbox: 'rb-idle-3', overte: 'overte-idle-3', phase: 4 },
  robert: { index: 2, rocketbox: 'rb-idle-4', overte: 'overte-idle-4', phase: 6 },
  'male-haru': { index: 3, rocketbox: 'rb-idle', overte: 'overte-idle-7', phase: 1 },
};
export function characterMotionProfile(id) {
  const name = String(id || '').toLowerCase();
  return CHARACTER_MOTION[({yuna:'female-yuna',haru:'male-haru'})[name] || name] || CHARACTER_MOTION['female-yuna'];
}
export function motionFamily(name) { return name.startsWith('rb-') ? 'rocketbox' : 'overte'; }

// Rotate compatible variants with a character-specific offset. The controller
// selects the matching source base before blending into the chosen gesture.
export function selectMotion(role, available, index = 0, characterIndex = 0) {
  const choices = (MOTION_ROLES[role] || [role]).filter(name => available.has(name));
  return choices.length ? choices[(index + characterIndex) % choices.length] : null;
}
