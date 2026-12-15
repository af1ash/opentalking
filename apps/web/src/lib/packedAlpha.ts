/** Store the right-hand mask as alpha on the RGB pixels in the left half. */
export function applyPackedAlpha(pixels: Uint8ClampedArray, width: number, height: number) {
  const halfStride = width * 4;
  for (let row = 0; row < height; row++) {
    const left = row * halfStride * 2;
    const right = left + halfStride;
    for (let x = 0; x < halfStride; x += 4) {
      const mask = right + x;
      pixels[left + x + 3] = (pixels[mask] * 54 + pixels[mask + 1] * 183 + pixels[mask + 2] * 19) / 256;
    }
  }
}
