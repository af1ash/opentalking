/** Store the right-hand mask as alpha on the RGB pixels in the left half. */
export function applyPackedAlpha(pixels: Uint8ClampedArray, width: number, height: number, premultiplied = false) {
  const halfStride = width * 4;
  for (let row = 0; row < height; row++) {
    const left = row * halfStride * 2;
    const right = left + halfStride;
    for (let x = 0; x < halfStride; x += 4) {
      const mask = right + x;
      const alpha = (pixels[mask] * 54 + pixels[mask + 1] * 183 + pixels[mask + 2] * 19) / 256;
      const color = left + x;
      if (premultiplied && alpha > 0 && alpha < 255) {
        // Canvas expects straight RGB. Limit amplification near fully transparent pixels.
        const gain = 255 / Math.max(alpha, 16);
        pixels[color] *= gain;
        pixels[color + 1] *= gain;
        pixels[color + 2] *= gain;
      }
      pixels[color + 3] = alpha;
    }
  }
}
