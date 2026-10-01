import { initChrome, getToken, getStoredUser, apiRequest, setStoredUser, clearSession, syncChrome } from "./common.js";
import { initLandingStory } from "./home-story.js?v=20261001-story";
import { initLandingChapters } from "./home-chapters.js?v=20261001-chapters";

initChrome();

// Reuse the saved session immediately; verify without redirecting the public page.
const sessionLinks = [...document.querySelectorAll('[data-session-cta]')].map(link => ({link, href:link.getAttribute('href'), html:link.innerHTML}));
const sessionCopy = [...document.querySelectorAll('[data-session-copy]')].map(element => ({element, text:element.textContent}));
function syncLandingSession() {
  const signedIn = Boolean(getToken());
  const onboarding = signedIn && getStoredUser()?.onboardingRequired;
  document.querySelectorAll('[data-guest-nav]').forEach(element => {element.hidden = signedIn;});
  document.querySelectorAll('[data-auth-nav]').forEach(element => {
    element.hidden = !signedIn;
    element.href = onboarding ? '/onboarding' : '/dashboard';
    element.textContent = onboarding ? 'Continue setup' : 'Your workspace';
  });
  sessionLinks.forEach(({link, href, html}) => {
    link.innerHTML = html;
    link.setAttribute('href', signedIn ? onboarding ? '/onboarding' : link.dataset.sessionHref : href);
    if (signedIn) {
      const label = onboarding ? 'Continue your introduction' : link.dataset.sessionLabel;
      const text = [...link.childNodes].find(node => node.nodeType === Node.TEXT_NODE && node.textContent.trim());
      if (text) text.textContent = label + ' ';
    }
  });
  sessionCopy.forEach(({element, text}) => {element.textContent = signedIn ? element.dataset.sessionCopy : text;});
}
async function refreshLandingSession() {
  syncLandingSession();
  const token = getToken();
  if (!token) return;
  try {
    const response = await apiRequest('/api/auth/verify', {auth:true});
    if (getToken() !== token) return; // A later sign-out or login owns the page.
    if (response?.user) {setStoredUser(response.user); syncChrome();}
  } catch (error) {
    if (getToken() !== token) return;
    if (error.status === 401 || error.status === 403) clearSession();
  }
  syncLandingSession();
}
window.addEventListener('storage', event => {
  if (event.key === 'token' || event.key === 'user' || event.key === null) void refreshLandingSession();
});
window.addEventListener('pageshow', event => {if (event.persisted) void refreshLandingSession();});
void refreshLandingSession();

const menuButton = document.querySelector("[data-cinematic-menu]");
const nav = document.querySelector(".cinematic-nav");
if (menuButton) menuButton.hidden = false;

menuButton?.addEventListener("click", () => {
  const open = nav?.classList.toggle("menu-open") ?? false;
  menuButton.setAttribute("aria-expanded", String(open));
});

nav?.querySelectorAll("a").forEach((link) => {
  link.addEventListener("click", () => {
    nav.classList.remove("menu-open");
    menuButton?.setAttribute("aria-expanded", "false");
  });
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && nav?.classList.contains("menu-open")) {
    nav.classList.remove("menu-open");
    menuButton.setAttribute("aria-expanded", "false");
    menuButton.focus();
  }
});
window.addEventListener('resize', () => {
  if (innerWidth > 700) {
    nav?.classList.remove('menu-open');
    menuButton?.setAttribute('aria-expanded', 'false');
  }
});

// Deliberately local examples: nothing entered or selected here is stored.
const arrivalReplies = {
  listen: "You don’t need the whole plan yet. Tell me what matters most about this idea. We can start there.",
  think: "Let’s take one step at a time. Who is this idea for, and what is the smallest version you could try?",
  light: "Big idea, tiny first step. Even the grandest plans can begin on a napkin. Tea break brainstorm?",
};
document.querySelectorAll('[data-arrival-style]').forEach(button => {
  button.addEventListener('click', () => {
    document.querySelectorAll('[data-arrival-style]').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
    const reply=document.getElementById('arrival-reply');reply.textContent=arrivalReplies[button.dataset.arrivalStyle];
    document.querySelector('[data-preview-index]').textContent=`0${Object.keys(arrivalReplies).indexOf(button.dataset.arrivalStyle)+1} / 03`;
    if(!matchMedia('(prefers-reduced-motion: reduce)').matches && document.querySelector('.launch')?.dataset.motion !== 'paused') reply.animate([{opacity:.15,transform:'translateX(18px)'},{opacity:1,transform:'none'}],{duration:420,easing:'cubic-bezier(.19,1,.22,1)'});
  });
});

const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');

// A local, silent product demonstration. Never opens a microphone or calls AI.
const launch = document.querySelector('.launch');
const story = initLandingStory(launch, reducedMotion);
const chapters = initLandingChapters(launch, reducedMotion);
launch?.addEventListener('animationend', event => {
  if (event.animationName === 'launch-thread-in') launch.classList.add('intro-complete');
});
const voicePreview = document.querySelector('[data-voice-preview]');
const motionToggle = document.querySelector('[data-motion-toggle]');
const voiceExamples = {
  unwind: { user: '“It’s been a bit of a day.”', reply: 'Then we can take it slowly. You don’t have to put it all into words at once.' },
  idea: { user: '“I have an idea. Where do I start?”', reply: 'Let’s find the part that matters most. What’s one small version you could try?' },
  focus: { user: '“There’s so much on my list.”', reply: 'One thing at a time. Pick a small next step, and give yourself room to begin.' },
};
const voicePhases = ['listen', 'think', 'reply'];
let voiceExample = 'unwind';
let voicePhase = 0;
let voiceVisible = false;
let motionPaused = false; // The user's pause choice is independent of the OS preference.
let voiceTimer;
const voiceAnimations = [];
function renderVoicePhase(animate = true) {
  if (!voicePreview) return;
  const phase = voicePhases[voicePhase];
  voicePreview.dataset.voicePhase = phase;
  voicePreview.querySelector('[data-voice-status]').textContent = ['Room for your thoughts', 'A moment to think', 'A thoughtful response'][voicePhase];
  voicePreview.querySelector('[data-voice-speaker]').textContent = voicePhase === 2 ? 'EMORA' : 'YOU';
  const line = voicePreview.querySelector('[data-voice-line]');
  line.textContent = voiceExamples[voiceExample][voicePhase === 2 ? 'reply' : 'user'];
  voicePreview.querySelectorAll('.launch-voice-steps>span').forEach((step, index) => step.classList.toggle('is-current', index === voicePhase));
  voiceAnimations.splice(0).forEach(animation => animation.cancel());
  if (animate && !motionPaused && !reducedMotion.matches) {
    voiceAnimations.push(line.animate([{opacity:.15,transform:'translateX(22px)'},{opacity:1,transform:'none'}], {duration:550,easing:'cubic-bezier(.19,1,.22,1)'}));
  }
}
function scheduleVoicePhase() {
  clearTimeout(voiceTimer);
  if (motionPaused || reducedMotion.matches || document.hidden || !voiceVisible) return;
  voiceTimer = setTimeout(() => {
    voicePhase = (voicePhase + 1) % voicePhases.length;
    renderVoicePhase();
    scheduleVoicePhase();
  }, [3200, 1600, 5200][voicePhase]);
}
function syncLandingMotion() {
  const paused = motionPaused || reducedMotion.matches;
  if (launch) {
    launch.dataset.motion = paused ? 'paused' : 'running';
    launch.dataset.pageHidden = String(document.hidden);
  }
  if (motionToggle) {
    motionToggle.hidden = false;
    motionToggle.disabled = reducedMotion.matches;
    motionToggle.setAttribute('aria-pressed', String(motionPaused || reducedMotion.matches));
    motionToggle.setAttribute('aria-label', reducedMotion.matches ? 'Animations off: reduced motion preference' : motionPaused ? 'Resume animations' : 'Pause animations');
    motionToggle.querySelector('span').textContent = motionPaused || reducedMotion.matches ? '▷' : 'Ⅱ';
  }
  if (paused) {
    voiceAnimations.splice(0).forEach(animation => animation.cancel());
    launch?.getAnimations({subtree:true}).forEach(animation => animation.cancel());
  }
  story.refresh();
  chapters.refresh();
  scheduleVoicePhase();
}
motionToggle?.addEventListener('click', () => { motionPaused = !motionPaused; syncLandingMotion(); });
reducedMotion.addEventListener('change', syncLandingMotion);
document.addEventListener('visibilitychange', syncLandingMotion);
document.querySelectorAll('[data-voice-example]').forEach(button => {
  button.addEventListener('click', () => {
    voiceExample = button.dataset.voiceExample;
    // A deliberate selection shows the answer immediately, even without motion.
    voicePhase = 2;
    document.querySelectorAll('[data-voice-example]').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
    renderVoicePhase(); scheduleVoicePhase();
  });
});
if ('IntersectionObserver' in window) {
  const motionObserver = new IntersectionObserver(entries => {
    entries.forEach(entry => {
      entry.target.classList.toggle('is-in-view', entry.isIntersecting);
      if (entry.target === voicePreview) { voiceVisible = entry.isIntersecting; scheduleVoicePhase(); }
    });
  }, {threshold:.12});
  document.querySelectorAll('.launch-scene, .launch-room, .launch-benchmark-study').forEach(element => motionObserver.observe(element));
} else {
  voiceVisible = true;
  document.querySelectorAll('.launch-scene, .launch-room').forEach(element => element.classList.add('is-in-view'));
}
window.addEventListener('pagehide', () => clearTimeout(voiceTimer));
window.addEventListener('pageshow', syncLandingMotion);
syncLandingMotion();
