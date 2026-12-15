import assert from "node:assert/strict";
import test from "node:test";
import { applyPackedAlpha } from "../src/lib/packedAlpha";

test("applies the mask in the right half to the matching RGB pixels in each row", () => {
  const pixels = new Uint8ClampedArray([
    255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 0, 255, 127, 127, 127, 255,
    0, 0, 255, 255, 255, 0, 255, 255, 255, 255, 255, 255, 64, 64, 64, 255,
  ]);
  applyPackedAlpha(pixels, 2, 2);
  assert.deepEqual(Array.from(pixels), [
    255, 0, 0, 0, 0, 255, 0, 127, 0, 0, 0, 255, 127, 127, 127, 255,
    0, 0, 255, 255, 255, 0, 255, 64, 255, 255, 255, 255, 64, 64, 64, 255,
  ]);
});

test("copies the mask sample without changing RGB at partial opacity", () => {
  const pixels = new Uint8ClampedArray([
    80, 50, 20, 255, 180, 120, 60, 255, 128, 127, 126, 255, 255, 255, 255, 255,
  ]);
  applyPackedAlpha(pixels, 2, 1);
  assert.deepEqual(Array.from(pixels.subarray(0, 8)), [80, 50, 20, 128, 180, 120, 60, 255]);
});
