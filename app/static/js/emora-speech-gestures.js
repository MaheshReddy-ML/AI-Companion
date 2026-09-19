// Plan communicative acts from the spoken response. Never animate code/URLs or
// quoted examples as if the companion were performing them. No emotion is
// inferred solely from punctuation or a word such as "happy" in a sad story.
const RULES = [
  ['concern', /\b(?:i(?:'m| am) sorry|sorry to hear|that sounds (?:painful|hard|tough)|must be (?:painful|hard)|i(?:'m| am) here for you|take your time)\b/, 10],
  ['greeting', /^(?:hi|hello|hey|good morning|good afternoon|good evening)\b/, 8],
  ['goodbye', /\b(?:goodbye|see you (?:soon|later)|good night|bye for now|take care)\b/, 8],
  ['applause', /\b(?:congratulations|well done|you (?:did|nailed) it|great work|round of applause|let(?:'s| us) clap)\b/, 9],
  ['celebration', /\b(?:hooray|yay|we did it|i(?:'m| am) (?:so )?excited|that(?:'s| is) wonderful news)\b/, 8],
  ['laugh', /\b(?:haha|hahaha|hehe|that(?:'s| is) hilarious|you made me laugh)\b/, 7],
  ['shrug', /\b(?:i don(?:'t|’t) know|who knows|hard to say|it depends|there(?:'s| is) no single answer)\b/, 6],
  ['thinking', /\b(?:not sure|uncertain|let me think|might be|could be|let me consider|let me work (?:it|this) out)\b/, 6],
  ['firm', /^(?:please stop|that(?:'s| is) not okay|i need you to stop)\b/, 8],
  ['disbelief', /^(?:i (?:find that hard to believe|can(?:not|'t) believe (?:it|that))|that (?:doesn't|does not) add up)\b/, 7],
  ['disagreeing', /^(?:no\b|not quite\b|i disagree\b|that isn't\b|that is not\b)/, 7],
  ['acknowledgment', /^(?:yes\b|exactly\b|that's right\b|absolutely\b|i agree\b|understood\b|got it\b|thank you\b)/, 6],
  ['stretch', /\b(?:let(?:'s| us) (?:take a )?stretch|stretch (?:your|our) arms|i(?:'ll| will) stretch)\b/, 8],
  ['tired', /\b(?:i(?:'m| am) (?:feeling )?sleepy|i need a (?:little )?rest)\b/, 7],
  ['relax', /\b(?:let(?:'s| us) (?:relax|take a breath|slow down)|breathe (?:in|out|slowly))\b/, 6],
  ['raise_hand', /\b(?:raise (?:your|my|a) hand|i have a question|may i ask)\b/, 7],
  ['pointing', /\b(?:click|select|tap) (?:the|this|that)|\b(?:point out|over here)\b/, 6],
  ['explanation', /\b(?:because|for example|which means|the reason|first(?: step)?|second|finally|in other words|here(?:'s| is) how|let me explain)\b/, 4],
];
const NEGATED_ACTION = /\b(?:don['’]t|do not|never|stop|avoid|shouldn['’]t)\s+(?:\w+\s+){0,2}(?:clap|wave|laugh|celebrate|stretch|point|raise)\b/;
const NEGATED_PRAISE = /\b(?:not|never|isn['’]t|wasn['’]t)\b/;
const wordsOf = text => text.match(/[\p{L}\p{N}]+(?:['’][\p{L}]+)?/gu) || [];

export function speechGestureCues(text) {
  const timingText = String(text || '').replace(/```[\s\S]*?```|`[^`]*`|https?:\/\/\S+/g, value => ' '.repeat(value.length));
  // Quotes still take time to speak, even though they must not trigger actions.
  const spoken = timingText.replace(/["“][^"”]*["”]|‘[^’]*’|(?<!\w)'[^'\n]+'(?!\w)/g, value => ' '.repeat(value.length));
  const segments = spoken.matchAll(/[^.!?;\n]+[.!?;\n]*/g);
  const totalWords = Math.max(1, wordsOf(timingText).length);
  const cues = [];
  for (const segment of segments) {
    const sentence = segment[0];
    const words = wordsOf(sentence);
    const value = sentence.trim().toLowerCase().replace(/’/g, "'");
    const leading = sentence.length - sentence.trimStart().length;
    const wordsBefore = wordsOf(timingText.slice(0, segment.index)).length;
    const reported = /\b(?:he|she|they|you|someone|the (?:user|character))\s+(?:said|says|wrote|asked|shouted)|\b(?:the (?:word|phrase)|for example|such as)\b/.test(value);
    const hypothetical = /^(?:if|suppose|imagine|when someone)\b/.test(value);
    let chosen = null;
    if (!NEGATED_ACTION.test(value)) {
      for (const [gesture, pattern, priority] of RULES) {
        const match = pattern.exec(value);
        if (!match || (['applause','celebration','laugh'].includes(gesture) && NEGATED_PRAISE.test(value))) continue;
        if ((reported || hypothetical) && gesture !== 'explanation') continue;
        if (!chosen || priority > chosen.priority) chosen = {gesture, priority, offset: wordsOf(timingText.slice(segment.index, segment.index + leading + match.index)).length};
      }
      if (!chosen && words.length >= 10) chosen = {gesture:'open_palm', priority:1, offset:0};
    }
    if (chosen && cues.length < 24) {
      if (chosen.gesture === 'pointing' && /\b(?:left|right|above|below|behind)\b/.test(value)) chosen.gesture = 'open_palm';
      const wordIndex = wordsBefore + chosen.offset;
      const previous = cues.at(-1);
      // Dense sentence fragments should not forcibly replace a gesture every few frames.
      if (!previous || (wordIndex - previous.wordIndex >= 5 && (previous.gesture !== chosen.gesture || wordIndex - previous.wordIndex >= 18))) {
        cues.push({gesture:chosen.gesture, wordIndex, wordFraction:wordIndex / totalWords,
          atMs:wordIndex * 330 + 120, intensity:chosen.priority >= 8 ? 0.65 : 0.45,
          durationMs:['applause','celebration','stretch','laugh'].includes(chosen.gesture) ? 5000 : 3200});
      }
    }
  }
  return cues;
}

// Duration comes from the actual completed PCM segment. Earlier streaming cues
// retain their estimate until this is known; consumed cues are never replayed.
export function speechCueTime(cue, durationMs = 0) {
  return durationMs > 0 ? Math.min(Math.max(80, durationMs - 250), cue.wordFraction * durationMs + 80) : cue.atMs;
}
export function consumedAudioSeconds(ranges, currentTime) {
  return (ranges || []).reduce((sum, range) => sum + Math.max(0, Math.min(currentTime, range.end) - range.start), 0);
}
