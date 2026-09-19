"""Import the Apache-2.0 subset of Hanami's Overte conversions at a pinned revision."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess

REVISION = '6787685c8d40e4e79bffbb0d389b478f32ef88d6'
BASE = f'https://raw.githubusercontent.com/Undi95/Hanami/{REVISION}/vrma'
ROOT = Path(__file__).resolve().parents[1] / 'app/static/animations/meet'
# Use head/torso masks for quiet gestures so resting hands retain the fitted rig pose.
SOURCES = {
    'idle': 'idle.fbx', 'idle-talking': 'talk_armsdown.fbx',
    'idle-talking-4': 'talk03.fbx', 'neutral': 'idle_once_headtilt.fbx',
    'relaxed': 'idle_once_neckstretch.fbx', 'think': 'idle_once_lookaround.fbx',
    'nod': 'emote_agree_headnod.fbx', 'nod-2': 'emote_agree_acknowledge.fbx',
    'nod-3': 'emote_agree_headnodyes.fbx', 'nod-4': 'emote_agree_longheadnod.fbx',
    'nod-5': 'emote_agree_thoughtfulheadnod.fbx',
    'idle-2': 'idle04.fbx', 'idle-3': 'idle03.fbx', 'idle-4': 'idle02.fbx',
    'idle-talking-5': 'talk04.fbx', 'idle-talking-6': 'talk_lefthand.fbx',
    'idle-talking-7': 'talk_righthand.fbx', 'relaxed-3': 'idle_once_fidget.fbx',
    'think-2': 'idle_once_lookleftright.fbx', 'shake': 'emote_disagree_annoyedheadshake.fbx',
    'angry-2': 'emote_disagree_thoughtfulheadshake.fbx',
    'idle-7': 'idleWS_all.fbx',
    'happy': 'emote_clap01_all.fbx', 'happy-2': 'emote_clap02_all.fbx',
    'happy-3': 'emote_clap03_all.fbx', 'sad': 'emote_disagree_drophead.fbx',
    'relaxed-2': 'idle_once_shiftheelpivot.fbx',
    'raise-hand': 'emote_raisehand03_all.fbx', 'raise-hand-2': 'emote_raisehand04_all.fbx',
    'world-point-in': 'emote_point01_all.fbx', 'world-point-hold': 'emote_point01_all.fbx',
    'world-point-out': 'emote_point01_all.fbx',
    'world-idle-alt1': 'idle_LFF_all.fbx', 'world-idle-alt2': 'idle_RFF_all.fbx',
    'point': 'emote_point01_all.fbx',
    'happy-6': 'emote_clap03_all.fbx',
    'angry': 'emote_disagree_annoyedheadshake.fbx',
    'neutral-2': 'idle_once_slownod.fbx',
    'world-sit-nod-2': 'sitting_emote_agree_headnodyes.fbx',
    'world-sit-ack': 'sitting_emote_agree_acknowledge.fbx',
    'world-sit-shake': 'sitting_emote_disagree_headshake.fbx',
    'world-sit-sad': 'sitting_emote_disagree_drophead.fbx',
    'world-sit-disbelief': 'sitting_emote_disagree_disbelief.fbx',
}
# These seated-source takes contribute only communicative head/neck rotations.
# Their seated torso, root, arms and legs must never enter the standing rig.
HEAD_GESTURES = {'world-sit-nod-2', 'world-sit-ack', 'world-sit-shake', 'world-sit-sad', 'world-sit-disbelief'}
POSTURES = {'idle', 'idle-2', 'idle-3', 'idle-4', 'idle-7', 'world-idle-alt1', 'world-idle-alt2'}
ARM_GESTURES = {'happy', 'happy-2', 'happy-3', 'happy-6', 'raise-hand', 'raise-hand-2', 'point', 'world-point-in', 'world-point-hold', 'world-point-out'}

def fetch(url, path):
    temporary = path.with_suffix(path.suffix + '.download')
    try:
        subprocess.run(['curl', '-fsSL', '--retry', '3', '--max-time', '60', url, '-o', str(temporary)], check=True)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)

if __name__ == '__main__':
    out = ROOT / 'overte'; out.mkdir(parents=True, exist_ok=True)
    fetch(f'{BASE}/NOTICE.md', out / 'UPSTREAM-NOTICE.md')
    fetch('https://www.apache.org/licenses/LICENSE-2.0.txt', out / 'LICENSE.txt')
    entries = {}
    for name, source in SOURCES.items():
        remote = f'extra/{name}.vrma' if name in {'point', 'neutral-2'} else f'{name}.vrma'
        path = out / f'{name}.vrma'; fetch(f'{BASE}/{remote}', path)
        data = path.read_bytes(); size = struct.unpack_from('<I', data, 12)[0]
        gltf = json.loads(data[20:20+size])
        bones = gltf['extensions']['VRMC_vrm_animation']['humanoid']['humanBones']
        mask = [b for b in bones if b in ('head', 'neck', 'spine', 'chest', 'upperChest')]
        if name in HEAD_GESTURES:
            mask = [b for b in bones if b in ('head', 'neck')]
        if name.startswith('idle-talking') or name in ARM_GESTURES:
            mask = [b for b in bones if b in mask or any(x in b for x in ('Shoulder','UpperArm','LowerArm','Hand','Thumb','Index','Middle','Ring','Little'))]
        if name in POSTURES:
            mask = [b for b in bones if b not in ('leftEye', 'rightEye', 'jaw')]
        duration = max(gltf['accessors'][s['input']]['max'][0] for s in gltf['animations'][0]['samplers'])
        entries[f'overte-{name}'] = dict(url=f'/static/animations/meet/overte/{name}.vrma', bones=mask,
            duration=duration, bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
            license='Apache-2.0', source=f'{BASE}/{remote}', upstreamAnimation=source, revision=REVISION)
        if name in POSTURES:
            entries[f'overte-{name}']['posture'] = 'relaxed'
        if name in HEAD_GESTURES:
            entries[f'overte-{name}']['preservePosture'] = True
    (out / 'manifest.json').write_text(json.dumps(entries, indent=2)+'\n')
    (out / 'README.md').write_text(f'''# Overte conversational animations

{len(entries)} unmodified VRMA conversions from [Hanami](https://github.com/Undi95/Hanami/tree/{REVISION}/vrma), pinned to `{REVISION}`. Original FBX animation names, source URLs, durations and SHA-256 digests are recorded in manifest.json. These selected files are listed under Overte in UPSTREAM-NOTICE.md and licensed under Apache-2.0 (LICENSE.txt).

Copyright (c) 2013-2019, High Fidelity, Inc.
Copyright (c) 2019-2021, Vircadia contributors.
Copyright (c) 2022-2026, Overte e.V.

Original source: https://github.com/overte-org/overte/tree/master/interface/resources/avatar/animations

The five world-sit head gestures (nod-2, ack, shake, sad, disbelief) use only head and neck rotations. Their preservePosture flag retains the current standing base family; seated body tracks are never applied.

The upstream conversion notice describes retargeting, trimming and resampling. Emora does not modify these binaries. Gesture playback masks root, legs, expressions and gaze. The character-specific relaxed base layer uses humanoid rotations including hips and legs, while the stage owns root placement and the face retains its existing controller. Other assets mentioned in the upstream notice are not included here.

Reproduce: `python3 scripts/import_meet_vrma.py && python3 scripts/build_meet_vrma.py`.
''')
    print(f'Imported {len(entries)} Apache-2.0 clips.')
