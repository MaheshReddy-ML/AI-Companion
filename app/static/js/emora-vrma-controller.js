import { createArmClearance } from "./emora-arm-retarget.js?v=20260919-playback";
import * as THREE from "three";
import { MOTION_ROLES, characterMotionProfile, motionFamily, selectMotion } from "./emora-motion-catalog.js?v=20260919-playback";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

const ALIASES = {
  greeting: "wave", goodbye: "goodbye", waving: "wave", explanation: "explain",
  pointing: "point", emphasize: "open_palm", emphasis: "open_palm", shrugging: "shrug",
  shy: "think", thinking: "think", nodding: "nod", agreeing: "nod", agreement: "nod",
  disagreeing: "disagree", thumbs_down: "disagree", thumbs_up: "nod",
  surprise: "look_around", cheer: "excited", celebration: "excited", excitement: "excited",
  sparkle: "excited", happiness: "excited", listening: "listen", waiting: "listen",
  idleShift: "listen", acknowledgment: "acknowledge", heart: "concern",
};
const ALLOWED_BONE = /^(?:head|neck|spine|chest|upperChest|(?:left|right)(?:Shoulder|UpperArm|LowerArm|Hand|(?:Thumb|Index|Middle|Ring|Little)(?:Metacarpal|Proximal|Intermediate|Distal)))$/;
const POSTURE_BONE = /^(?:hips|(?:left|right)(?:UpperLeg|LowerLeg|Foot|Toes))$/;
const ease = x => { const v = THREE.MathUtils.clamp(x, 0, 1); return v * v * (3 - 2 * v); };

// Rotation-only upper-body layer. The base rig owns posture; this layer samples
// retargeted VRMA tracks afterwards. No expression, gaze, scale or root tracks
// can claim ownership, even if a future imported file includes those channels.
export async function createVRMAGestureController({ reducedMotion = false, characterPosture = false } = {}) {
  const { VRMAnimationLoaderPlugin, createVRMAnimationHumanoidTracks } = await import("@pixiv/three-vrm-animation");
  const loader = new GLTFLoader();
  loader.register(parser => new VRMAnimationLoaderPlugin(parser));
  const response = await fetch("/static/animations/meet/manifest.json?v=20260919-playback");
  if (!response.ok) throw new Error("Gesture manifest is unavailable.");
  const manifest = await response.json();
  const animations = new Map();
  const failures = [];
  const pending = Object.entries(manifest.clips)[Symbol.iterator]();
  // Bound simultaneous downloads/decodes on mobile devices.
  await Promise.all(Array.from({ length: 4 }, async () => {
    for (const [name, entry] of pending) {
    try {
      if (!entry.url.startsWith("/static/animations/meet/")) throw new Error("Untrusted gesture path.");
      const gltf = await loader.loadAsync(`${entry.url}?v=${entry.sha256}`);
      const animation = gltf.userData.vrmAnimations?.[0];
      if (!animation || !Number.isFinite(animation.duration) || animation.duration <= 0) throw new Error("Invalid VRMA duration.");
      const posture = entry.posture === "relaxed";
      animations.set(name, { animation, posture, preservePosture: entry.preservePosture === true, mask: new Set(entry.bones.filter(bone => ALLOWED_BONE.test(bone) || (posture && POSTURE_BONE.test(bone)))) });
    } catch (error) { failures.push(name); console.warn(`Gesture ${name} unavailable; procedural fallback remains active.`, error); }
    }
  }));
  let clips = new Map();
  let armClearance = null;
  let active = null;
  let transition = null;
  let elapsed = 0;
  let lastStart = -Infinity;
  let lastName = "";
  let disposed = false;
  let nextAmbient = 12;
  let ambientIndex = 0;
  let contextName = "idle";
  let postureName = null;
  let characterProfile = characterMotionProfile();
  let sourceFamily = "rocketbox";
  let postureStarted = 0;
  let postureTransition = null;
  const postureShown = new Map();
  const variations = new Map();
  const basePose = new Map();
  const target = new THREE.Quaternion();
  const loopStart = new THREE.Quaternion();
  function restoreBase() {
    for (const [node, rotation] of basePose) node.quaternion.copy(rotation);
    basePose.clear();
  }
  const api = {
    attach(vrm) {
      restoreBase(); active = null; transition = null; clips.clear();
      postureName = null; postureTransition = null; postureShown.clear();
      if (disposed || !vrm) return;
      const id = String(vrm.userData?.emoraCharacterId || "").toLowerCase();
      characterProfile = characterMotionProfile(id);
      armClearance = characterPosture ? createArmClearance(vrm, id) : null;
      sourceFamily = "rocketbox";
      for (const [name, { animation, mask, posture, preservePosture }] of animations) {
        const rotations = createVRMAnimationHumanoidTracks(animation, vrm.humanoid, vrm.meta.metaVersion).rotation;
        const tracks = [];
        for (const [bone, track] of rotations) {
          const node = vrm.humanoid.getNormalizedBoneNode(bone);
          if (node && mask.has(bone)) tracks.push({ bone, node, interpolant: track.createInterpolant(), base: new THREE.Quaternion() });
        }
        if (tracks.length) clips.set(name, { duration: animation.duration, tracks, posture, preservePosture });
      }
      lastStart = -Infinity; lastName = ""; variations.clear(); nextAmbient = elapsed + 12;
    },
    play(intent, { intensity = 0.7, force = false, duration, ambient = false, exactClip = false, complete = false } = {}) {
      if (disposed || reducedMotion) return false;
      const family = exactClip ? intent : ALIASES[intent] || intent;
      const index = variations.get(family) || 0;
      const name = exactClip ? intent : selectMotion(family, clips, index, characterProfile.index);
      const clip = clips.get(name);
      if (!clip || (!force && (elapsed - lastStart < 1.1 || (lastName === name && elapsed - lastStart < 4.5)))) return false;
      // Avoid replacing a pose mid-gesture. Interruption explicitly uses stop().
      if (active && !force && !active.ambient) return false;
      if (basePose.size) {
        transition = { started: elapsed, poses: new Map([...basePose.keys()].map(node => [node, { shown: node.quaternion.clone(), base: new THREE.Quaternion() }])) };
      }
      if (!clip.preservePosture) sourceFamily = motionFamily(name);
      const rate = 1;
      // Long motion-library takes are sampled at a natural speed, never rushed
      // into a short speech cue. Fade the excerpt back into the resting pose.
      const role = MOTION_ROLES[family] ? family : Object.keys(MOTION_ROLES).find(key => MOTION_ROLES[key].includes(name));
      const completeGesture = ["wave", "goodbye", "point", "excited", "applause", "shrug", "nod", "acknowledge", "disagree", "concern", "laugh", "stretch", "tired", "think"].includes(role);
      const requestedDuration = complete && completeGesture ? 10 : Number.isFinite(duration) && duration > 0 ? Math.max(0.8, duration) : completeGesture ? 10 : 6;
      const playDuration = Math.min(clip.duration, requestedDuration, 10);
      active = { name, role, clip, rate, duration: playDuration, ambient, started: elapsed, weight: THREE.MathUtils.clamp(intensity, 0.2, 1), stopAt: null, stopWeight: 1 };
      lastStart = elapsed; lastName = name;
      variations.set(family, index + 1);
      nextAmbient = elapsed + playDuration + 7;
      return true;
    },
    playClip(name, options = {}) { return api.play(name, { ...options, exactClip: true }); },
    prepareSpeech() {
      if (!active || !(active.ambient || ['listen', 'acknowledge', 'nod'].includes(active.role))) return false;
      api.stop(0.06);
      lastStart = -Infinity; lastName = '';
      return true;
    },
    stop(fadeSeconds = 0.14) {
      if (!active || active.stopAt !== null) return;
      active.stopAt = elapsed; active.fade = Math.max(0.02, fadeSeconds);
    },
    // Called before the procedural rig so unowned fingers cannot accumulate.
    beginFrame() { restoreBase(); },
    update(delta, context = {}) {
      elapsed += delta;
      const nextContext = context.speaking ? "speaking" : context.listening ? "listening" : context.thinking ? "thinking" : "idle";
      if (characterPosture) {
        const name = characterProfile[sourceFamily];
        const posture = clips.get(name) || clips.get("overte-idle");
        if (posture) {
          if (postureName !== name) {
            postureTransition = new Map([...postureShown].map(([node, q]) => [node, q.clone()]));
            postureName = name; postureStarted = elapsed;
          }
          const age = reducedMotion ? 0 : elapsed - postureStarted;
          const sample = (age + characterProfile.phase) % posture.duration;
          const blend = ease(age / 0.55);
          for (const track of posture.tracks) {
            track.base.copy(track.node.quaternion);
            basePose.set(track.node, track.base);
            target.fromArray(track.interpolant.evaluate(sample)).normalize();
            // Imported takes are not necessarily authored as seamless loops.
            const seam = Math.min(0.4, posture.duration * 0.1);
            if (sample > posture.duration - seam) {
              loopStart.fromArray(track.interpolant.evaluate(0)).normalize();
              target.slerp(loopStart, ease((sample - posture.duration + seam) / seam));
            }
            const previous = postureTransition?.get(track.node);
            if (previous && blend < 1) target.slerp(previous, 1 - blend);
            track.node.quaternion.copy(target);
            if (!postureShown.has(track.node)) postureShown.set(track.node, new THREE.Quaternion());
            postureShown.get(track.node).copy(target);
          }
          if (blend >= 1) postureTransition = null;

        }
      }
      if (nextContext !== contextName) {
        if (active?.ambient) api.stop(0.25);
        contextName = nextContext;
        nextAmbient = elapsed + (contextName === "speaking" ? 0.2 : contextName === "thinking" ? 0.8 : contextName === "listening" ? 1.5 : 8);
      }
      const speechPlaying = !characterPosture || context.speechProgressMs > 0;
      if (!active && !reducedMotion && elapsed >= nextAmbient && (!context.speaking || speechPlaying)) {
        const choices = contextName === "speaking" ? ["explain"]
          : contextName === "listening" ? ["listen"]
          : contextName === "thinking" ? ["think"]
          : ["look_around", "relax", "self_touch"];
        const started = api.play(choices[ambientIndex % choices.length], { intensity: 0.6, ambient: true });
        if (started) ambientIndex++;
        // A cooldown rejection must not defer the only talking gesture until
        // after a short reply has already finished.
        nextAmbient = elapsed + (started ? context.speaking ? 7.5 : 12 : 0.15);
      }
      if (!active || disposed) { if (!disposed) armClearance?.update(); return; }
      const age = elapsed - active.started;
      const remaining = active.duration - age;
      const fade = active.stopAt === null ? 1 : 1 - ease((elapsed - active.stopAt) / active.fade);
      const weight = ease(age / 0.36) * ease(remaining / 0.42) * fade;
      if (remaining <= 0 || fade <= 0) { active = null; transition = null; armClearance?.update(); return; }
      for (const track of active.clip.tracks) {
        if (!ALLOWED_BONE.test(track.bone)) continue;
        if (!basePose.has(track.node)) {
          track.base.copy(track.node.quaternion);
          basePose.set(track.node, track.base);
        }
        target.fromArray(track.interpolant.evaluate(Math.min(age * active.rate, active.clip.duration))).normalize();
        // Preserve imported finger/arm relationships at the gesture peak.
        // Lower intensity must not turn a pointing hand into a half-closed fist.
        const articulatedHand = /(?:Shoulder|UpperArm|LowerArm|Hand|Thumb|Index|Middle|Ring|Little)/.test(track.bone);
        track.node.quaternion.slerp(target, weight * (articulatedHand ? 1 : active.weight));
      }
      if (transition) {
        const blend = ease((elapsed - transition.started) / 0.20);
        for (const [node, pose] of transition.poses) {
          if (!basePose.has(node)) { pose.base.copy(node.quaternion); basePose.set(node, pose.base); }
          node.quaternion.slerp(pose.shown, 1 - blend);
        }
        if (blend >= 1) transition = null;
      }
      armClearance?.update();
    },
    hasActiveGesture() { return Boolean(active); },
    diagnostics() { return { format: "VRMA 1.0", armClearance: armClearance?.diagnostics() || null, family: sourceFamily, character: characterProfile.index, catalog: Object.keys(manifest.clips).length, loaded: clips.size, available: [...clips.keys()], failed: [...failures], posture: postureName, active: active?.name || null, duration: active?.duration || 0, ambient: Boolean(active?.ambient), reducedMotion }; },
    dispose() { restoreBase(); disposed = true; active = null; transition = null; clips.clear(); animations.clear(); },
  };
  return api;
}
