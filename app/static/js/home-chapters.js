// Native scrolling drives the lower landing chapters. The controller never
// advances a scene on a timer and does not request devices, data, or a model.
export function initLandingChapters(launch, reducedMotion) {
  if (!launch) return { refresh() {}, destroy() {} };

  const selector = [
    '.launch-vision', '.launch-voice', '.launch-presence', '.launch-reflection',
    '.launch-technology', '.launch-benchmarks', '.launch-demo', '.launch-meeting',
    '.launch-trust', '.launch-faq', '.launch-closing',
  ].join(',');
  const motionPreference = reducedMotion || matchMedia('(prefers-reduced-motion: reduce)');
  const clamp = value => Math.min(1, Math.max(0, value));
  const propertyNames = ['--chapter-progress', '--chapter-enter', '--chapter-exit', '--chapter-focus', '--vision-gather', '--vision-resolve'];
  const sections = [...launch.querySelectorAll(selector)].map(element => ({
    element, words: [], properties: new Map(), bounds: undefined, position: undefined,
  }));
  const restoredText = [];
  const removers = [];
  let frame = 0;
  let destroyed = false;
  let suspended = false;
  let printing = false;
  let geometryDirty = true;
  let enhanced = false;

  function listen(target, event, handler, options) {
    target?.addEventListener(event, handler, options);
    removers.push(() => target?.removeEventListener(event, handler, options));
  }

  // Whitespace remains in its original text nodes. <br>, <em>, and existing
  // title-line containers keep their meaning and the exact accessible text.
  sections.forEach(section => {
    section.element.querySelectorAll('h2').forEach(heading => {
      const walker = document.createTreeWalker(heading, NodeFilter.SHOW_TEXT, {
        acceptNode(node) {
          return node.parentElement?.closest('.chapter-word, [aria-hidden="true"]')
            ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
        },
      });
      const textNodes = [];
      while (walker.nextNode()) textNodes.push(walker.currentNode);
      const words = [];
      textNodes.forEach(original => {
        if (!original.textContent.trim()) return;
        const fragment = document.createDocumentFragment();
        const replacements = [];
        original.textContent.split(/(\s+)/u).filter(Boolean).forEach(text => {
          if (/^\s+$/u.test(text)) {
            const whitespace = document.createTextNode(text);
            replacements.push(whitespace);
            fragment.append(whitespace);
            return;
          }
          const word = document.createElement('span');
          const inner = document.createElement('span');
          word.className = 'chapter-word';
          inner.className = 'chapter-word-inner';
          inner.textContent = text;
          word.append(inner);
          replacements.push(word);
          words.push({ element: word, reveal: undefined });
          fragment.append(word);
        });
        restoredText.push({ original, parent: original.parentNode, replacements });
        original.replaceWith(fragment);
      });
      words.forEach((word, index) => {
        word.element.style.setProperty('--word-index', String(index));
        word.element.style.setProperty('--word-count', String(words.length));
        word.delay = words.length > 1 ? index / (words.length - 1) * .26 : 0;
      });
      section.words.push(...words);
    });
  });

  function write(section, property, number) {
    const value = number.toFixed(4);
    if (section.properties.get(property) === value) return;
    section.element.style.setProperty(property, value);
    section.properties.set(property, value);
  }

  function clearMotion() {
    if (!enhanced) return;
    sections.forEach(section => {
      section.element.classList.remove('chapter-motion');
      propertyNames.forEach(property => {
        if (section.properties.has(property)) section.element.style.removeProperty(property);
      });
      section.properties.clear();
      section.position = undefined;
      section.words.forEach(word => {
        if (word.reveal !== undefined) word.element.style.removeProperty('--word-reveal');
        word.reveal = undefined;
      });
    });
    enhanced = false;
  }

  function cancelFrame() {
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
  }

  function isSuspended() {
    return suspended || document.hidden || launch.dataset.pageHidden === 'true';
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
      clearMotion();
      return;
    }
    schedule();
  }

  function render() {
    frame = 0;
    if (destroyed || isSuspended()) return;
    if (!isRunning()) {
      clearMotion();
      return;
    }

    const scrollTop = window.scrollY;
    const viewportHeight = Math.max(1, window.innerHeight);
    const measured = geometryDirty;
    // Batch all reads before any class or custom-property write. Ordinary
    // scroll updates use these document positions without forcing layout.
    if (measured) {
      sections.forEach(section => {
        const box = section.element.getBoundingClientRect();
        section.bounds = { top: box.top + scrollTop, height: box.height };
      });
      geometryDirty = false;
    }
    if (!enhanced) {
      sections.forEach(section => section.element.classList.add('chapter-motion'));
      enhanced = true;
    }

    sections.forEach(section => {
      const bounds = section.bounds;
      if (!bounds || bounds.height <= 0) return;
      const top = bounds.top - scrollTop;
      const bottom = top + bounds.height;
      const position = top >= viewportHeight ? 'before' : bottom <= 0 ? 'after' : 'visible';
      // Offscreen chapters get their boundary once, then remain untouched
      // until they enter, leave, or their document geometry actually changes.
      if (!measured && position !== 'visible' && position === section.position) return;
      section.position = position;
      const progress = clamp((viewportHeight - top) / (viewportHeight + bounds.height));
      const enter = clamp((viewportHeight - top) / (viewportHeight * .72));
      const exit = clamp((viewportHeight * .26 - bottom) / (viewportHeight * .26));
      const focus = clamp(1 - Math.abs(progress - .5) * 2);
      write(section, '--chapter-progress', progress);
      write(section, '--chapter-enter', enter);
      write(section, '--chapter-exit', exit);
      write(section, '--chapter-focus', focus);
      if (section.element.classList.contains('launch-vision')) {
        write(section, '--vision-gather', clamp((viewportHeight * .9 - top) / (viewportHeight * .78)));
        write(section, '--vision-resolve', clamp((progress - .16) / .49));
      }
      section.words.forEach(word => {
        const reveal = clamp((enter - word.delay) / (1 - word.delay)).toFixed(4);
        if (word.reveal === reveal) return;
        word.element.style.setProperty('--word-reveal', reveal);
        word.reveal = reveal;
      });
    });
  }

  listen(window, 'scroll', schedule, { passive: true });
  listen(window, 'resize', refresh, { passive: true });
  listen(window, 'emora:landing-motion', refresh);
  listen(document, 'emora:landing-motion', refresh);
  listen(launch, 'emora:landing-motion', refresh);
  listen(motionPreference, 'change', refresh);
  listen(document, 'visibilitychange', refresh);
  listen(window, 'pagehide', () => {
    suspended = true;
    cancelFrame();
    clearMotion();
  });
  listen(window, 'pageshow', () => { suspended = false; refresh(); });
  listen(window, 'beforeprint', () => {
    printing = true;
    cancelFrame();
    clearMotion();
  });
  listen(window, 'afterprint', () => { printing = false; refresh(); });

  const sizeObserver = 'ResizeObserver' in window ? new ResizeObserver(refresh) : undefined;
  [launch, launch.querySelector('[data-memory-story]'), ...sections.map(section => section.element)]
    .filter(Boolean).forEach(element => sizeObserver?.observe(element));
  const attributeObserver = 'MutationObserver' in window ? new MutationObserver(refresh) : undefined;
  attributeObserver?.observe(launch, { attributes: true, attributeFilter: ['data-motion', 'data-page-hidden'] });
  const memory = launch.querySelector('[data-memory-story]');
  if (memory) attributeObserver?.observe(memory, { attributes: true, attributeFilter: ['class'] });
  document.fonts?.ready.then(() => { if (!destroyed) refresh(); });
  refresh();

  return {
    refresh,
    destroy() {
      if (destroyed) return;
      destroyed = true;
      cancelFrame();
      sizeObserver?.disconnect();
      attributeObserver?.disconnect();
      removers.splice(0).forEach(remove => remove());
      clearMotion();
      restoredText.forEach(({ original, parent, replacements }) => {
        const first = replacements.find(node => node.parentNode === parent);
        if (!first) return;
        parent.insertBefore(original, first);
        replacements.forEach(node => { if (node.parentNode === parent) node.remove(); });
      });
    },
  };
}
