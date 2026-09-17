"""Import the complete MIT-licensed conversational family, without altering binaries."""
import hashlib
import json
import re
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from import_meet_vrma import BASE, ROOT, REVISION, fetch


def main():
    out = ROOT / 'rocketbox'
    out.mkdir(parents=True, exist_ok=True)
    fetch(f'{BASE}/NOTICE.md', out / 'UPSTREAM-NOTICE.md')
    notice = (out / 'UPSTREAM-NOTICE.md').read_text()
    section = notice.split('## 4. Microsoft Rocketbox')[1].split('## 5.')[0]
    license_text = section.split('```')[1].strip()
    assert license_text.startswith('MIT License') and 'Microsoft Corporation' in license_text
    (out / 'LICENSE.txt').write_text(license_text + '\n')
    fetch('https://raw.githubusercontent.com/microsoft/Microsoft-Rocketbox/0943055db6ec570bcef9f2c8b41c9e5467c808f9/LICENSE.md', out / 'ORIGINAL-LICENSE.md')
    sources = dict(re.findall(r'\| `(rb-[^`]+)\.vrma` \| `([^`]+\.fbx)`', section))
    assert len(sources) == 38

    def import_clip(item):
        name, original = item
        path = out / f'{name}.vrma'
        fetch(f'{BASE}/{name}.vrma', path)
        data = path.read_bytes()
        size = struct.unpack_from('<I', data, 12)[0]
        gltf = json.loads(data[20:20 + size])
        bones = gltf['extensions']['VRMC_vrm_animation']['humanoid']['humanBones']
        posture = name in {'rb-idle', 'rb-idle-2', 'rb-idle-3', 'rb-idle-4'}
        mask = [b for b in bones if b not in ('leftEye', 'rightEye', 'jaw') and (posture or b not in ('hips', 'leftUpperLeg', 'rightUpperLeg', 'leftLowerLeg', 'rightLowerLeg', 'leftFoot', 'rightFoot', 'leftToes', 'rightToes'))]
        duration = max(gltf['accessors'][s['input']]['max'][0] for s in gltf['animations'][0]['samplers'])
        entry = dict(url=f'/static/animations/meet/rocketbox/{name}.vrma', bones=mask,
            duration=duration, bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
            license='MIT', source=f'{BASE}/{name}.vrma', upstreamAnimation=original,
            revision=REVISION, family='rocketbox')
        if posture:
            entry['posture'] = 'relaxed'
        return name, entry

    with ThreadPoolExecutor(max_workers=4) as pool:
        entries = dict(pool.map(import_clip, sorted(sources.items())))
    (out / 'manifest.json').write_text(json.dumps(entries, indent=2) + '\n')
    (out / 'README.md').write_text(f'''# Microsoft Rocketbox conversational motions

38 unmodified VRMA conversions from Hanami, revision `{REVISION}`.
Original animations: Microsoft Rocketbox, MIT, copyright Microsoft Corporation.
See LICENSE.txt and UPSTREAM-NOTICE.md for license and conversion details.
Each manifest entry records the original FBX, pinned download URL and SHA-256.

Source: https://github.com/microsoft/Microsoft-Rocketbox/tree/0943055db6ec570bcef9f2c8b41c9e5467c808f9
Conversions: https://github.com/Undi95/Hanami/tree/{REVISION}/vrma

Rocketbox gestures use a Rocketbox base pose. Family changes crossfade the whole
owned pose; an Overte resting arm pose is never overlaid on a Rocketbox gesture.
Root translation, eyes and expressions remain owned by the application.

Reproduce: `python3 scripts/import_rocketbox_vrma.py` then `python3 scripts/build_meet_vrma.py`.
''')
    print(f'Imported {len(entries)} MIT clips.')


if __name__ == '__main__':
    main()
