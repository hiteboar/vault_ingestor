import React, { useMemo } from 'react';
import { View } from 'react-native';

const GF_EXP = new Array(512);
const GF_LOG = new Array(256);
GF_LOG[0] = -1;

(function initGF() {
  let x = 1;
  for (let i = 0; i < 255; i++) {
    GF_EXP[i] = x;
    GF_LOG[x] = i;
    x <<= 1;
    if (x & 0x100) x ^= 0x11d;
  }
  for (let i = 255; i < 512; i++) {
    GF_EXP[i] = GF_EXP[i - 255];
  }
})();

function gfMul(a, b) {
  if (a === 0 || b === 0) return 0;
  return GF_EXP[GF_LOG[a] + GF_LOG[b]];
}

function rsPolyMul(p, q) {
  const res = new Array(p.length + q.length - 1).fill(0);
  for (let i = 0; i < p.length; i++) {
    for (let j = 0; j < q.length; j++) {
      res[i + j] ^= gfMul(p[i], q[j]);
    }
  }
  return res;
}

function rsGeneratorPoly(ecCount) {
  let gen = [1];
  for (let i = 0; i < ecCount; i++) {
    gen = rsPolyMul(gen, [1, GF_EXP[i]]);
  }
  return gen;
}

function reedSolomon(dataBytes, ecCount) {
  const gen = rsGeneratorPoly(ecCount);
  const res = new Array(dataBytes.length + ecCount).fill(0);
  for (let i = 0; i < dataBytes.length; i++) {
    res[i] = dataBytes[i];
  }
  for (let i = 0; i < dataBytes.length; i++) {
    const coef = res[i];
    if (coef !== 0) {
      for (let j = 1; j < gen.length; j++) {
        res[i + j] ^= gfMul(gen[j], coef);
      }
    }
  }
  return res.slice(dataBytes.length);
}

const QR_LEVEL_M = {
  1: [10, [[1, 16]]],
  2: [16, [[1, 28]]],
  3: [26, [[1, 44]]],
  4: [18, [[2, 32]]],
  5: [24, [[2, 43]]],
  6: [16, [[4, 27]]],
  7: [18, [[4, 31]]],
  8: [22, [[2, 38], [2, 39]]],
  9: [22, [[3, 36], [2, 37]]],
  10: [26, [[4, 43], [1, 44]]]
};

function toUtf8Bytes(texto) {
  const str = String(texto);
  if (typeof TextEncoder !== 'undefined') {
    return Array.from(new TextEncoder().encode(str));
  }
  const bytes = [];
  for (let i = 0; i < str.length; i++) {
    let code = str.charCodeAt(i);
    if (code < 0x80) {
      bytes.push(code);
    } else if (code < 0x800) {
      bytes.push(0xc0 | (code >> 6));
      bytes.push(0x80 | (code & 0x3f));
    } else if (code >= 0xd800 && code <= 0xdbff && i + 1 < str.length) {
      const next = str.charCodeAt(i + 1);
      if (next >= 0xdc00 && next <= 0xdfff) {
        code = 0x10000 + (((code - 0xd800) << 10) | (next - 0xdc00));
        i++;
        bytes.push(0xf0 | (code >> 18));
        bytes.push(0x80 | ((code >> 12) & 0x3f));
        bytes.push(0x80 | ((code >> 6) & 0x3f));
        bytes.push(0x80 | (code & 0x3f));
      } else {
        bytes.push(0xe0 | (code >> 12));
        bytes.push(0x80 | ((code >> 6) & 0x3f));
        bytes.push(0x80 | (code & 0x3f));
      }
    } else {
      bytes.push(0xe0 | (code >> 12));
      bytes.push(0x80 | ((code >> 6) & 0x3f));
      bytes.push(0x80 | (code & 0x3f));
    }
  }
  return bytes;
}

function pushBits(bits, value, length) {
  for (let i = length - 1; i >= 0; i--) {
    bits.push((value >> i) & 1);
  }
}

function encodeData(texto) {
  const bytes = toUtf8Bytes(texto);
  let version = 0;
  let totalDataBytes = 0;

  for (let v = 1; v <= 10; v++) {
    const groups = QR_LEVEL_M[v][1];
    let capacity = 0;
    for (let g = 0; g < groups.length; g++) {
      capacity += groups[g][0] * groups[g][1];
    }
    const lenBits = v <= 9 ? 8 : 16;
    const requiredBits = 4 + lenBits + bytes.length * 8;
    if (requiredBits <= capacity * 8) {
      version = v;
      totalDataBytes = capacity;
      break;
    }
  }

  if (version === 0) {
    throw new Error('Texto demasiado largo para QR nivel M (v1-10)');
  }

  const lenBits = version <= 9 ? 8 : 16;
  const totalBits = totalDataBytes * 8;
  const bits = [];

  pushBits(bits, 0b0100, 4);
  pushBits(bits, bytes.length, lenBits);
  for (let i = 0; i < bytes.length; i++) {
    pushBits(bits, bytes[i], 8);
  }

  const terminatorLen = Math.min(4, totalBits - bits.length);
  pushBits(bits, 0, terminatorLen);

  while (bits.length % 8 !== 0) {
    bits.push(0);
  }

  const dataCodewords = [];
  for (let i = 0; i < bits.length; i += 8) {
    let byte = 0;
    for (let j = 0; j < 8; j++) {
      byte = (byte << 1) | bits[i + j];
    }
    dataCodewords.push(byte);
  }

  const padBytes = [0xec, 0x11];
  let padIdx = 0;
  while (dataCodewords.length < totalDataBytes) {
    dataCodewords.push(padBytes[padIdx & 1]);
    padIdx++;
  }

  const [ecPerBlock, groups] = QR_LEVEL_M[version];
  const dataBlocks = [];
  const ecBlocks = [];
  let offset = 0;
  let maxDataLen = 0;

  for (let g = 0; g < groups.length; g++) {
    const [blockCount, blockSize] = groups[g];
    if (blockSize > maxDataLen) maxDataLen = blockSize;
    for (let b = 0; b < blockCount; b++) {
      const block = dataCodewords.slice(offset, offset + blockSize);
      offset += blockSize;
      dataBlocks.push(block);
      ecBlocks.push(reedSolomon(block, ecPerBlock));
    }
  }

  const codewords = [];
  for (let i = 0; i < maxDataLen; i++) {
    for (let b = 0; b < dataBlocks.length; b++) {
      if (i < dataBlocks[b].length) {
        codewords.push(dataBlocks[b][i]);
      }
    }
  }
  for (let i = 0; i < ecPerBlock; i++) {
    for (let b = 0; b < ecBlocks.length; b++) {
      codewords.push(ecBlocks[b][i]);
    }
  }

  return { version, codewords };
}

const ALIGNMENT_CENTERS = {
  1: [],
  2: [6, 18],
  3: [6, 22],
  4: [6, 26],
  5: [6, 30],
  6: [6, 34],
  7: [6, 22, 38],
  8: [6, 24, 42],
  9: [6, 26, 46],
  10: [6, 28, 50],
};

function computeVersionBits(version) {
  let rem = version << 12;
  for (let i = 17; i >= 12; i--) {
    if ((rem >>> i) & 1) {
      rem ^= 0x1f25 << (i - 12);
    }
  }
  return (version << 12) | rem;
}

function computeFormatBits(mask) {
  const data = (0 << 3) | mask;
  let rem = data << 10;
  for (let i = 14; i >= 10; i--) {
    if ((rem >>> i) & 1) {
      rem ^= 0x537 << (i - 10);
    }
  }
  return ((data << 10) | rem) ^ 0x5412;
}

function applyMaskPattern(mask, r, c) {
  switch (mask) {
    case 0:
      return (r + c) % 2 === 0;
    case 1:
      return r % 2 === 0;
    case 2:
      return c % 3 === 0;
    case 3:
      return (r + c) % 3 === 0;
    case 4:
      return (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0;
    case 5:
      return ((r * c) % 2) + ((r * c) % 3) === 0;
    case 6:
      return (((r * c) % 2) + ((r * c) % 3)) % 2 === 0;
    case 7:
      return (((r + c) % 2) + ((r * c) % 3)) % 2 === 0;
    default:
      return false;
  }
}

function writeFormatInfo(modules, isFunction, mask, n) {
  const bits = computeFormatBits(mask);
  const set = (r, c, dark) => {
    modules[r][c] = dark;
    isFunction[r][c] = true;
  };

  for (let i = 0; i <= 5; i++) {
    set(i, 8, ((bits >>> i) & 1) !== 0);
  }
  set(7, 8, ((bits >>> 6) & 1) !== 0);
  set(8, 8, ((bits >>> 7) & 1) !== 0);
  set(8, 7, ((bits >>> 8) & 1) !== 0);
  for (let i = 9; i < 15; i++) {
    set(8, 14 - i, ((bits >>> i) & 1) !== 0);
  }

  for (let i = 0; i < 8; i++) {
    set(8, n - 1 - i, ((bits >>> i) & 1) !== 0);
  }
  for (let i = 8; i < 15; i++) {
    set(n - 15 + i, 8, ((bits >>> i) & 1) !== 0);
  }
}

function calculatePenalty(modules) {
  const n = modules.length;
  let penalty = 0;

  const hasFinderPattern = (line, start) => {
    const a =
      line[start] &&
      !line[start + 1] &&
      line[start + 2] &&
      line[start + 3] &&
      line[start + 4] &&
      !line[start + 5] &&
      line[start + 6] &&
      !line[start + 7] &&
      !line[start + 8] &&
      !line[start + 9] &&
      !line[start + 10];
    const b =
      !line[start] &&
      !line[start + 1] &&
      !line[start + 2] &&
      !line[start + 3] &&
      line[start + 4] &&
      !line[start + 5] &&
      line[start + 6] &&
      line[start + 7] &&
      line[start + 8] &&
      !line[start + 9] &&
      line[start + 10];
    return a || b;
  };

  for (let r = 0; r < n; r++) {
    let runColor = modules[r][0];
    let runLen = 1;
    for (let c = 1; c < n; c++) {
      if (modules[r][c] === runColor) {
        runLen++;
      } else {
        if (runLen >= 5) penalty += 3 + (runLen - 5);
        runColor = modules[r][c];
        runLen = 1;
      }
    }
    if (runLen >= 5) penalty += 3 + (runLen - 5);

    for (let c = 0; c <= n - 11; c++) {
      if (hasFinderPattern(modules[r], c)) penalty += 40;
    }
  }

  for (let c = 0; c < n; c++) {
    let runColor = modules[0][c];
    let runLen = 1;
    const col = new Array(n);
    col[0] = modules[0][c];
    for (let r = 1; r < n; r++) {
      col[r] = modules[r][c];
      if (col[r] === runColor) {
        runLen++;
      } else {
        if (runLen >= 5) penalty += 3 + (runLen - 5);
        runColor = col[r];
        runLen = 1;
      }
    }
    if (runLen >= 5) penalty += 3 + (runLen - 5);

    for (let r = 0; r <= n - 11; r++) {
      if (hasFinderPattern(col, r)) penalty += 40;
    }
  }

  let darkCount = 0;
  for (let r = 0; r < n; r++) {
    for (let c = 0; c < n; c++) {
      if (modules[r][c]) darkCount++;
      if (r < n - 1 && c < n - 1) {
        const val = modules[r][c];
        if (
          val === modules[r][c + 1] &&
          val === modules[r + 1][c] &&
          val === modules[r + 1][c + 1]
        ) {
          penalty += 3;
        }
      }
    }
  }

  const total = n * n;
  const k = Math.floor(Math.abs(darkCount * 20 - total * 10) / total);
  penalty += k * 10;

  return penalty;
}

export function qrMatrix(texto) {
  const { version, codewords } = encodeData(texto);
  const n = 17 + 4 * version;
  const modules = Array.from({ length: n }, () => Array(n).fill(false));
  const isFunction = Array.from({ length: n }, () => Array(n).fill(false));

  const setFunc = (r, c, dark) => {
    if (r < 0 || r >= n || c < 0 || c >= n) return;
    modules[r][c] = Boolean(dark);
    isFunction[r][c] = true;
  };

  const drawFinder = (r0, c0) => {
    for (let dr = -4; dr <= 4; dr++) {
      for (let dc = -4; dc <= 4; dc++) {
        const dist = Math.max(Math.abs(dr), Math.abs(dc));
        setFunc(r0 + 3 + dr, c0 + 3 + dc, dist !== 2 && dist !== 4);
      }
    }
  };

  drawFinder(0, 0);
  drawFinder(0, n - 7);
  drawFinder(n - 7, 0);

  for (let i = 8; i < n - 8; i++) {
    setFunc(6, i, i % 2 === 0);
    setFunc(i, 6, i % 2 === 0);
  }

  const centers = ALIGNMENT_CENTERS[version] || [];
  const lastIdx = centers.length - 1;
  for (let rIdx = 0; rIdx < centers.length; rIdx++) {
    for (let cIdx = 0; cIdx < centers.length; cIdx++) {
      if (
        (rIdx === 0 && cIdx === 0) ||
        (rIdx === 0 && cIdx === lastIdx) ||
        (rIdx === lastIdx && cIdx === 0)
      ) {
        continue;
      }
      const cy = centers[rIdx];
      const cx = centers[cIdx];
      for (let dr = -2; dr <= 2; dr++) {
        for (let dc = -2; dc <= 2; dc++) {
          const dist = Math.max(Math.abs(dr), Math.abs(dc));
          setFunc(cy + dr, cx + dc, dist !== 1);
        }
      }
    }
  }

  setFunc(4 * version + 9, 8, true);

  writeFormatInfo(modules, isFunction, 0, n);

  if (version >= 7) {
    const versionBits = computeVersionBits(version);
    for (let i = 0; i < 18; i++) {
      const dark = ((versionBits >>> i) & 1) !== 0;
      const a = n - 11 + (i % 3);
      const b = Math.floor(i / 3);
      setFunc(a, b, dark);
      setFunc(b, a, dark);
    }
  }

  const bits = [];
  for (let i = 0; i < codewords.length; i++) {
    const byte = codewords[i];
    for (let b = 7; b >= 0; b--) {
      bits.push(((byte >>> b) & 1) !== 0);
    }
  }
  const remainderBits = version >= 2 && version <= 6 ? 7 : 0;
  for (let i = 0; i < remainderBits; i++) {
    bits.push(false);
  }

  let bitIdx = 0;
  let upward = true;
  for (let right = n - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5;
    for (let vert = 0; vert < n; vert++) {
      const r = upward ? n - 1 - vert : vert;
      for (let j = 0; j < 2; j++) {
        const c = right - j;
        if (!isFunction[r][c]) {
          modules[r][c] = bitIdx < bits.length ? bits[bitIdx] : false;
          bitIdx++;
        }
      }
    }
    upward = !upward;
  }

  let bestMask = 0;
  let bestPenalty = Infinity;
  let bestMatrix = null;

  for (let mask = 0; mask < 8; mask++) {
    const candidate = modules.map((row, r) =>
      row.map((val, c) =>
        isFunction[r][c] ? val : val !== applyMaskPattern(mask, r, c)
      )
    );
    const dummyFunc = isFunction.map((row) => row.slice());
    writeFormatInfo(candidate, dummyFunc, mask, n);
    const penalty = calculatePenalty(candidate);
    if (penalty < bestPenalty) {
      bestPenalty = penalty;
      bestMask = mask;
      bestMatrix = candidate;
    }
  }

  return bestMatrix;
}

export function QrCode({ value, size = 180 }) {
  const matrix = useMemo(() => {
    if (!value) return null;
    try {
      return qrMatrix(value);
    } catch {
      return null;
    }
  }, [value]);

  if (!value || !matrix) return null;

  const quietZone = 4;
  const totalModules = matrix.length + quietZone * 2;
  const moduleSize = size / totalModules;

  return (
    <View
      style={{
        width: size,
        height: size,
        backgroundColor: '#FFFFFF',
        padding: quietZone * moduleSize,
      }}
    >
      {matrix.map((row, rIdx) => (
        <View key={rIdx} style={{ flexDirection: 'row', height: moduleSize }}>
          {row.map((dark, cIdx) => (
            <View
              key={cIdx}
              style={{
                width: moduleSize,
                height: moduleSize,
                backgroundColor: dark ? '#000000' : '#FFFFFF',
              }}
            />
          ))}
        </View>
      ))}
    </View>
  );
}
