/** Copy the grayscale mask into alpha while preserving the left-hand RGB channels. */
export function applyPackedAlpha(pixels: Uint8ClampedArray, width: number, height: number) {
  const halfStride = width * 4;
  for (let row = 0; row < height; row++) {
    const left = row * halfStride * 2;
    const right = left + halfStride;
    for (let x = 0; x < halfStride; x += 4) {
      pixels[left + x + 3] = pixels[right + x];
    }
  }
}
