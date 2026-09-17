import * as THREE from 'three';

// Two-segment reach correction preserves the source elbow plane and wrist
// orientation. It adjusts existing motion to a target rig; it authors no clips.
export function solveArmReach(upper, lower, hand, requestedTarget) {
  const start = upper.getWorldPosition(new THREE.Vector3());
  const elbow = lower.getWorldPosition(new THREE.Vector3());
  const end = hand.getWorldPosition(new THREE.Vector3());
  const wristOrientation = hand.getWorldQuaternion(new THREE.Quaternion());
  const a = start.distanceTo(elbow), b = elbow.distanceTo(end);
  if (Math.min(a, b) < 1e-5) return false;
  const direction = requestedTarget.clone().sub(start);
  const distance = THREE.MathUtils.clamp(direction.length(), Math.abs(a - b) + 1e-5, a + b - 1e-5);
  if (direction.lengthSq() < 1e-10) return false;
  direction.normalize();
  const bend = elbow.clone().sub(start).addScaledVector(direction, -elbow.clone().sub(start).dot(direction));
  if (bend.lengthSq() < 1e-10) {
    bend.set(0, 0, 1).addScaledVector(direction, -direction.z);
    if (bend.lengthSq() < 1e-10) bend.set(0, 1, 0).addScaledVector(direction, -direction.y);
  }
  bend.normalize();
  const along = (a * a + distance * distance - b * b) / (2 * distance);
  const elbowTarget = start.clone().addScaledVector(direction, along).addScaledVector(bend, Math.sqrt(Math.max(0, a * a - along * along)));
  const wristTarget = start.clone().addScaledVector(direction, distance);
  const rotate = (bone, child, target) => {
    const position = bone.getWorldPosition(new THREE.Vector3());
    const from = child.getWorldPosition(new THREE.Vector3()).sub(position).normalize();
    const to = target.clone().sub(position).normalize();
    const rotation = new THREE.Quaternion().setFromUnitVectors(from, to).multiply(bone.getWorldQuaternion(new THREE.Quaternion()));
    const parentRotation = bone.parent?.getWorldQuaternion(new THREE.Quaternion()) || new THREE.Quaternion();
    bone.quaternion.copy(parentRotation.invert().multiply(rotation)).normalize();
    bone.updateWorldMatrix(false, true);
  };
  rotate(upper, lower, elbowTarget);
  rotate(lower, hand, wristTarget);
  hand.quaternion.copy(hand.parent.getWorldQuaternion(new THREE.Quaternion()).invert().multiply(wristOrientation)).normalize();
  hand.updateWorldMatrix(false, true);
  return true;
}

export function createArmClearance(vrm, characterId) {
  const bone = name => vrm.humanoid.getNormalizedBoneNode(name);
  const hips = bone('hips'), chest = bone('upperChest') || bone('chest');
  const arms = ['left', 'right'].map(side => ({side, upper:bone(side+'UpperArm'), lower:bone(side+'LowerArm'), hand:bone(side+'Hand')}));
  if (!hips || !chest || arms.some(arm => !arm.upper || !arm.lower || !arm.hand)) return null;
  let corrections = 0, maxCorrection = 0;
  const id = String(characterId || '').toLowerCase();
  // Outfit-aware conservative torso envelopes, tuned against the bundled rigs.
  // This is wrist/torso clearance, not a cloth or whole-mesh collision solver.
  const skirt = ['yuna','female-yuna','rose'].includes(id);
  const radiusRatio = skirt ? 0.62 : 0.50;
  const knee = bone('leftLowerLeg');
  return {
    update() {
      const bottom = hips.getWorldPosition(new THREE.Vector3());
      const top = chest.getWorldPosition(new THREE.Vector3());
      const axis = top.clone().sub(bottom), axisLengthSq = axis.lengthSq();
      if (axisLengthSq < 1e-8) return;
      const span = arms[0].upper.getWorldPosition(new THREE.Vector3()).distanceTo(arms[1].upper.getWorldPosition(new THREE.Vector3()));
      const radius = span * radiusRatio;
      for (const arm of arms) {
        const wrist = arm.hand.getWorldPosition(new THREE.Vector3());
        const along = THREE.MathUtils.clamp(wrist.clone().sub(bottom).dot(axis) / axisLengthSq, 0, 1);
        const center = bottom.clone().addScaledVector(axis, along);
        const outward = wrist.clone().sub(center);
        let envelopeRadius = radius;
        // These two dresses flare below the hips. A torso-only capsule misses
        // relaxed wrists at thigh height and lets fingers poke through the skirt.
        if (skirt && knee && wrist.y < bottom.y + span * 0.15) {
          const hem = bottom.clone().lerp(knee.getWorldPosition(new THREE.Vector3()), 0.65);
          const skirtCenter = bottom.clone();
          skirtCenter.y = THREE.MathUtils.clamp(wrist.y, hem.y, bottom.y);
          const blend = THREE.MathUtils.smoothstep((bottom.y + span * 0.15 - wrist.y) / (span * 0.5), 0, 1);
          outward.copy(wrist).sub(center.lerp(skirtCenter, blend));
          envelopeRadius = THREE.MathUtils.lerp(radius, span * 0.98, blend);
        }
        const gap = envelopeRadius - outward.length();
        if (gap <= 0 || outward.lengthSq() < 1e-8) continue;
        const correction = Math.min(gap, span * (skirt ? 0.5 : 0.22));
        const target = wrist.clone().addScaledVector(outward.normalize(), correction);
        if (solveArmReach(arm.upper, arm.lower, arm.hand, target)) {
          corrections++; maxCorrection = Math.max(maxCorrection, correction);
        }
      }
    },
    diagnostics() { return {radiusRatio, corrections, maxCorrectionMeters:maxCorrection}; },
  };
}
