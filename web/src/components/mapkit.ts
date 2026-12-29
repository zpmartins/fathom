// What the map pictures share: points, lines and seeded noise.

export type Pt = { x: number; y: number };

// -- seeded noise ----------------------------------------------------------------

export function seedOf(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return h >>> 0;
}

export function rng(seed: number): () => number {
  let a = seed;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// A wiggly 1-D function: a few sines with random phases.
export function wiggle(rand: () => number, scale = 1) {
  const waves = [
    [0.019, 11],
    [0.043, 6],
    [0.097, 3],
    [0.21, 1.4],
  ].map(([f, a]) => ({ f, a: a * scale, p: rand() * Math.PI * 2 }));
  return (t: number) => waves.reduce((s, w) => s + w.a * Math.sin(t * w.f + w.p), 0);
}

export const line = (pts: Pt[]) => pts.map((p, i) => `${i ? "L" : "M"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join("");
