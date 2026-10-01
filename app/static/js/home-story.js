// One scroll composition, using native scrolling and the existing motion controls.
// This public preview has no network, storage, microphone, or model dependency.
export function initLandingStory(launch, reducedMotion) {
  if (!launch) return { refresh() {}, destroy() {} };

  const hero = launch.querySelector('.launch-hero');
  const nav = launch.querySelector('.launch-nav');
  const memory = launch.querySelector('[data-memory-story]');
  const index = memory?.querySelector('[data-memory-index]');
  const chapters = [...(memory?.querySelectorAll('.memory-chapter') || [])];
  const scene = launch.querySelector('.launch-scene');
  const magnets = [...launch.querySelectorAll('[data-magnetic]')];
  const motionPreference = reducedMotion || matchMedia('(prefers-reduced-motion: reduce)');
  const finePointer = matchMedia('(hover: hover) and (pointer: fine)');
  const clamp = value => Math.min(1, Math.max(0, value));
  const values = new WeakMap();
  const removers = [];
  let frame = 0;
  let destroyed = false;
  let suspended = false;
  let printing = false;
  let geometryDirty = true;
  let memoryReady = false;
  let heroBounds;
  let memoryBounds;
  let magnetAim;
  let sceneAim;
  let previousMagnet;
  let modeInitialized = false;
  let preserveNativePosition = false;
  let readingAnchor;
  let lastViewportWidth = innerWidth;
  let lastViewportHeight = innerHeight;
  let lastScrollTop = window.scrollY;

  function listen(target, event, handler, options) {
    if (!target) return;
    target.addEventListener(event, handler, options);
    removers.push(() => target.removeEventListener(event, handler, options));
  }

  function write(element, property, value) {
    if (!element) return;
    let saved = values.get(element);
    if (!saved) { saved = new Map(); values.set(element, saved); }
    if (saved.get(property) === value) return;
    element.style.setProperty(property, value);
    saved.set(property, value);
  }

  function clear(element, properties) {
    if (!element) return;
    const saved = values.get(element);
    properties.forEach(property => {
      if (!saved?.has(property)) return;
      element.style.removeProperty(property);
      saved.delete(property);
    });
  }

  function clearPointers() {
    magnetAim = undefined;
    sceneAim = undefined;
    magnets.forEach(element => clear(element, ['--magnet-x', '--magnet-y']));
    clear(scene, ['--pointer-x', '--pointer-y']);
    previousMagnet = undefined;
  }

  function clearMotion() {
    clear(hero, ['--hero-progress']);
    clear(memory, ['--memory-progress', '--gather', '--keep', '--return', '--chapter-1', '--chapter-2', '--chapter-3']);
    if (memoryReady) {
      memory.classList.remove('story-ready');
      memoryReady = false;
      geometryDirty = true;
    }
    if (memory) delete memory.dataset.memoryPhase;
    if (index && index.textContent !== '01 / 03') index.textContent = '01 / 03';
    clearPointers();
  }

  function cancelFrame() {
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
  }

  function isSuspended() {
    return document.hidden || suspended || launch.dataset.pageHidden === 'true';
  }

  function isRunning() {
    return launch.dataset.motion === 'running' && !motionPreference.matches &&
      !printing && !isSuspended();
  }

  function schedule() {
    if (destroyed || isSuspended() || frame) return;
    frame = requestAnimationFrame(render);
  }

  function refresh() {
    if (destroyed) return;
    geometryDirty = true;
    if (isSuspended()) {
      cancelFrame();
      // Hiding a tab must not collapse a pinned chapter or alter the saved
      // scroll position. Only an explicit static mode releases that geometry.
      clearPointers();
      return;
    }
    schedule();
  }

  function measure(element, scrollTop) {
    if (!element) return undefined;
    const box = element.getBoundingClientRect();
    return { top: box.top + scrollTop, height: box.height };
  }

  function pointerOffset(aim, bounds, limit) {
    if (!aim || !bounds?.width || !bounds?.height) return undefined;
    return {
      x: (clamp((aim.x - bounds.left) / bounds.width) * 2 - 1) * limit,
      y: (clamp((aim.y - bounds.top) / bounds.height) * 2 - 1) * limit,
    };
  }

  function captureReadingAnchor(scrollTop, chapterBoxes, enhancing, previousBounds) {
    if (!memoryBounds || !chapters.length || !modeInitialized || printing || preserveNativePosition) return;
    const resized = innerWidth !== lastViewportWidth || innerHeight !== lastViewportHeight;
    const priorPinned = memoryReady && resized && previousBounds;
    const bounds = priorPinned ? previousBounds : memoryBounds;
    const viewportHeight = priorPinned ? lastViewportHeight : innerHeight;
    const top = bounds.top - (priorPinned ? lastScrollTop : scrollTop);
    const bottom = top + bounds.height;
    // A mode switch outside the story must leave ordinary page scrolling alone.
    if (top >= viewportHeight || bottom <= 82) return;
    let phase;
    if (memoryReady) {
      // Restrict release anchoring to the pinned portion of the composition.
      if (top > 82 || bottom < viewportHeight) return;
      phase = ['conversation', 'select', 'remember'].indexOf(memory.dataset.memoryPhase);
      if (phase < 0) {
        const progress = Number(memory.style.getPropertyValue('--memory-progress')) || 0;
        phase = progress < .34 ? 0 : progress < .67 ? 1 : 2;
      }
    } else {
      const readingTop = Math.min(140, innerHeight * .2);
      if (top > readingTop || bottom <= readingTop) return;
      phase = chapterBoxes.findIndex(box => box.top <= readingTop && box.bottom > readingTop);
      if (phase < 0) {
        phase = chapterBoxes.reduce((closest, box, candidate) =>
          Math.abs(box.top - readingTop) < Math.abs(chapterBoxes[closest].top - readingTop)
            ? candidate : closest, 0);
      }
    }
    return { phase, enhancing };
  }

  function render() {
    frame = 0;
    if (destroyed || isSuspended()) return;

    let scrollTop = window.scrollY;
    const running = isRunning();
    const desktopMotion = running && innerWidth >= 901;
    const eligible = Boolean(memory) && desktopMotion && innerHeight >= 650;
    const readyChanged = eligible !== memoryReady;
    const pointerEnabled = desktopMotion && finePointer.matches;
    const previousMemoryBounds = memoryBounds;

    // Read every required box first. Scroll frames otherwise use cached document
    // positions, so an offscreen chapter causes no layout reads or repeated writes.
    if (geometryDirty) {
      heroBounds = measure(hero, scrollTop);
      memoryBounds = measure(memory, scrollTop);
      geometryDirty = false;
    }
    const magnetBox = pointerEnabled && magnetAim
      ? magnetAim.target.getBoundingClientRect() : undefined;
    const sceneBox = pointerEnabled && sceneAim
      ? scene?.getBoundingClientRect() : undefined;
    const chapterBoxes = readyChanged || readingAnchor
      ? chapters.map(chapter => chapter.getBoundingClientRect()) : [];
    const transitionAnchor = readyChanged
      ? captureReadingAnchor(scrollTop, chapterBoxes, eligible, previousMemoryBounds) : undefined;
    let anchorTop;
    if (readingAnchor && !readyChanged && memoryBounds) {
      anchorTop = readingAnchor.enhancing
        ? memoryBounds.top - 82 + [.06, .5, .93][readingAnchor.phase] *
          Math.max(1, memoryBounds.height - (innerHeight - 82))
        : chapterBoxes[readingAnchor.phase]?.top + scrollTop - Math.min(140, innerHeight * .2);
    }
    const magnetOffset = pointerOffset(magnetAim, magnetBox, 5);
    const sceneOffset = pointerOffset(sceneAim, sceneBox, 8);

    if (readyChanged) {
      memory.classList.toggle('story-ready', eligible);
      memoryReady = eligible;
      readingAnchor = transitionAnchor;
      // The enhanced height changes document geometry. Measure its settled size
      // on a separate frame instead of interleaving layout reads and writes.
      geometryDirty = true;
      schedule();
    } else if (readingAnchor) {
      // This one-time correction preserves the chosen chapter when its layout
      // changes. It never writes history or runs during normal scroll updates.
      readingAnchor = undefined;
      if (Number.isFinite(anchorTop) && Math.abs(anchorTop - scrollTop) > 1) {
        scrollTop = Math.max(0, anchorTop);
        window.scrollTo({ top: scrollTop, behavior: 'instant' });
      }
    }
    modeInitialized = true;
    preserveNativePosition = false;
    lastViewportWidth = innerWidth;
    lastViewportHeight = innerHeight;
    lastScrollTop = scrollTop;
    nav?.classList.toggle('is-scrolled', scrollTop > 28);
    if (!desktopMotion) {
      clearMotion();
      return;
    }

    if (heroBounds?.height) {
      write(hero, '--hero-progress', clamp((scrollTop - heroBounds.top) / heroBounds.height).toFixed(4));
    }
    if (eligible && !readyChanged && memoryBounds) {
      const distance = Math.max(1, memoryBounds.height - (innerHeight - 82));
      const progress = clamp((82 - (memoryBounds.top - scrollTop)) / distance);
      const phase = progress < .34 ? 0 : progress < .67 ? 1 : 2;
      write(memory, '--memory-progress', progress.toFixed(4));
      write(memory, '--gather', clamp(progress / .36).toFixed(4));
      write(memory, '--keep', clamp((progress - .32) / .32).toFixed(4));
      write(memory, '--return', clamp((progress - .64) / .36).toFixed(4));
      write(memory, '--chapter-1', (1 - clamp((progress - .27) / .10)).toFixed(4));
      write(memory, '--chapter-2', (clamp((progress - .27) / .10) * (1 - clamp((progress - .60) / .10))).toFixed(4));
      write(memory, '--chapter-3', clamp((progress - .60) / .10).toFixed(4));
      const phaseName = ['conversation', 'select', 'remember'][phase];
      if (memory.dataset.memoryPhase !== phaseName) memory.dataset.memoryPhase = phaseName;
      const label = `0${phase + 1} / 03`;
      if (index && index.textContent !== label) index.textContent = label;
    } else if (!eligible) {
      clear(memory, ['--memory-progress', '--gather', '--keep', '--return', '--chapter-1', '--chapter-2', '--chapter-3']);
      if (memory) delete memory.dataset.memoryPhase;
      if (index && index.textContent !== '01 / 03') index.textContent = '01 / 03';
    }

    if (!pointerEnabled) {
      clearPointers();
      return;
    }
    if (previousMagnet && previousMagnet !== magnetAim?.target) {
      clear(previousMagnet, ['--magnet-x', '--magnet-y']);
    }
    if (magnetOffset) {
      write(magnetAim.target, '--magnet-x', `${magnetOffset.x.toFixed(2)}px`);
      write(magnetAim.target, '--magnet-y', `${magnetOffset.y.toFixed(2)}px`);
    }
    previousMagnet = magnetAim?.target;
    if (sceneOffset) {
      write(scene, '--pointer-x', `${sceneOffset.x.toFixed(2)}px`);
      write(scene, '--pointer-y', `${sceneOffset.y.toFixed(2)}px`);
    } else {
      clear(scene, ['--pointer-x', '--pointer-y']);
    }
  }

  listen(window, 'scroll', () => {
    magnetAim = undefined;
    sceneAim = undefined;
    schedule();
  }, { passive: true });
  listen(window, 'resize', refresh, { passive: true });
  listen(window, 'emora:landing-motion', refresh);
  listen(document, 'emora:landing-motion', refresh);
  listen(launch, 'emora:landing-motion', refresh);
  listen(motionPreference, 'change', refresh);
  listen(finePointer, 'change', refresh);
  listen(document, 'visibilitychange', refresh);
  listen(window, 'pagehide', () => {
    suspended = true;
    readingAnchor = undefined;
    cancelFrame();
    clearPointers();
  });
  listen(window, 'pageshow', () => {
    suspended = false;
    readingAnchor = undefined;
    preserveNativePosition = true;
    refresh();
  });
  listen(window, 'beforeprint', () => {
    printing = true;
    readingAnchor = undefined;
    cancelFrame();
    clearMotion();
  });
  listen(window, 'afterprint', () => { printing = false; refresh(); });

  magnets.forEach(target => {
    listen(target, 'pointermove', event => {
      if (event.pointerType === 'touch' || !finePointer.matches || !isRunning()) return;
      magnetAim = { target, x: event.clientX, y: event.clientY };
      schedule();
    }, { passive: true });
    listen(target, 'pointerleave', () => { magnetAim = undefined; schedule(); });
  });
  listen(scene, 'pointermove', event => {
    if (event.pointerType === 'touch' || !finePointer.matches || !isRunning()) return;
    sceneAim = { x: event.clientX, y: event.clientY };
    schedule();
  }, { passive: true });
  listen(scene, 'pointerleave', () => { sceneAim = undefined; schedule(); });

  const sizeObserver = 'ResizeObserver' in window ? new ResizeObserver(refresh) : undefined;
  [launch, hero, memory].filter(Boolean).forEach(element => sizeObserver?.observe(element));
  document.fonts?.ready.then(() => { if (!destroyed) refresh(); });
  refresh();

  return {
    refresh,
    destroy() {
      if (destroyed) return;
      destroyed = true;
      readingAnchor = undefined;
      cancelFrame();
      sizeObserver?.disconnect();
      removers.splice(0).forEach(remove => remove());
      clearMotion();
      nav?.classList.remove('is-scrolled');
    },
  };
}
