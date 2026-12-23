import { describe, expect, it } from 'vitest';
import { readingTime } from './reading-time';

const words = (count: number, separator = ' ') => Array(count).fill('word').join(separator);

describe('readingTime', () => {
  it('is 1 minute for an empty text', () => {
    expect(readingTime('')).toBe(1);
  });

  it('is 1 minute for 200 words', () => {
    expect(readingTime(words(200))).toBe(1);
  });

  it('rounds 201 words up to 2 minutes', () => {
    expect(readingTime(words(201))).toBe(2);
  });

  it('ignores extra spaces and line breaks', () => {
    expect(readingTime(`\n  ${words(200, '  \n\n\t ')}  \r\n`)).toBe(1);
  });
});
