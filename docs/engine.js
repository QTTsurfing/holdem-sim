/**
 * holdem-sim Ultra-Fast Browser Poker & Rational Tilt-Brake Engine
 * Zero dependencies. Bitmask 5-7 card evaluator + range-weighted Monte Carlo +
 * exact outs detector + board danger scanner + toggleable Tilt Brake.
 *
 * Card encoding: integer 0..51
 *   rank = card >> 2  (0='2' .. 12='A')
 *   suit = card & 3   (0='s', 1='h', 2='d', 3='c')
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.HoldemEngine = factory();
  }
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  const RANKS = '23456789TJQKA';
  const SUITS = 'shdc';
  const SUIT_SYMBOLS = ['♠', '♥', '♦', '♣'];
  const CATEGORY_NAMES = ['高牌', '一对', '两对', '三条', '顺子', '同花', '葫芦', '四条', '同花顺'];

  // ---------------------------------------------------------------------------
  // Precomputed 13-bit rank mask lookup tables (size 8192, built in < 0.5ms)
  // ---------------------------------------------------------------------------
  const STRAIGHT_HIGH = new Uint8Array(8192);
  const TOP1 = new Uint8Array(8192);
  const TOP2_PACKED = new Uint32Array(8192);
  const TOP3_PACKED = new Uint32Array(8192);
  const TOP5_PACKED = new Uint32Array(8192);

  (function buildTables() {
    for (let mask = 0; mask < 8192; mask++) {
      // Straight high: store 4..13 (5-high wheel = 4, A-high broadway = 13), else 0
      let sh = 0;
      for (let hi = 12; hi >= 4; hi--) {
        const pat = 0x1f << (hi - 4);
        if ((mask & pat) === pat) {
          sh = hi + 1; // 5..13
          break;
        }
      }
      if (!sh && (mask & 0x100f) === 0x100f) {
        sh = 4; // Wheel A-2-3-4-5
      }
      STRAIGHT_HIGH[mask] = sh;

      // Top 1, 2, 3, 5 rank bits (each stored as rank+1 in 1..13)
      let c = 0;
      let t1 = 0, t2 = 0, t3 = 0, t5 = 0;
      for (let r = 12; r >= 0; r--) {
        if ((mask & (1 << r)) !== 0) {
          const v = r + 1;
          c++;
          if (c === 1) t1 = v;
          if (c <= 2) t2 = (t2 << 4) | v;
          if (c <= 3) t3 = (t3 << 4) | v;
          if (c <= 5) t5 = (t5 << 4) | v;
          if (c === 5) break;
        }
      }
      TOP1[mask] = t1;
      // Align kickers into fixed bit positions
      if (c === 1) { t2 <<= 4; t3 <<= 8; }
      else if (c === 2) { t3 <<= 4; }
      TOP2_PACKED[mask] = t2 << 8;  // bits 15..8
      TOP3_PACKED[mask] = t3 << 4;  // bits 15..4
      TOP5_PACKED[mask] = t5;       // bits 19..0
    }
  })();

  // ---------------------------------------------------------------------------
  // Canonical 169 starting hand rankings (identical to holdem/equity.py)
  // ---------------------------------------------------------------------------
  const HAND_RANKING_169 = [
    'AA', 'KK', 'QQ', 'JJ', 'AKs', 'TT', 'AQs', 'KQs', 'AJs', 'AKo',
    'KJs', 'ATs', 'QJs', '99', 'KTs', 'QTs', 'JTs', 'AQo', 'A9s', 'KQo',
    '88', 'A8s', 'K9s', 'T9s', 'AJo', 'Q9s', 'J9s', 'A5s', 'A7s', '77',
    'KJo', 'A4s', 'A6s', 'A3s', 'QJo', '98s', 'K8s', 'A2s', 'T8s', 'ATo',
    '66', 'K7s', 'Q8s', 'J8s', '87s', 'KTo', 'K6s', 'QTo', '97s', 'K5s',
    '55', 'JTo', '76s', 'K4s', 'Q7s', '86s', 'T7s', 'K3s', 'A9o', 'K2s',
    '65s', 'Q6s', 'J7s', '44', '96s', '75s', 'Q5s', '54s', 'A8o', 'K9o',
    '85s', 'Q4s', '64s', '33', 'T9o', 'Q3s', 'J6s', 'T6s', 'A7o', 'Q9o',
    '53s', '74s', 'Q2s', '22', 'A5o', 'J9o', 'J5s', 'A6o', '95s', '63s',
    'A4o', 'J4s', '43s', '84s', 'T5s', 'A3o', 'J3s', 'K8o', '52s', '98o',
    'T4s', 'A2o', 'J2s', '73s', 'T8o', 'K7o', 'T3s', '42s', '87o', '94s',
    'Q8o', '62s', 'T2s', 'K6o', 'J8o', '93s', '83s', '32s', 'K5o', '97o',
    '92s', '72s', '82s', '76o', 'K4o', 'Q7o', '86o', 'K3o', 'T7o', '65o',
    'K2o', 'Q6o', 'J7o', '75o', '54o', '96o', 'Q5o', '85o', 'Q4o', '64o',
    'J6o', 'Q3o', 'T6o', '53o', '74o', 'Q2o', 'J5o', '95o', '63o', 'J4o',
    '43o', '84o', 'T5o', 'J3o', '52o', 'T4o', 'J2o', '73o', 'T3o', '42o',
    '94o', '62o', 'T2o', '93o', '83o', '32o', '92o', '82o', '72o',
  ];

  const HAND_PERCENTILE = Object.create(null);
  (function buildPercentiles() {
    let total = 0;
    for (let i = 0; i < HAND_RANKING_169.length; i++) {
      const code = HAND_RANKING_169[i];
      const combos = code.length === 2 ? 6 : (code[2] === 's' ? 4 : 12);
      total += combos;
      HAND_PERCENTILE[code] = total / 1326.0;
    }
  })();

  // Precomputed 52x52 pair percentile table for O(1) range lookup
  const PAIR_PCT = new Float32Array(52 * 52);
  (function buildPairPct() {
    for (let c1 = 0; c1 < 52; c1++) {
      for (let c2 = 0; c2 < 52; c2++) {
        if (c1 === c2) continue;
        const r1 = c1 >> 2, r2 = c2 >> 2;
        const s1 = c1 & 3, s2 = c2 & 3;
        let code;
        if (r1 === r2) {
          code = RANKS[r1] + RANKS[r2];
        } else if (r1 > r2) {
          code = RANKS[r1] + RANKS[r2] + (s1 === s2 ? 's' : 'o');
        } else {
          code = RANKS[r2] + RANKS[r1] + (s1 === s2 ? 's' : 'o');
        }
        PAIR_PCT[c1 * 52 + c2] = HAND_PERCENTILE[code];
      }
    }
  })();

  const OPP_RANGE_CUTOFF = {
    tight: 0.22,
    normal: 0.44,
    loose: 0.72,
    any: 1.0,
  };

  const TRAP_OFFSUIT_HANDS = new Set([
    'A9o', 'A8o', 'A7o', 'A6o', 'A5o', 'A4o', 'A3o', 'A2o',
    'K9o', 'K8o', 'K7o', 'K6o', 'K5o', 'K4o', 'K3o', 'K2o',
    'Q9o', 'Q8o', 'Q7o', 'Q6o', 'J9o', 'J8o', 'J7o',
  ]);

  // ---------------------------------------------------------------------------
  // Card helpers
  // ---------------------------------------------------------------------------
  function cardFromStr(str) {
    const r = RANKS.indexOf(str[0]);
    const s = SUITS.indexOf(str[1]);
    if (r < 0 || s < 0) throw new Error('Invalid card: ' + str);
    return (r << 2) | s;
  }

  function cardToStr(c) {
    return RANKS[c >> 2] + SUITS[c & 3];
  }

  function cardDisplay(c) {
    const r = c >> 2;
    const s = c & 3;
    return { rank: r === 8 ? '10' : RANKS[r], suit: SUIT_SYMBOLS[s], suitIdx: s, str: cardToStr(c) };
  }

  function canonicalHand(c1, c2) {
    const r1 = c1 >> 2, r2 = c2 >> 2;
    const s1 = c1 & 3, s2 = c2 & 3;
    if (r1 === r2) return RANKS[r1] + RANKS[r2];
    const hi = r1 > r2 ? r1 : r2;
    const lo = r1 > r2 ? r2 : r1;
    return RANKS[hi] + RANKS[lo] + (s1 === s2 ? 's' : 'o');
  }

  // ---------------------------------------------------------------------------
  // Zero-allocation Bitmask Evaluator for 5, 6, or 7 cards (packed 24-bit score)
  // ---------------------------------------------------------------------------
  function eval5to7(cards, len) {
    let s0 = 0, s1 = 0, s2 = 0, s3 = 0;
    let sc0 = 0, sc1 = 0, sc2 = 0, sc3 = 0;
    let m1 = 0, m2 = 0, m3 = 0, m4 = 0;

    for (let i = 0; i < len; i++) {
      const c = cards[i];
      const bit = 1 << (c >> 2);
      const suit = c & 3;
      if (suit === 0) { s0 |= bit; sc0++; }
      else if (suit === 1) { s1 |= bit; sc1++; }
      else if (suit === 2) { s2 |= bit; sc2++; }
      else { s3 |= bit; sc3++; }

      m4 |= m3 & bit;
      m3 |= m2 & bit;
      m2 |= m1 & bit;
      m1 |= bit;
    }

    const fMask = sc0 >= 5 ? s0 : (sc1 >= 5 ? s1 : (sc2 >= 5 ? s2 : (sc3 >= 5 ? s3 : 0)));
    if (fMask) {
      const sf = STRAIGHT_HIGH[fMask];
      if (sf) return (8 << 20) | sf;
    }

    if (m4) {
      const q = TOP1[m4];
      const k = TOP1[m1 & ~m4];
      return (7 << 20) | (q << 16) | (k << 12);
    }

    if (m3) {
      const t = TOP1[m3];
      const remPairs = m2 & ~(1 << (t - 1));
      if (remPairs) {
        const p = TOP1[remPairs];
        return (6 << 20) | (t << 16) | (p << 12);
      }
    }

    if (fMask) {
      return (5 << 20) | TOP5_PACKED[fMask];
    }

    const st = STRAIGHT_HIGH[m1];
    if (st) {
      return (4 << 20) | st;
    }

    if (m3) {
      const t = TOP1[m3];
      return (3 << 20) | (t << 16) | TOP2_PACKED[m1 & ~m3];
    }

    if (m2) {
      const p1 = TOP1[m2];
      const restPairs = m2 & ~(1 << (p1 - 1));
      if (restPairs) {
        const p2 = TOP1[restPairs];
        const k = TOP1[m1 & ~((1 << (p1 - 1)) | (1 << (p2 - 1)))];
        return (2 << 20) | (p1 << 16) | (p2 << 12) | (k << 8);
      }
      return (1 << 20) | (p1 << 16) | TOP3_PACKED[m1 & ~m2];
    }

    return TOP5_PACKED[m1];
  }

  // Fast 7-card direct evaluator taking 7 integer arguments (zero array write for inner MC loop)
  function eval7(c0, c1, c2, c3, c4, c5, c6) {
    let s0 = 0, s1 = 0, s2 = 0, s3 = 0;
    let sc0 = 0, sc1 = 0, sc2 = 0, sc3 = 0;
    let m1 = 0, m2 = 0, m3 = 0, m4 = 0;
    let b, u;

    b = 1 << (c0 >> 2); u = c0 & 3;
    if (u === 0) { s0 |= b; sc0++; } else if (u === 1) { s1 |= b; sc1++; } else if (u === 2) { s2 |= b; sc2++; } else { s3 |= b; sc3++; }
    m1 = b;

    b = 1 << (c1 >> 2); u = c1 & 3;
    if (u === 0) { s0 |= b; sc0++; } else if (u === 1) { s1 |= b; sc1++; } else if (u === 2) { s2 |= b; sc2++; } else { s3 |= b; sc3++; }
    m2 |= m1 & b; m1 |= b;

    b = 1 << (c2 >> 2); u = c2 & 3;
    if (u === 0) { s0 |= b; sc0++; } else if (u === 1) { s1 |= b; sc1++; } else if (u === 2) { s2 |= b; sc2++; } else { s3 |= b; sc3++; }
    m3 |= m2 & b; m2 |= m1 & b; m1 |= b;

    b = 1 << (c3 >> 2); u = c3 & 3;
    if (u === 0) { s0 |= b; sc0++; } else if (u === 1) { s1 |= b; sc1++; } else if (u === 2) { s2 |= b; sc2++; } else { s3 |= b; sc3++; }
    m4 |= m3 & b; m3 |= m2 & b; m2 |= m1 & b; m1 |= b;

    b = 1 << (c4 >> 2); u = c4 & 3;
    if (u === 0) { s0 |= b; sc0++; } else if (u === 1) { s1 |= b; sc1++; } else if (u === 2) { s2 |= b; sc2++; } else { s3 |= b; sc3++; }
    m4 |= m3 & b; m3 |= m2 & b; m2 |= m1 & b; m1 |= b;

    b = 1 << (c5 >> 2); u = c5 & 3;
    if (u === 0) { s0 |= b; sc0++; } else if (u === 1) { s1 |= b; sc1++; } else if (u === 2) { s2 |= b; sc2++; } else { s3 |= b; sc3++; }
    m4 |= m3 & b; m3 |= m2 & b; m2 |= m1 & b; m1 |= b;

    b = 1 << (c6 >> 2); u = c6 & 3;
    if (u === 0) { s0 |= b; sc0++; } else if (u === 1) { s1 |= b; sc1++; } else if (u === 2) { s2 |= b; sc2++; } else { s3 |= b; sc3++; }
    m4 |= m3 & b; m3 |= m2 & b; m2 |= m1 & b; m1 |= b;

    const fMask = sc0 >= 5 ? s0 : (sc1 >= 5 ? s1 : (sc2 >= 5 ? s2 : (sc3 >= 5 ? s3 : 0)));
    if (fMask) {
      const sf = STRAIGHT_HIGH[fMask];
      if (sf) return (8 << 20) | sf;
    }
    if (m4) {
      const q = TOP1[m4];
      return (7 << 20) | (q << 16) | (TOP1[m1 & ~m4] << 12);
    }
    if (m3) {
      const t = TOP1[m3];
      const remPairs = m2 & ~(1 << (t - 1));
      if (remPairs) return (6 << 20) | (t << 16) | (TOP1[remPairs] << 12);
    }
    if (fMask) return (5 << 20) | TOP5_PACKED[fMask];
    const st = STRAIGHT_HIGH[m1];
    if (st) return (4 << 20) | st;
    if (m3) {
      const t = TOP1[m3];
      return (3 << 20) | (t << 16) | TOP2_PACKED[m1 & ~m3];
    }
    if (m2) {
      const p1 = TOP1[m2];
      const restPairs = m2 & ~(1 << (p1 - 1));
      if (restPairs) {
        const p2 = TOP1[restPairs];
        return (2 << 20) | (p1 << 16) | (p2 << 12) | (TOP1[m1 & ~((1 << (p1 - 1)) | (1 << (p2 - 1)))] << 8);
      }
      return (1 << 20) | (p1 << 16) | TOP3_PACKED[m1 & ~m2];
    }
    return TOP5_PACKED[m1];
  }

  // Fast Mulberry32 PRNG (deterministic if seed provided, super fast)
  function makeRng(seed) {
    let a = (seed >>> 0) || ((Date.now() ^ (Math.random() * 0x100000000)) >>> 0);
    return function () {
      a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function airDropProb(oppRange, betRatio) {
    if (betRatio <= 0 || oppRange === 'any') return 0;
    if (oppRange === 'tight') return betRatio >= 0.67 ? 0.80 : 0.55;
    if (oppRange === 'normal') return betRatio >= 1.0 ? 0.50 : (betRatio >= 0.5 ? 0.30 : 0.15);
    if (oppRange === 'loose') return betRatio >= 1.0 ? 0.15 : 0;
    return 0;
  }

  // Fast check whether opponent hand is pure air (or weak underpair on tight turn/river overbet)
  const _tmpBuf = new Int32Array(7);
  function isWeakForBet(c1, c2, board, bLen, maxBoardRank, tightOverbet) {
    _tmpBuf[0] = c1;
    _tmpBuf[1] = c2;
    for (let i = 0; i < bLen; i++) _tmpBuf[2 + i] = board[i];
    const score = eval5to7(_tmpBuf, bLen + 2);
    const cat = score >> 20;
    if (cat >= 2) return false;

    // Check 4-card flush draw using opponent hole card when bLen < 5
    let hasFD = false;
    if (bLen < 5) {
      let sc0 = 0, sc1 = 0, sc2 = 0, sc3 = 0;
      const hs1 = c1 & 3, hs2 = c2 & 3;
      for (let i = 0; i < bLen + 2; i++) {
        const u = _tmpBuf[i] & 3;
        if (u === 0) sc0++; else if (u === 1) sc1++; else if (u === 2) sc2++; else sc3++;
      }
      if ((sc0 === 4 && (hs1 === 0 || hs2 === 0)) ||
          (sc1 === 4 && (hs1 === 1 || hs2 === 1)) ||
          (sc2 === 4 && (hs1 === 2 || hs2 === 2)) ||
          (sc3 === 4 && (hs1 === 3 || hs2 === 3))) {
        hasFD = true;
      }
    }

    if (cat === 0) return !hasFD;
    if (tightOverbet && cat === 1) {
      const pairRank = ((score >> 16) & 0xf) - 1; // 0..12
      if (pairRank < maxBoardRank && !hasFD) return true;
    }
    return false;
  }

  // ---------------------------------------------------------------------------
  // Ultra-fast Range-Weighted Monte Carlo Equity (< 5ms for 2,400 sims)
  // ---------------------------------------------------------------------------
  function mcEquity(hole, board, nOpponents, opts) {
    opts = opts || {};
    const sims = opts.sims || 2400;
    const oppRange = opts.oppRange || 'any';
    const betRatio = opts.betRatio || 0;
    const rng = opts.seed != null ? makeRng(opts.seed) : makeRng();

    const bLen = board.length;
    const needBoard = 5 - bLen;

    // Build remaining deck
    const used = new Uint8Array(52);
    used[hole[0]] = 1;
    used[hole[1]] = 1;
    let maxBoardRank = -1;
    for (let i = 0; i < bLen; i++) {
      used[board[i]] = 1;
      const r = board[i] >> 2;
      if (r > maxBoardRank) maxBoardRank = r;
    }

    const deck = new Int32Array(52 - 2 - bLen);
    let dLen = 0;
    for (let c = 0; c < 52; c++) {
      if (!used[c]) deck[dLen++] = c;
    }

    const nOpp = Math.max(1, Math.min(nOpponents, (dLen - needBoard) >> 1));
    const cutoff = OPP_RANGE_CUTOFF[oppRange] || 1.0;
    const useRange = cutoff < 0.999;

    // Pre-filter range combos (packed into two Int32Arrays for cache speed)
    let poolA = null, poolB = null, poolLen = 0;
    if (useRange) {
      const maxCombos = (dLen * (dLen - 1)) >> 1;
      poolA = new Int32Array(maxCombos);
      poolB = new Int32Array(maxCombos);
      for (let i = 0; i < dLen; i++) {
        const c1 = deck[i];
        const row = c1 * 52;
        for (let j = i + 1; j < dLen; j++) {
          const c2 = deck[j];
          if (PAIR_PCT[row + c2] <= cutoff) {
            poolA[poolLen] = c1;
            poolB[poolLen] = c2;
            poolLen++;
          }
        }
      }
    }

    const airDrop = bLen >= 3 ? airDropProb(oppRange, betRatio) : 0;
    const tightOverbet = oppRange === 'tight' && betRatio >= 1.2 && bLen >= 4;
    const h0 = hole[0], h1 = hole[1];
    const oppA = new Int32Array(nOpp);
    const oppB = new Int32Array(nOpp);
    const oppScores = new Int32Array(nOpp);
    const iterUsed = new Uint8Array(52);
    const fullB = new Int32Array(5);
    for (let i = 0; i < bLen; i++) fullB[i] = board[i];

    let wins = 0;
    const needDraw = needBoard + 2 * nOpp;

    for (let s = 0; s < sims; s++) {
      if (!useRange || poolLen === 0) {
        // Partial Fisher-Yates on deck for O(needDraw) zero-alloc sampling
        for (let k = 0; k < needDraw; k++) {
          const j = k + ((rng() * (dLen - k)) | 0);
          const tmp = deck[k];
          deck[k] = deck[j];
          deck[j] = tmp;
        }
        for (let k = 0; k < needBoard; k++) fullB[bLen + k] = deck[k];
        for (let k = 0; k < nOpp; k++) {
          oppA[k] = deck[needBoard + 2 * k];
          oppB[k] = deck[needBoard + 2 * k + 1];
        }
      } else {
        // Range-weighted opponent sampling + deck draw for remaining board cards
        let pickedCount = 0;
        for (let o = 0; o < nOpp; o++) {
          const applyCond = o === 0 && airDrop > 0;
          const tries = applyCond ? 16 : 20;
          let found = false;
          for (let t = 0; t < tries; t++) {
            const idx = (rng() * poolLen) | 0;
            const c1 = poolA[idx], c2 = poolB[idx];
            if (!iterUsed[c1] && !iterUsed[c2]) {
              if (applyCond && rng() < airDrop && isWeakForBet(c1, c2, board, bLen, maxBoardRank, tightOverbet)) {
                continue;
              }
              oppA[o] = c1;
              oppB[o] = c2;
              iterUsed[c1] = 1;
              iterUsed[c2] = 1;
              found = true;
              pickedCount += 2;
              break;
            }
          }
          if (!found) {
            // Fallback to two unused deck cards
            let a = -1, b = -1;
            while (a < 0) {
              const cand = deck[(rng() * dLen) | 0];
              if (!iterUsed[cand]) { a = cand; iterUsed[cand] = 1; }
            }
            while (b < 0) {
              const cand = deck[(rng() * dLen) | 0];
              if (!iterUsed[cand]) { b = cand; iterUsed[cand] = 1; }
            }
            oppA[o] = a;
            oppB[o] = b;
            pickedCount += 2;
          }
        }
        // Draw remaining board cards
        for (let k = 0; k < needBoard; k++) {
          let card = -1;
          while (card < 0) {
            const cand = deck[(rng() * dLen) | 0];
            if (!iterUsed[cand]) {
              card = cand;
              iterUsed[cand] = 1;
            }
          }
          fullB[bLen + k] = card;
        }
        // Reset iterUsed (O(picked) instead of clearing all 52!)
        for (let o = 0; o < nOpp; o++) {
          iterUsed[oppA[o]] = 0;
          iterUsed[oppB[o]] = 0;
        }
        for (let k = 0; k < needBoard; k++) {
          iterUsed[fullB[bLen + k]] = 0;
        }
      }

      const b0 = fullB[0], b1 = fullB[1], b2 = fullB[2], b3 = fullB[3], b4 = fullB[4];
      const me = eval7(h0, h1, b0, b1, b2, b3, b4);
      let bestOpp = -1;
      for (let o = 0; o < nOpp; o++) {
        const sc = eval7(oppA[o], oppB[o], b0, b1, b2, b3, b4);
        oppScores[o] = sc;
        if (sc > bestOpp) bestOpp = sc;
      }

      if (me > bestOpp) {
        wins += 1;
      } else if (me === bestOpp) {
        let tied = 1;
        for (let o = 0; o < nOpp; o++) {
          if (oppScores[o] === me) tied++;
        }
        wins += 1 / tied;
      }
    }

    return wins / sims;
  }

  // ---------------------------------------------------------------------------
  // Exact 1-Card Outs & Draw Detector (Flop / Turn)
  // ---------------------------------------------------------------------------
  function detectDraws(hole, board) {
    const bLen = board.length;
    if (bLen !== 3 && bLen !== 4) {
      return { outs: 0, strongOuts: 0, overcardOuts: 0, hitNext: 0, hitRiver: 0, labels: [], outCards: [] };
    }

    const used = new Uint8Array(52);
    used[hole[0]] = 1;
    used[hole[1]] = 1;
    let maxBoardRank = -1;
    for (let i = 0; i < bLen; i++) {
      used[board[i]] = 1;
      const r = board[i] >> 2;
      if (r > maxBoardRank) maxBoardRank = r;
    }

    const curBuf = new Int32Array(bLen + 2);
    curBuf[0] = hole[0];
    curBuf[1] = hole[1];
    for (let i = 0; i < bLen; i++) curBuf[2 + i] = board[i];
    const curScore = eval5to7(curBuf, bLen + 2);
    const curCat = curScore >> 20;

    const hr0 = hole[0] >> 2, hr1 = hole[1] >> 2;
    const hs0 = hole[0] & 3, hs1 = hole[1] & 3;
    const nextBuf = new Int32Array(bLen + 3);
    nextBuf[0] = hole[0];
    nextBuf[1] = hole[1];
    for (let i = 0; i < bLen; i++) nextBuf[2 + i] = board[i];
    const boardOnlyBuf = new Int32Array(5);

    const strongOuts = [];
    const overcardOuts = [];
    let nFlush = 0, nStraight = 0;
    let remCount = 0;

    for (let c = 0; c < 52; c++) {
      if (used[c]) continue;
      remCount++;
      nextBuf[2 + bLen] = c;
      const newScore = eval5to7(nextBuf, bLen + 3);
      const newCat = newScore >> 20;
      if (newCat <= curCat) continue;

      if (bLen === 4) {
        for (let i = 0; i < 4; i++) boardOnlyBuf[i] = board[i];
        boardOnlyBuf[4] = c;
        if (newScore <= eval5to7(boardOnlyBuf, 5)) continue;
      }

      const cr = c >> 2;
      if (newCat === 5 || newCat === 8) {
        let sc = [0, 0, 0, 0];
        for (let i = 0; i < bLen + 3; i++) sc[nextBuf[i] & 3]++;
        let fSuit = -1;
        for (let u = 0; u < 4; u++) if (sc[u] >= 5) fSuit = u;
        if (fSuit >= 0 && (fSuit === hs0 || fSuit === hs1)) {
          strongOuts.push(c);
          nFlush++;
        }
      } else if (newCat === 4) {
        let bMask = 0;
        for (let i = 0; i < bLen; i++) bMask |= 1 << (board[i] >> 2);
        bMask |= 1 << cr;
        if (((1 << hr0) & ~bMask) || ((1 << hr1) & ~bMask)) {
          strongOuts.push(c);
          nStraight++;
        }
      } else if (newCat >= 6) {
        let touchesHole = (cr === hr0 || cr === hr1);
        for (let i = 0; i < bLen && !touchesHole; i++) {
          const br = board[i] >> 2;
          if (br === hr0 || br === hr1) touchesHole = true;
        }
        if (touchesHole) strongOuts.push(c);
      } else if (newCat === 3 || newCat === 2) {
        if (cr === hr0 || cr === hr1) strongOuts.push(c);
      } else if (newCat === 1 && curCat === 0) {
        if ((cr === hr0 || cr === hr1) && cr > maxBoardRank) {
          overcardOuts.push(c);
        }
      }
    }

    const labels = [];
    if (nFlush >= 9 && nStraight >= 4) {
      labels.push('超级组合听牌（同花+顺子）');
    } else {
      if (nFlush >= 9) labels.push('同花听牌（9张补牌）');
      if (nStraight >= 8) labels.push('两头顺听牌（8张补牌）');
      else if (nStraight >= 4) labels.push('卡顺听牌（4张补牌）');
    }

    if (bLen === 3 && nFlush === 0) {
      const sc = [0, 0, 0, 0];
      for (let i = 0; i < 5; i++) sc[curBuf[i] & 3]++;
      if ((sc[hs0] === 3) || (sc[hs1] === 3)) {
        labels.push('后门同花听牌');
      }
    }

    if (overcardOuts.length > 0 && curCat === 0) {
      labels.push('高牌成顶对补牌（' + overcardOuts.length + '张）');
    }

    const outSet = new Set(strongOuts);
    if (curCat === 0) {
      for (let i = 0; i < overcardOuts.length; i++) outSet.add(overcardOuts[i]);
    }
    const outCards = Array.from(outSet);
    const o = outCards.length;
    const hitNext = remCount > 0 ? o / remCount : 0;
    const hitRiver = (bLen === 3 && remCount > 1)
      ? 1 - ((remCount - o) / remCount) * ((remCount - 1 - o) / (remCount - 1))
      : hitNext;

    return {
      outs: o,
      strongOuts: strongOuts.length,
      overcardOuts: overcardOuts.length,
      hitNext,
      hitRiver,
      labels,
      outCards,
    };
  }

  // ---------------------------------------------------------------------------
  // Board Texture & Danger Scanner
  // ---------------------------------------------------------------------------
  function analyzeBoardDanger(hole, board) {
    const bLen = board.length;
    if (bLen < 3) return { level: 'low', tags: [], warnings: [] };

    const sc = [0, 0, 0, 0];
    const rc = new Uint8Array(13);
    let rMask = 0;
    for (let i = 0; i < bLen; i++) {
      sc[board[i] & 3]++;
      const r = board[i] >> 2;
      rc[r]++;
      rMask |= 1 << r;
    }
    const maxSuit = Math.max(sc[0], sc[1], sc[2], sc[3]);
    let maxRC = 0;
    for (let r = 0; r < 13; r++) if (rc[r] > maxRC) maxRC = rc[r];

    const buf = new Int32Array(bLen + 2);
    buf[0] = hole[0]; buf[1] = hole[1];
    for (let i = 0; i < bLen; i++) buf[2 + i] = board[i];
    const curCat = eval5to7(buf, bLen + 2) >> 20;

    // Max distinct board ranks inside any 5-rank straight window
    let extMask = rMask << 1;
    if (rMask & (1 << 12)) extMask |= 1; // Ace as low
    let maxWin = 0;
    for (let lo = 0; lo <= 9; lo++) {
      let w = (extMask >> lo) & 0x1f;
      let cnt = 0;
      while (w) { cnt += w & 1; w >>= 1; }
      if (cnt > maxWin) maxWin = cnt;
    }

    const tags = [];
    const warnings = [];
    let dangerScore = 0;

    if (maxSuit >= 4) {
      tags.push('四张同花面');
      dangerScore += 3;
      if (curCat < 5) warnings.push('桌面已有4张同花，没拿高张同花时面对下注极度危险。');
    } else if (maxSuit === 3) {
      tags.push('三张同花面');
      dangerScore += 2;
      if (curCat < 5) warnings.push('桌面已可能成同花，单对/两对面对重注务必警惕。');
    } else if (maxSuit === 2 && bLen < 5) {
      tags.push('听花面');
      dangerScore += 1;
    }

    if (maxWin >= 4) {
      tags.push('四张连顺面');
      dangerScore += 3;
      if (curCat < 4) warnings.push('桌面4张连顺（任意单张即成顺），非顺子/葫芦切忌硬跟重注。');
    } else if (maxWin === 3) {
      tags.push('成顺可能面');
      dangerScore += 1;
      if (curCat <= 1) warnings.push('公共牌结构相连，顺子与两对组合多，别迷恋单对。');
    }

    if (maxRC >= 3) {
      tags.push('桌面公三条');
      dangerScore += 3;
      if (curCat < 6) warnings.push('桌面已有公三条，高张口袋对或暗张随时构成葫芦/四条。');
    } else if (maxRC === 2) {
      tags.push('桌面公对');
      dangerScore += 1;
      if (curCat < 6) warnings.push('桌面有公对，警惕对手三条或葫芦。');
    }

    if (tags.length === 0) tags.push('干燥面');
    const level = dangerScore >= 3 ? 'high' : (dangerScore >= 2 ? 'medium' : 'low');
    return { level, tags, warnings };
  }

  function potOddsFromRatio(r) {
    return r > 0 ? r / (1 + 2 * r) : 0;
  }

  function positionsForTableSize(n) {
    if (n <= 2) return ['BTN', 'BB'];
    if (n === 3) return ['BTN', 'SB', 'BB'];
    if (n === 4) return ['CO', 'BTN', 'SB', 'BB'];
    if (n === 5) return ['UTG', 'CO', 'BTN', 'SB', 'BB'];
    if (n === 6) return ['UTG', 'HJ', 'CO', 'BTN', 'SB', 'BB'];
    return ['UTG', 'MP', 'HJ', 'CO', 'BTN', 'SB', 'BB'];
  }

  // ---------------------------------------------------------------------------
  // Preflop Verdict (Short-handed 2-9 max aware + Tilt Brake)
  // ---------------------------------------------------------------------------
  function preflopVerdict(hole, tableSize, position, facing, tiltBrake) {
    const code = canonicalHand(hole[0], hole[1]);
    const pct = HAND_PERCENTILE[code];
    const isTrap = TRAP_OFFSUIT_HANDS.has(code);

    const shortBonus = tableSize <= 4 ? 0.07 : (tableSize === 5 ? 0.04 : (tableSize === 6 ? 0.0 : -0.04));
    const openMap = { UTG: 0.19, MP: 0.24, HJ: 0.27, CO: 0.34, BTN: 0.46, SB: 0.40, BB: 0.55 };
    const callMap = { UTG: 0.14, MP: 0.17, HJ: 0.20, CO: 0.24, BTN: 0.31, SB: 0.22, BB: 0.36 };
    const posOpen = (openMap[position] || 0.30) + shortBonus;
    const posCall = (callMap[position] || 0.22) + shortBonus * 0.7;
    const pos3Bet = 0.10 + (tableSize <= 5 ? 0.02 : 0.0);

    let tier = 'D 垃圾牌';
    if (pct <= 0.06) tier = 'S 顶级强牌';
    else if (pct <= 0.16) tier = 'A 优质强牌';
    else if (pct <= 0.32) tier = 'B 可玩好牌';
    else if (pct <= 0.52) tier = 'C 边缘偷盲牌';

    const brakeShift = tiltBrake ? 0.08 : 0;
    let verdict, tone, title, brakeTriggered = false;
    const reasons = [];

    if (facing === '3bet') {
      const baseT = pos3Bet;
      const effT = Math.max(0.04, baseT - brakeShift * 0.5);
      if (pct <= 0.045) {
        verdict = 'raise'; tone = 'gold'; title = '强牌 · 反加/全下价值';
        reasons.push(code + ' 属于 ' + tier + '（前 ' + Math.round(pct * 100) + '%），面对大加注具备强价值，无需退缩。');
      } else if (pct <= effT) {
        verdict = 'call'; tone = 'green'; title = '可留 · 稳健防守跟注';
        reasons.push(code + ' 位于前 ' + Math.round(pct * 100) + '%，' + tableSize + '人桌面对 3-Bet 可稳健跟注看翻牌。');
      } else {
        if (tiltBrake && pct <= baseT) brakeTriggered = true;
        verdict = 'fold'; tone = 'red';
        title = brakeTriggered ? '🛡️ 刹车拦截 · 建议走' : '建议走 · 果断弃牌';
        reasons.push('面对翻前 3-Bet/大加注，' + code + '（前 ' + Math.round(pct * 100) + '%）明显落后强牌范围，硬跟易陷入大底池失血。');
      }
    } else if (facing === 'raise') {
      const baseT = posCall;
      const effT = Math.max(0.06, baseT - brakeShift);
      if (pct <= 0.085) {
        verdict = 'raise'; tone = 'gold'; title = '强牌 · 建议 3-Bet 加注';
        reasons.push(code + ' 属于 ' + tier + '（前 ' + Math.round(pct * 100) + '%），建议主动再加注隔离对手拿价值。');
      } else if (pct <= effT && !(tiltBrake && isTrap)) {
        verdict = 'call'; tone = 'green'; title = '可留 · 跟注看翻牌';
        reasons.push(tableSize + '人桌 ' + position + ' 位拿 ' + code + '（前 ' + Math.round(pct * 100) + '%），面对普通加注可跟注。');
      } else if (pct <= baseT + 0.05 && !tiltBrake && !isTrap) {
        verdict = 'caution'; tone = 'amber'; title = '边缘 · 谨慎留';
        reasons.push(code + ' 处于跟注边缘；仅在对手较松时考虑跟注，拿不准直接弃牌最省心。');
      } else {
        if (tiltBrake && (pct <= baseT + 0.05 || isTrap)) brakeTriggered = true;
        verdict = 'fold'; tone = 'red';
        title = brakeTriggered ? '🛡️ 刹车拦截 · 建议走' : '建议走 · 果断弃牌';
        if (isTrap) {
          reasons.push(code + ' 是典型“易被大踢脚压制的陷阱牌”，面对加注即便翻牌中顶对也极易输大底池。');
        } else {
          reasons.push(code + '（前 ' + Math.round(pct * 100) + '%）在 ' + position + ' 位面对加注胜率不足，果断弃牌等下一把。');
        }
      }
    } else {
      const baseT = posOpen;
      const effT = Math.max(0.08, baseT - brakeShift);
      if (pct <= 0.14) {
        verdict = 'raise'; tone = 'gold'; title = '强牌 · 主动加注入池';
        reasons.push(code + ' 属于 ' + tier + '（前 ' + Math.round(pct * 100) + '%），建议主动加注 2.5–3.5 倍大盲拿价值。');
      } else if (pct <= effT && !(tiltBrake && isTrap && (position === 'UTG' || position === 'MP' || position === 'HJ'))) {
        verdict = 'raise'; tone = 'green'; title = '可留 · 推荐加注入池';
        reasons.push(tableSize + '人短桌 ' + position + ' 位拿 ' + code + '（前 ' + Math.round(pct * 100) + '%）完全可玩，主动加注优于平跟溜池。');
      } else if (pct <= baseT + 0.07 && !tiltBrake) {
        verdict = 'caution'; tone = 'amber'; title = '边缘 · 视桌风决定';
        reasons.push(code + ' 处于入池边缘；若后位爱加注建议弃牌，若全桌爱便宜看牌可轻度入池。');
      } else {
        if (tiltBrake && pct <= baseT + 0.07) brakeTriggered = true;
        verdict = 'fold'; tone = 'red';
        title = brakeTriggered ? '🛡️ 刹车拦截 · 建议走' : '建议走 · 忍住别玩';
        reasons.push('朋友局最怕无聊手痒入池：' + code + '（前 ' + Math.round(pct * 100) + '%）长期期望为负，直接弃牌省筹码。');
      }
    }

    if (isTrap && verdict !== 'fold') {
      reasons.push('⚠️ 提醒：' + code + ' 不同花大高牌在多人底池易被更大踢脚压制，翻牌仅中单对切勿上头。');
    }
    if (tiltBrake) {
      reasons.push('🛡️ 上头刹车已开启：已自动收紧翻前范围，拒绝无聊入池与陷阱牌。');
    }

    return { verdict, verdictTone: tone, verdictTitle: title, brakeTriggered, preflopCode: code, preflopTier: tier, preflopPct: pct, isTrapHand: isTrap, reasons };
  }

  // ---------------------------------------------------------------------------
  // Unified Spot Analyzer (returns complete decision payload + timing in ms)
  // ---------------------------------------------------------------------------
  function analyzeSpot(cfg) {
    const t0 = typeof performance !== 'undefined' ? performance.now() : Date.now();
    const hole = cfg.hole.map(function (c) { return typeof c === 'string' ? cardFromStr(c) : c; });
    const board = (cfg.board || []).map(function (c) { return typeof c === 'string' ? cardFromStr(c) : c; });
    const tableSize = Math.max(2, Math.min(9, cfg.tableSize || 5));
    const position = cfg.position || 'BTN';
    const activeOpponents = Math.max(1, Math.min(cfg.activeOpponents || 1, tableSize - 1));
    const oppStyle = cfg.oppStyle || 'normal';
    const betMode = cfg.betMode || 'ratio';
    const betRatio = cfg.betRatio != null ? cfg.betRatio : 0.5;
    const pot = Number(cfg.pot) || 0;
    const toCall = Number(cfg.toCall) || 0;
    const preflopFacing = cfg.preflopFacing || 'unopened';
    const tiltBrake = !!cfg.tiltBrake;
    const sims = cfg.sims || 2400;

    let potOdds = 0, facingBet = false, effRatio = 0;
    if (board.length > 0) {
      if (betMode === 'exact' && toCall > 0 && pot >= 0) {
        potOdds = toCall / (pot + toCall);
        facingBet = true;
        effRatio = pot > 0 ? toCall / pot : 2.0;
      } else if (betMode === 'ratio' && betRatio > 0) {
        potOdds = potOddsFromRatio(betRatio);
        facingBet = true;
        effRatio = betRatio;
      }
    }

    const eq = mcEquity(hole, board, activeOpponents, {
      sims: sims,
      oppRange: oppStyle,
      betRatio: effRatio,
      seed: cfg.seed,
    });

    if (board.length === 0) {
      const pf = preflopVerdict(hole, tableSize, position, preflopFacing, tiltBrake);
      const ms = (typeof performance !== 'undefined' ? performance.now() : Date.now()) - t0;
      return Object.assign({
        street: 'preflop',
        handName: pf.preflopCode,
        handCategory: -1,
        equity: eq,
        tightEquity: null,
        potOdds: 0,
        requiredEquity: 0,
        evPer100: null,
        exactEv: null,
        draws: { outs: 0, strongOuts: 0, overcardOuts: 0, hitNext: 0, hitRiver: 0, labels: [], outCards: [] },
        dangers: { level: 'low', tags: [], warnings: [] },
        tiltBrake: tiltBrake,
        computeMs: Math.round(ms * 10) / 10,
      }, pf);
    }

    const street = board.length === 3 ? 'flop' : (board.length === 4 ? 'turn' : 'river');
    const allBuf = new Int32Array(board.length + 2);
    allBuf[0] = hole[0]; allBuf[1] = hole[1];
    for (let i = 0; i < board.length; i++) allBuf[2 + i] = board[i];
    const curCat = eval5to7(allBuf, board.length + 2) >> 20;
    const curName = CATEGORY_NAMES[curCat];
    const draws = detectDraws(hole, board);
    const dangers = analyzeBoardDanger(hole, board);

    let tightEq = null;
    if (oppStyle !== 'tight' && facingBet && effRatio >= 0.67) {
      tightEq = mcEquity(hole, board, activeOpponents, {
        sims: Math.min(sims, 1000),
        oppRange: 'tight',
        betRatio: effRatio,
        seed: cfg.seed != null ? cfg.seed + 1 : undefined,
      });
    }

    const baseBuffer = 0.02;
    let brakeExtra = tiltBrake ? 0.05 : 0;
    if (tiltBrake && dangers.level === 'high' && curCat <= 1) {
      brakeExtra += 0.03;
    }
    const requiredEq = facingBet ? Math.min(0.95, potOdds + baseBuffer + brakeExtra) : 0;
    const normalReq = facingBet ? Math.min(0.95, potOdds + baseBuffer) : 0;
    const evPer100 = (facingBet && potOdds > 0) ? Math.round(1000 * (eq / potOdds - 1)) / 10 : null;
    const exactEv = (betMode === 'exact' && facingBet) ? Math.round(10 * (eq * (pot + toCall) - toCall)) / 10 : null;

    const reasons = [];
    let verdict, tone, title, brakeTriggered = false;

    if (!facingBet) {
      if (eq >= 0.68) {
        verdict = 'raise'; tone = 'gold'; title = '强牌 · 建议主动价值下注';
        const sz = dangers.level !== 'low'
          ? '2/3–满池（牌面潮湿，防止对手便宜买听牌）'
          : '1/3–半池（干燥面诱导对手跟注拿价值）';
        reasons.push('当前【' + curName + '】预估胜率 ' + (eq * 100).toFixed(1) + '%，显著领先对手范围，建议下注 ' + sz + '。');
      } else if (eq >= 0.50) {
        verdict = 'call'; tone = 'green'; title = '小优 · 可试探下注或过牌控池';
        reasons.push('当前【' + curName + '】胜率 ' + (eq * 100).toFixed(1) + '% 略占优，可打 1/3 池拿薄价值，或稳健过牌控池。');
      } else if (draws.outs >= 8 && street !== 'river' && !tiltBrake) {
        verdict = 'caution'; tone = 'amber'; title = '强听牌 · 免费看牌或轻度半诈唬';
        reasons.push('当前有 ' + draws.outs + ' 张补牌（下张命中 ' + Math.round(draws.hitNext * 100) + '%），免费看牌最稳，也可小注半诈唬。');
      } else {
        verdict = 'check'; tone = 'blue'; title = '免费过牌 · 控池看下一张';
        reasons.push('无需投入筹码即可看下一张，直接过牌是最理性的选择，切勿手痒乱下注。');
      }
    } else {
      if (tiltBrake && effRatio >= 1.5 && curCat <= 1 && eq < requiredEq + 0.06) {
        verdict = 'fold'; tone = 'red'; title = '🛡️ 刹车拦截 · 拒跟超池大注';
        brakeTriggered = true;
        reasons.push('你当前只是【' + curName + '】，面对超池/全下重注且已开启上头刹车，严禁情绪化“抓偷鸡”。');
      } else if (eq >= 0.70 && eq >= requiredEq + 0.12) {
        verdict = 'raise'; tone = 'gold'; title = '强牌 · 稳留并考虑价值加注';
        reasons.push('【' + curName + '】预估胜率 ' + (eq * 100).toFixed(1) + '% 远超回本线 ' + (potOdds * 100).toFixed(1) + '%，不仅稳留，还适合加注拿价值。');
      } else if (eq >= requiredEq + 0.04) {
        verdict = 'call'; tone = 'green'; title = '建议留 · 正 EV 跟注';
        reasons.push('预估胜率 ' + (eq * 100).toFixed(1) + '% 明确高于回本门槛 ' + (potOdds * 100).toFixed(1) + '%，属于长期正期望跟注。');
      } else if (eq >= requiredEq - 0.02) {
        verdict = 'caution'; tone = 'amber'; title = '边缘 · 谨慎留';
        reasons.push('预估胜率 ' + (eq * 100).toFixed(1) + '% 贴近安全线 ' + (requiredEq * 100).toFixed(1) + '%，仅在听牌好或对手极爱偷鸡时考虑跟注。');
      } else {
        if (tiltBrake && eq >= normalReq - 0.02) brakeTriggered = true;
        verdict = 'fold'; tone = 'red';
        title = brakeTriggered ? '🛡️ 刹车拦截 · 建议走' : '建议走 · 负 EV 弃牌';
        if (evPer100 !== null && evPer100 < 0) {
          reasons.push('回本需 ' + (potOdds * 100).toFixed(1) + '% 胜率，当前仅约 ' + (eq * 100).toFixed(1) + '%——每跟 100 筹码，长期期望倒贴 ' + Math.abs(Math.round(evPer100)) + ' 筹码。');
        } else {
          reasons.push('预估胜率 ' + (eq * 100).toFixed(1) + '% 低于安全底线 ' + (requiredEq * 100).toFixed(1) + '%，理性选择是果断止损弃牌。');
        }
        reasons.push('沉没成本提醒：前面投进底池的筹码已经不属于你了，只看此刻再掏这笔钱值不值。');
      }
    }

    if (draws.outs > 0 && street !== 'river') {
      const hitTxt = '下张 ' + Math.round(draws.hitNext * 100) + '%' + (street === 'flop' ? (' / 到河牌 ' + Math.round(draws.hitRiver * 100) + '%') : '');
      reasons.push('听牌补牌：约 ' + draws.outs + ' 张（' + hitTxt + '）。');
    }

    if (tightEq !== null && (eq - tightEq) >= 0.09) {
      reasons.push('⚠️ 范围警示：若这位朋友此时只拿强牌重注，你的胜率会骤降至约 ' + (tightEq * 100).toFixed(1) + '%。');
    }

    for (let i = 0; i < Math.min(2, dangers.warnings.length); i++) {
      reasons.push(dangers.warnings[i]);
    }

    if (tiltBrake && facingBet) {
      reasons.push('🛡️ 上头刹车已生效：安全门槛已自动上调至底池赔率 +' + Math.round((baseBuffer + brakeExtra) * 100) + '%。');
    }

    const ms = (typeof performance !== 'undefined' ? performance.now() : Date.now()) - t0;
    const code = canonicalHand(hole[0], hole[1]);

    return {
      street: street,
      handName: curName,
      handCategory: curCat,
      equity: eq,
      tightEquity: tightEq,
      potOdds: potOdds,
      requiredEquity: requiredEq,
      evPer100: evPer100,
      exactEv: exactEv,
      draws: draws,
      dangers: dangers,
      verdict: verdict,
      verdictTone: tone,
      verdictTitle: title,
      brakeTriggered: brakeTriggered,
      tiltBrake: tiltBrake,
      preflopCode: code,
      preflopTier: null,
      preflopPct: HAND_PERCENTILE[code],
      isTrapHand: TRAP_OFFSUIT_HANDS.has(code),
      reasons: reasons,
      computeMs: Math.round(ms * 10) / 10,
    };
  }

  return {
    RANKS: RANKS,
    SUITS: SUITS,
    SUIT_SYMBOLS: SUIT_SYMBOLS,
    CATEGORY_NAMES: CATEGORY_NAMES,
    HAND_RANKING_169: HAND_RANKING_169,
    HAND_PERCENTILE: HAND_PERCENTILE,
    cardFromStr: cardFromStr,
    cardToStr: cardToStr,
    cardDisplay: cardDisplay,
    canonicalHand: canonicalHand,
    eval5to7: eval5to7,
    eval7: eval7,
    mcEquity: mcEquity,
    detectDraws: detectDraws,
    analyzeBoardDanger: analyzeBoardDanger,
    potOddsFromRatio: potOddsFromRatio,
    positionsForTableSize: positionsForTableSize,
    analyzeSpot: analyzeSpot,
  };
});
