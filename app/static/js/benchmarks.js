import { applyTheme, toggleTheme } from './common.js';

// The measurements are a published snapshot. Controls only inspect that snapshot;
// visiting this page never runs a model, takes a device measurement, or calls an API.
const page = document.querySelector('.benchmark-page');

if (page) {
  try { applyTheme(); } catch (_) { /* Keep the theme already resolved by base.html. */ }
  document.querySelectorAll('[data-theme-toggle]').forEach(button => {
    if (button.dataset.themeBound === 'true') return;
    button.dataset.themeBound = 'true';
    button.addEventListener('click', () => {
      try { toggleTheme(); } catch (_) { /* Theme storage may be unavailable. */ }
    });
  });

  let snapshot = null;
  try {
    snapshot = JSON.parse(document.getElementById('benchmark-data')?.textContent || 'null');
  } catch (_) { /* Keep every server-rendered value when the snapshot is unavailable. */ }

  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  const motionButton = document.querySelector('[data-benchmark-motion]');
  let userPaused = false;
  let syncScrollStory = () => {};

  function syncMotion() {
    const paused = userPaused || reducedMotion.matches || document.hidden;
    page.dataset.motion = paused ? 'paused' : 'running';
    page.classList.toggle('is-reduced-motion', reducedMotion.matches);
    syncScrollStory();
    if (!motionButton) return;
    motionButton.hidden = false;
    motionButton.disabled = reducedMotion.matches;
    motionButton.setAttribute('aria-pressed', String(userPaused || reducedMotion.matches));
    motionButton.setAttribute('aria-label', reducedMotion.matches
      ? 'Animations off: reduced motion preference'
      : userPaused ? 'Resume animations' : 'Pause animations');
    const label = motionButton.querySelector('[data-motion-label]');
    if (label) label.textContent = reducedMotion.matches ? 'Motion off' : userPaused ? 'Resume motion' : 'Pause motion';
    const icon = motionButton.querySelector('[data-motion-icon]');
    if (icon) icon.textContent = userPaused || reducedMotion.matches ? '▷' : 'Ⅱ';
  }

  motionButton?.addEventListener('click', () => {
    userPaused = !userPaused;
    syncMotion();
  });
  reducedMotion.addEventListener('change', syncMotion);
  document.addEventListener('visibilitychange', syncMotion);
  syncMotion();

  // Content starts visible. Observation adds a one-time graphic entrance only.
  const reveals = [...page.querySelectorAll('[data-benchmark-reveal], [data-benchmark-panel], .benchmark-hero, .benchmark-frame-panel')];
  if ('IntersectionObserver' in window) {
    const observer = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (!entry.isIntersecting) return;
        entry.target.classList.add('is-seen');
        observer.unobserve(entry.target);
      });
    }, { threshold: 0.12 });
    reveals.forEach(element => observer.observe(element));
  } else {
    reveals.forEach(element => element.classList.add('is-seen'));
  }

  const explorer = page.querySelector('.benchmark-explorer');
  const tabs = [...page.querySelectorAll('[data-benchmark-tab]')];
  const panels = [...page.querySelectorAll('[data-benchmark-panel]')];
  const metricFor = button => button.dataset.benchmarkTab;
  const availableTabs = tabs.filter(button => panels.some(panel => panel.dataset.benchmarkPanel === metricFor(button)));

  function activateMetric(metric, focus = false) {
    if (!panels.some(panel => panel.dataset.benchmarkPanel === metric)) return;
    if (explorer) explorer.dataset.activeMetric = metric;
    availableTabs.forEach(button => {
      const selected = metricFor(button) === metric;
      button.setAttribute('aria-selected', String(selected));
      button.tabIndex = selected ? 0 : -1;
      if (selected && focus) button.focus();
    });
    panels.forEach(panel => {
      panel.hidden = panel.dataset.benchmarkPanel !== metric;
      panel.setAttribute('role', 'tabpanel');
      panel.setAttribute('aria-labelledby', `tab-${panel.dataset.benchmarkPanel}`);
    });
  }

  if (availableTabs.length) {
    panels.forEach(panel => panel.setAttribute('role', 'tabpanel'));
    page.querySelectorAll('[data-benchmark-tabs]').forEach(container => { container.hidden = false; });
    availableTabs.forEach((button, index) => {
      button.hidden = false;
      button.addEventListener('click', () => activateMetric(metricFor(button)));
      button.addEventListener('keydown', event => {
        let next;
        if (event.key === 'ArrowRight') next = (index + 1) % availableTabs.length;
        else if (event.key === 'ArrowLeft') next = (index + availableTabs.length - 1) % availableTabs.length;
        else if (event.key === 'Home') next = 0;
        else if (event.key === 'End') next = availableTabs.length - 1;
        else return;
        event.preventDefault();
        activateMetric(metricFor(availableTabs[next]), true);
      });
    });
    const initial = availableTabs.find(button => metricFor(button) === explorer?.dataset.activeMetric)
      || availableTabs.find(button => button.getAttribute('aria-selected') === 'true')
      || availableTabs[0];
    activateMetric(metricFor(initial));
  }

  const ms = new Intl.NumberFormat('en-US', { maximumFractionDigits: 1 });
  const models = Array.isArray(snapshot?.models) ? snapshot.models : [];
  const latencyPanel = panels.find(panel => panel.dataset.benchmarkPanel === 'latency');
  const scenarioControls = [...page.querySelectorAll('[data-benchmark-scenario]')];
  const isFiniteNumber = value => typeof value === 'number' && Number.isFinite(value);

  const qualityPanel = panels.find(panel => panel.dataset.benchmarkPanel === 'quality');
  const qualitySelect = qualityPanel?.querySelector('[data-quality-dataset]');
  const qualityViews = [...(qualityPanel?.querySelectorAll('[data-quality-view]') || [])];
  const answerChecks = Array.isArray(snapshot?.answerChecks) ? snapshot.answerChecks : [];
  if (qualityPanel && qualitySelect && answerChecks.length && qualityViews.length) {
    const announcement = qualityPanel.querySelector('[data-quality-announcement]');
    function selectQuestionSet(id, announce = false) {
      const check = answerChecks.find(item => item.id === id);
      if (!check || !qualityViews.some(view => view.dataset.qualityView === id)) return;
      qualityPanel.dataset.activeDataset = id;
      qualitySelect.value = id;
      qualityViews.forEach(view => { view.hidden = view.dataset.qualityView !== id; });
      if (announce && announcement) {
        announcement.textContent = `${check.label}, measured ${check.displayDate}. ${check.rows.map(row => `${row.label}, ${row.setupLabel}: ${row.quality.correct} of ${row.quality.sampleCount} strict answers passed.`).join(' ')}`;
      }
      syncScrollStory();
    }
    qualityPanel.querySelectorAll('.benchmark-quality-controls').forEach(control => { control.hidden = false; });
    qualitySelect.addEventListener('change', () => selectQuestionSet(qualitySelect.value, true));
    selectQuestionSet(qualitySelect.value || answerChecks[0].id);
  }

  if (latencyPanel && models.length && scenarioControls.length) {
    const measuredMedians = models.flatMap(model => [
      model.latency?.summary?.medianMs,
      ...(model.latency?.scenarios || []).map(scenario => scenario.medianMs),
    ]).filter(isFiniteNumber);
    const suppliedMax = Number(latencyPanel.dataset.scaleMaxMs || latencyPanel.dataset.scaleMax);
    // A fixed domain across scenarios preserves meaningful bar comparisons.
    const maximum = suppliedMax > 0 ? suppliedMax : Math.max(...measuredMedians, 1);
    const scaleLabel = latencyPanel.querySelector('[data-latency-scale]');
    if (scaleLabel) scaleLabel.textContent = `${ms.format(maximum)} ms`;

    function selectScenario(id) {
      const overall = !id || id === 'all' || id === 'overall';
      scenarioControls.forEach(control => {
        if (control.tagName === 'SELECT') control.value = overall ? 'all' : id;
        else control.setAttribute('aria-pressed', String(overall
          ? ['all', 'overall'].includes(control.dataset.benchmarkScenario)
          : control.dataset.benchmarkScenario === id));
      });
      latencyPanel.dataset.activeScenario = overall ? 'all' : id;

      latencyPanel.querySelectorAll('[data-model-id]').forEach(row => {
        const model = models.find(item => item.id === row.dataset.modelId);
        if (!model) return;
        const latency = model.latency || {};
        const result = overall ? latency.summary : (latency.scenarios || []).find(item => item.id === id);
        const value = row.querySelector('[data-value]');
        const detail = row.querySelector('[data-detail]');
        const bar = row.querySelector('.benchmark-bar');
        const available = isFiniteNumber(result?.medianMs);
        row.dataset.available = String(available);
        if (bar) bar.style.setProperty('--bar-percent', String(available ? Math.min(100, Math.max(0, result.medianMs / maximum * 100)) : 0));
        if (value) value.textContent = available ? `${ms.format(result.medianMs)} ms` : 'Not measured';
        if (!detail) return;
        if (!available) {
          detail.textContent = 'No result for this scenario.';
          return;
        }
        const total = latency.sampleCount;
        const scenarioCount = latency.scenarios?.length || 0;
        const count = overall ? total : isFiniteNumber(result.sampleCount)
          ? result.sampleCount : isFiniteNumber(total) && scenarioCount > 0 && total % scenarioCount === 0
            ? total / scenarioCount : null;
        detail.textContent = [
          isFiniteNumber(result.p95Ms) ? `p95 ${ms.format(result.p95Ms)} ms` : null,
          isFiniteNumber(count) ? `${count} trial${count === 1 ? '' : 's'}` : null,
        ].filter(Boolean).join(' · ');
      });
    }

    scenarioControls.forEach(control => {
      control.hidden = false;
      const select = control.tagName === 'SELECT';
      control.addEventListener(select ? 'change' : 'click', () => selectScenario(select ? control.value : control.dataset.benchmarkScenario));
    });
    // Preserve server-rendered initial values; only deliberate selection changes them.
  }

  const intervals = snapshot?.browser?.frameIntervalsMs;
  const readout = page.querySelector('[data-frame-readout]');
  const framePoints = [...page.querySelectorAll('[data-frame-index]')];
  if (Array.isArray(intervals) && readout && framePoints.length) {
    function showFrame(point, announce) {
      const index = Number(point.dataset.frameIndex);
      const interval = intervals[index];
      if (!Number.isInteger(index) || !isFiniteNumber(interval)) return;
      // Pointer exploration is quiet. Keyboard and clicks announce a chosen point.
      readout.setAttribute('aria-live', announce ? 'polite' : 'off');
      readout.textContent = `Frame ${index + 1} of ${intervals.length} · ${ms.format(interval)} ms`;
      framePoints.forEach(item => item.classList.toggle('is-selected', item === point));
    }

    framePoints.forEach(point => {
      const index = Number(point.dataset.frameIndex);
      if (!Number.isInteger(index) || !isFiniteNumber(intervals[index])) return;
      point.setAttribute('aria-label', `Frame ${index + 1}, ${ms.format(intervals[index])} milliseconds`);
      point.addEventListener('pointerenter', () => showFrame(point, false));
      point.addEventListener('focus', () => showFrame(point, true));
      point.addEventListener('click', () => showFrame(point, true));
      point.addEventListener('keydown', event => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault();
        showFrame(point, true);
      });
    });
  }

  const improvement = snapshot?.improvement;
  const improvementStory = page.querySelector('.benchmark-improvement-story');
  const profileControls = [...page.querySelectorAll('.benchmark-profile-controls button[data-profile-mode]')];
  const profiles = improvement?.status === 'completed' && Array.isArray(improvement.profiles)
    ? improvement.profiles : [];
  const datasets = Array.isArray(improvement?.datasets) ? improvement.datasets : [];

  if (improvementStory && profiles.length && datasets.length && profileControls.length) {
    const profileViews = [...improvementStory.querySelectorAll('[data-profile-view]')];
    const announcement = improvementStory.querySelector('[data-profile-announcement]');
    function activateProfile(id, announce = false) {
      const profile = profiles.find(item => item.id === id);
      if (!profile || !profileViews.some(view => view.dataset.profileView === id)) return;
      improvementStory.dataset.profileMode = id;
      profileControls.forEach(control => {
        control.hidden = false;
        control.setAttribute('aria-pressed', String(control.dataset.profileMode === id));
      });
      profileViews.forEach(view => { view.hidden = view.dataset.profileView !== id; });
      const score = datasets.find(item => item.id === (improvementStory.dataset.scoreDataset || 'regression'))?.results?.find(item => item.profileId === id);
      if (isFiniteNumber(score?.accuracyPercent)) {
        improvementStory.style.setProperty('--active-score', String(Math.min(1, Math.max(0, score.accuracyPercent / 100))));
      }
      if (announce && announcement) {
        const results = datasets.map(dataset => {
          const result = dataset.results?.find(item => item.profileId === id);
          return result ? `${dataset.label}: ${result.correct} of ${result.sampleCount} strict answers passed.` : null;
        }).filter(Boolean);
        announcement.textContent = `${profile.label}. ${results.join(' ')}`;
      }
      syncScrollStory();
    }
    improvementStory.querySelectorAll('.benchmark-profile-controls').forEach(element => { element.hidden = false; });
    profileControls.forEach(control => control.addEventListener('click', () => activateProfile(control.dataset.profileMode, true)));
    const initial = profileControls.find(control => control.getAttribute('aria-pressed') === 'true')?.dataset.profileMode
      || profiles.find(profile => profile.id === 'revised')?.id || profiles[0].id;
    activateProfile(initial);
  }

  const answerLab = page.querySelector('.benchmark-answer-lab');
  const answerModel = answerLab?.querySelector('[data-answer-model]');
  const answerDataset = answerLab?.querySelector('[data-answer-dataset]');
  const answerQuestion = answerLab?.querySelector('[data-answer-question]');
  const answerFilters = [...(answerLab?.querySelectorAll('[data-answer-filter]') || [])];

  if (answerLab && answerModel && answerDataset && answerQuestion && profiles.length && datasets.length) {
    const fields = Object.fromEntries(['prompt', 'output', 'expected', 'parsed', 'status', 'count', 'row', 'timing', 'tokens']
      .map(name => [name, answerLab.querySelector(`[data-answer-${name}]`)]));
    const article = answerLab.querySelector('.benchmark-lab-answer');
    const empty = answerLab.querySelector('.benchmark-lab-empty');
    let activeFilter = answerFilters.find(control => control.getAttribute('aria-pressed') === 'true')?.dataset.answerFilter || 'all';
    let selectedRow = answerQuestion.value;
    let visibleSamples = [];

    const classification = sample => sample.error ? 'error' : sample.correct ? 'exact'
      : sample.parsedFinal === null || sample.parsedFinal === undefined ? 'format' : 'numeric';
    const verdicts = {
      exact: 'Strict check passed · required marker and final number match',
      format: 'Format failure · required #### numeric answer was absent or malformed',
      numeric: 'Numeric mismatch · formatted final number differs from the expected answer',
      error: 'Generation failed · no scored answer',
    };
    const setText = (name, text) => { if (fields[name]) fields[name].textContent = text; };

    function populateSelect(select, items, preferred) {
      const fragment = document.createDocumentFragment();
      items.forEach(item => {
        const option = document.createElement('option');
        option.value = item.id;
        option.textContent = item.label;
        fragment.append(option);
      });
      select.replaceChildren(fragment);
      select.value = items.some(item => item.id === preferred) ? preferred : items[0]?.id || '';
      select.hidden = false;
    }

    function renderAnswer() {
      selectedRow = answerQuestion.value;
      const sample = visibleSamples.find(item => String(item.rowIndex) === selectedRow);
      if (!sample) return;
      const type = classification(sample);
      if (article) article.dataset.answerOutcome = type;
      setText('prompt', sample.question || 'Question text unavailable in this record.');
      setText('output', sample.output || (sample.error ? `Recorded generation error: ${sample.error}` : 'No visible output was recorded.'));
      setText('expected', sample.expectedFinal === null || sample.expectedFinal === undefined ? 'Not recorded' : String(sample.expectedFinal));
      setText('parsed', sample.parsedFinal === null || sample.parsedFinal === undefined ? 'No valid #### final number' : String(sample.parsedFinal));
      setText('status', verdicts[type]);
      setText('row', `GSM8K row ${sample.rowIndex}`);
      setText('timing', isFiniteNumber(sample.latencyMs) ? `${ms.format(sample.latencyMs)} ms` : 'Timing unavailable');
      setText('tokens', isFiniteNumber(sample.outputTokens) ? `${sample.outputTokens} visible tokens` : 'Token count unavailable');
      if (fields.output) fields.output.scrollTop = 0;
      syncScrollStory();
    }

    function filterAnswers() {
      const dataset = datasets.find(item => item.id === answerDataset.value);
      const result = dataset?.results?.find(item => item.profileId === answerModel.value);
      const samples = Array.isArray(result?.samples) ? result.samples : [];
      visibleSamples = samples.filter(sample => activeFilter === 'all' || classification(sample) === activeFilter);
      const options = visibleSamples.map(sample => ({
        id: String(sample.rowIndex),
        label: `Row ${sample.rowIndex} · ${classification(sample) === 'exact' ? 'Passed' : classification(sample) === 'format' ? 'Format failure' : classification(sample) === 'numeric' ? 'Numeric mismatch' : 'Generation error'}`,
      }));
      populateSelect(answerQuestion, options, selectedRow);
      answerQuestion.disabled = !visibleSamples.length;
      answerFilters.forEach(control => {
        control.hidden = false;
        control.setAttribute('aria-pressed', String(control.dataset.answerFilter === activeFilter));
      });
      setText('count', `${visibleSamples.length} of ${samples.length} recorded answers${activeFilter === 'all' ? '' : ` · ${activeFilter === 'exact' ? 'strict passes' : activeFilter === 'format' ? 'format failures' : activeFilter === 'numeric' ? 'numeric mismatches' : 'generation errors'}`}`);
      if (article) article.hidden = !visibleSamples.length;
      if (empty) {
        empty.hidden = Boolean(visibleSamples.length);
        empty.textContent = 'No recorded answers match this filter for the selected profile and question set.';
      }
      if (visibleSamples.length) renderAnswer();
      else syncScrollStory();
    }

    populateSelect(answerModel, profiles, answerModel.value || 'revised');
    populateSelect(answerDataset, datasets, answerDataset.value || 'regression');
    answerLab.querySelectorAll('.benchmark-lab-controls').forEach(element => { element.hidden = false; });
    answerLab.querySelectorAll('.benchmark-answer-filters').forEach(element => { element.hidden = false; });
    answerModel.addEventListener('change', filterAnswers);
    answerDataset.addEventListener('change', filterAnswers);
    answerQuestion.addEventListener('change', renderAnswer);
    answerFilters.forEach(control => control.addEventListener('click', () => {
      activeFilter = control.dataset.answerFilter;
      filterAnswers();
    }));
    if (fields.output) fields.output.tabIndex = 0;
    filterAnswers();
  }

  const distributionModels = Array.isArray(snapshot?.distributionModels) ? snapshot.distributionModels : [];
  const latencyPoints = [...page.querySelectorAll('[data-latency-model][data-latency-index]')];
  const latencyReadout = page.querySelector('[data-latency-readout]');
  if (distributionModels.length && latencyPoints.length && latencyReadout) {
    function showLatency(point, announce) {
      const model = distributionModels.find(item => item.id === point.dataset.latencyModel);
      const trial = model?.trials?.[Number(point.dataset.latencyIndex)];
      if (!model || !isFiniteNumber(trial?.latencyMs)) return;
      latencyReadout.setAttribute('aria-live', announce ? 'polite' : 'off');
      latencyReadout.textContent = `${model.label} · ${trial.label || trial.scenario} · repeat ${trial.repeat} · ${ms.format(trial.latencyMs)} ms${isFiniteNumber(trial.outputTokens) ? ` · ${trial.outputTokens} visible tokens` : ''}`;
      latencyPoints.forEach(item => item.classList.toggle('is-selected', item === point));
    }
    latencyPoints.forEach(point => {
      const model = distributionModels.find(item => item.id === point.dataset.latencyModel);
      const trial = model?.trials?.[Number(point.dataset.latencyIndex)];
      if (!model || !isFiniteNumber(trial?.latencyMs)) return;
      point.closest('svg')?.setAttribute('role', 'group');
      point.setAttribute('role', 'button');
      point.setAttribute('tabindex', '0');
      point.setAttribute('aria-label', `${model.label}, ${trial.label || trial.scenario}, repeat ${trial.repeat}, ${ms.format(trial.latencyMs)} milliseconds${isFiniteNumber(trial.outputTokens) ? `, ${trial.outputTokens} visible tokens` : ''}`);
      point.addEventListener('pointerenter', () => showLatency(point, false));
      point.addEventListener('focus', () => showLatency(point, true));
      point.addEventListener('click', () => showLatency(point, true));
      point.addEventListener('keydown', event => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault();
        showLatency(point, true);
      });
    });
  }

  const distributionCanvas = page.querySelector('.benchmark-distribution-canvas');
  if (distributionCanvas) {
    const syncCanvas = () => {
      const overflows = distributionCanvas.scrollWidth > distributionCanvas.clientWidth + 1;
      if (overflows) {
        distributionCanvas.setAttribute('tabindex', '0');
        distributionCanvas.setAttribute('role', 'region');
        distributionCanvas.setAttribute('aria-label', 'Timing observations. Scroll horizontally to inspect every trial.');
      } else {
        distributionCanvas.removeAttribute('tabindex');
        distributionCanvas.removeAttribute('role');
        distributionCanvas.removeAttribute('aria-label');
      }
    };
    window.addEventListener('resize', syncCanvas, { passive: true });
    document.fonts?.ready.then(syncCanvas);
    syncCanvas();
  }

  // Small pointer feedback has no animation loop and never moves on touch devices.
  const finePointer = matchMedia('(hover: hover) and (pointer: fine)');
  page.querySelectorAll('[data-benchmark-magnetic]').forEach(link => {
    const reset = () => {
      link.style.setProperty('--magnet-x', '0px');
      link.style.setProperty('--magnet-y', '0px');
    };
    link.addEventListener('pointermove', event => {
      if (!finePointer.matches || page.dataset.motion !== 'running') return reset();
      const box = link.getBoundingClientRect();
      const x = Math.max(-4, Math.min(4, (event.clientX - box.left - box.width / 2) * .04));
      const y = Math.max(-4, Math.min(4, (event.clientY - box.top - box.height / 2) * .04));
      link.style.setProperty('--magnet-x', `${x}px`);
      link.style.setProperty('--magnet-y', `${y}px`);
    });
    link.addEventListener('pointerleave', reset);
    link.addEventListener('blur', reset);
    reducedMotion.addEventListener('change', reset);
    motionButton?.addEventListener('click', reset);
  });

  // The scroll story moves the editorial words and the outcome specimen. Chart
  // coordinates, labels, and measured values never depend on scroll position.
  const clamp = value => Math.max(0, Math.min(1, value));
  const stages = [...page.querySelectorAll('.benchmark-hero, .benchmark-explorer, .benchmark-evidence, .benchmark-method, .benchmark-sources, .benchmark-close, .benchmark-improvement-story, .benchmark-answer-lab, .benchmark-distribution')]
    .map(element => ({
      element,
      heading: element.querySelector('h1, h2'),
      hero: element.classList.contains('benchmark-hero'),
      dimensional: element.matches('.benchmark-improvement-story, .benchmark-answer-lab, .benchmark-distribution'),
      graphic: element.querySelector('.benchmark-delta-orbit'),
      top: 0,
      height: 0,
      headingTop: 0,
      graphicTop: 0,
      previous: '',
      words: [],
    }));

  // Preserve text nodes, whitespace, emphasis, and line breaks. Each heading's
  // accessible name is exactly its original server-rendered sentence.
  stages.forEach(stage => {
    if (!stage.heading) return;
    const walker = document.createTreeWalker(stage.heading, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    nodes.forEach(node => {
      if (!node.textContent.trim()) return;
      const fragment = document.createDocumentFragment();
      node.textContent.split(/(\s+)/).forEach(part => {
        if (!part || /^\s+$/.test(part)) {
          fragment.append(document.createTextNode(part));
          return;
        }
        const word = document.createElement('span');
        word.className = 'benchmark-word';
        const inner = document.createElement('span');
        inner.className = 'benchmark-word-inner';
        inner.textContent = part;
        word.append(inner);
        fragment.append(word);
        stage.words.push(word);
      });
      node.replaceWith(fragment);
    });
    stage.heading.classList.add('benchmark-scroll-heading');
    stage.words.forEach((word, index) => {
      word.style.setProperty('--word-index', String(index));
      word.style.setProperty('--word-slant', String(index % 2 ? -1 : 1));
    });
    stage.element.classList.add('benchmark-scroll-scene');
  });

  page.querySelectorAll('.benchmark-cells').forEach(grid => {
    [...grid.children].forEach((cell, index) => {
      // Coordinates describe a decorative assembly, never a numeric axis.
      cell.style.setProperty('--cell-x', `${((index % 16) - 7.5) * 2.6}px`);
      cell.style.setProperty('--cell-y', `${(Math.floor(index / 16) - .5) * 22}px`);
      cell.style.setProperty('--cell-turn', `${(index % 3 - 1) * 15}deg`);
    });
  });

  const sequenceItems = [...page.querySelectorAll('.benchmark-method-steps>li, .benchmark-source-list>a, .benchmark-revision-timeline>li')]
    .map(element => ({ element, top: 0, previous: '' }));
  let scrollFrame = 0;
  let boundsDirty = true;
  let viewportHeight = innerHeight;

  function cacheStoryBounds() {
    const y = scrollY;
    viewportHeight = innerHeight;
    stages.forEach(stage => {
      const bounds = stage.element.getBoundingClientRect();
      stage.top = bounds.top + y;
      stage.height = bounds.height;
      stage.headingTop = (stage.heading?.getBoundingClientRect().top ?? bounds.top) + y;
      stage.graphicTop = (stage.graphic?.getBoundingClientRect().top ?? bounds.top) + y;
    });
    sequenceItems.forEach(item => { item.top = item.element.getBoundingClientRect().top + y; });
    boundsDirty = false;
  }

  function paintScrollStory() {
    scrollFrame = 0;
    if (page.dataset.motion !== 'running') return;
    if (boundsDirty) cacheStoryBounds();
    const y = scrollY;
    stages.forEach(stage => {
      const local = y - stage.top;
      // Only visible scenes incur style writes; everything before the viewport
      // settles once, and a reverse scroll naturally rewinds the composition.
      const scene = clamp((local + viewportHeight * .85) / (stage.height + viewportHeight * .35));
      const entry = clamp((y - stage.headingTop + viewportHeight * .9) / (viewportHeight * .5));
      const exit = stage.hero ? clamp(y / Math.max(viewportHeight * .9, 1))
        : stage.dimensional ? clamp((y - stage.headingTop) / Math.max(viewportHeight * .4, 1)) : 0;
      const assembly = stage.hero ? .3 + .7 * clamp(y / Math.max(viewportHeight * .55, 1)) : scene;
      const graphic = clamp((y - stage.graphicTop + viewportHeight * .9) / (viewportHeight * .65));
      const signature = [scene, entry, exit, assembly, graphic].map(value => value.toFixed(3)).join('/');
      if (signature === stage.previous) return;
      stage.previous = signature;
      stage.element.style.setProperty('--scene-progress', scene.toFixed(3));
      stage.element.style.setProperty('--heading-exit', exit.toFixed(3));
      stage.element.style.setProperty('--specimen-assembly', assembly.toFixed(3));
      stage.element.style.setProperty('--graphic-progress', graphic.toFixed(3));
      stage.words.forEach((word, index) => {
        const stagger = index / Math.max(stage.words.length, 1) * .26;
        word.style.setProperty('--word-progress', clamp((entry - stagger) / (1 - stagger)).toFixed(3));
      });
    });
    sequenceItems.forEach(item => {
      const progress = clamp((y - item.top + viewportHeight * .89) / (viewportHeight * .47));
      const value = progress.toFixed(3);
      if (value === item.previous) return;
      item.previous = value;
      item.element.style.setProperty('--sequence-progress', value);
    });
  }

  function scheduleScrollStory(remeasure = false) {
    if (remeasure) boundsDirty = true;
    if (page.dataset.motion !== 'running' || scrollFrame) return;
    scrollFrame = requestAnimationFrame(paintScrollStory);
  }

  syncScrollStory = () => {
    if (scrollFrame) cancelAnimationFrame(scrollFrame);
    scrollFrame = 0;
    scheduleScrollStory(true);
  };
  window.addEventListener('scroll', () => scheduleScrollStory(), { passive: true });
  window.addEventListener('resize', () => scheduleScrollStory(true), { passive: true });
  window.addEventListener('pageshow', () => scheduleScrollStory(true));
  availableTabs.forEach(button => button.addEventListener('click', () => scheduleScrollStory(true)));
  availableTabs.forEach(button => button.addEventListener('keydown', () => scheduleScrollStory(true)));
  page.querySelectorAll('details').forEach(details => details.addEventListener('toggle', () => scheduleScrollStory(true)));
  if ('ResizeObserver' in window) {
    const storyResize = new ResizeObserver(() => scheduleScrollStory(true));
    storyResize.observe(page.querySelector('main') || page);
  }
  document.fonts?.ready.then(() => scheduleScrollStory(true));
  scheduleScrollStory(true);

  page.classList.add('is-enhanced');
}
