const WORDS_PER_MINUTE = 200;

/** Minutes needed to read the text, rounded up and never less than 1. */
export function readingTime(text: string): number {
  const words = text.split(/\s+/).filter(Boolean).length;
  return Math.max(1, Math.ceil(words / WORDS_PER_MINUTE));
}
