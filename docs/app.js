/**
 * Mobile-First 3D Hold'em Rational Decision Companion UI Controller
 * 3D casino table perspective + flip-deal cards + dynamic 3D chip stack +
 * pointer/gyro parallax + 2-9 player short-handed support + toggleable Tilt Brake.
 */
(function () {
  'use strict';

  const E = window.HoldemEngine;
  const STORAGE_KEY = 'holdem_rational_copilot_v1';
  const SLOT_KEYS = ['h0', 'h1', 'b0', 'b1', 'b2', 'b3', 'b4'];
  const SLOT_NAMES = {
    h0: '手牌 1', h1: '手牌 2',
    b0: '翻牌 1', b1: '翻牌 2', b2: '翻牌 3',
    b3: '转牌', b4: '河牌',
  };
  const PH_LABELS = { h0: '手1', h1: '手2', b0: '翻1', b1: '翻2', b2: '翻3', b3: '转', b4: '河' };
  const RANK_DISPLAY = ['A', 'K', 'Q', 'J', '10', '9', '8', '7', '6', '5', '4', '3', '2'];
  const RANK_INDEX = [12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0];

  const POS_CN = {
    UTG: '枪口 UTG', MP: '中位 MP', HJ: '劫位 HJ',
    CO: '关煞 CO', BTN: '庄位 BTN', SB: '小盲 SB', BB: '大盲 BB',
  };

  function loadSaved() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
    } catch (e) {
      return {};
    }
  }

  const saved = loadSaved();
  const state = {
    tableSize: saved.tableSize >= 2 && saved.tableSize <= 9 ? saved.tableSize : 5,
    position: saved.position || 'BTN',
    preflopFacing: 'unopened',
    activeOpponents: saved.activeOpponents >= 1 ? saved.activeOpponents : 1,
    oppStyle: saved.oppStyle || 'normal',
    betMode: 'ratio',
    betRatio: 0.5,
    pot: '',
    toCall: '',
    tiltBrake: !!saved.tiltBrake,
    mode3d: saved.mode3d !== undefined ? !!saved.mode3d : true,
    slots: { h0: null, h1: null, b0: null, b1: null, b2: null, b3: null, b4: null },
    manualTarget: null,
    pendingRank: null, // 0..12
    pendingSuit: null, // 0..3
    lastDealtSlot: null,
    handCounted: false,
    brakeCountedKey: null,
    stats: Object.assign({ savedFolds: 0, brakeHits: 0, handsAnalyzed: 0 }, saved.stats || {}),
  };

  function persist() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({
        tableSize: state.tableSize,
        position: state.position,
        activeOpponents: state.activeOpponents,
        oppStyle: state.oppStyle,
        tiltBrake: state.tiltBrake,
        mode3d: state.mode3d,
        stats: state.stats,
      }));
    } catch (e) {}
  }

  // DOM refs
  const $ = function (id) { return document.getElementById(id); };
  const els = {
    tableSizeBtn: $('tableSizeBtn'),
    tableSizeLabel: $('tableSizeLabel'),
    tableSizeDrawer: $('tableSizeDrawer'),
    tableSizePills: $('tableSizePills'),
    mode3dBtn: $('mode3dBtn'),
    tiltBrakeToggle: $('tiltBrakeToggle'),
    brakeSwitch: document.querySelector('.brake-switch'),
    brakeBanner: $('brakeBanner'),
    tableStage: $('tableStage'),
    tablePlane: $('tablePlane'),
    chipStack3d: $('chipStack3d'),
    dealerPuck: $('dealerPuck'),
    verdictCard: $('verdictCard'),
    verdictBadge: $('verdictBadge'),
    verdictTitle: $('verdictTitle'),
    handTag: $('handTag'),
    speedTag: $('speedTag'),
    meterWrap: $('meterWrap'),
    eqNum: $('eqNum'),
    evChip: $('evChip'),
    reqLabel: $('reqLabel'),
    reqNum: $('reqNum'),
    eqFill: $('eqFill'),
    potOddsMarker: $('potOddsMarker'),
    reqMarker: $('reqMarker'),
    legendLeft: $('legendLeft'),
    legendRight: $('legendRight'),
    tagRow: $('tagRow'),
    reasonList: $('reasonList'),
    foldActionBar: $('foldActionBar'),
    heededFoldBtn: $('heededFoldBtn'),
    streetBadge: $('streetBadge'),
    nextHandBtn: $('nextHandBtn'),
    partialBoardHint: $('partialBoardHint'),
    preflopControls: $('preflopControls'),
    postflopControls: $('postflopControls'),
    posPills: $('posPills'),
    facingPills: $('facingPills'),
    ratioPills: $('ratioPills'),
    exactToggleBtn: $('exactToggleBtn'),
    exactInputs: $('exactInputs'),
    potInput: $('potInput'),
    callInput: $('callInput'),
    oppCountPills: $('oppCountPills'),
    oppStylePills: $('oppStylePills'),
    targetSlotName: $('targetSlotName'),
    clearPendingBtn: $('clearPendingBtn'),
    rankGrid: $('rankGrid'),
    suitGrid: $('suitGrid'),
    statSaved: $('statSaved'),
    statSavedBig: $('statSavedBig'),
    statBrakeBig: $('statBrakeBig'),
    statHandsBig: $('statHandsBig'),
    resetStatsBtn: $('resetStatsBtn'),
    toast: $('toast'),
  };

  let toastTimer = null;
  function showToast(msg) {
    els.toast.textContent = msg;
    els.toast.classList.remove('hidden');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      els.toast.classList.add('hidden');
    }, 2200);
  }

  function usedCardsSet() {
    const s = new Set();
    for (let i = 0; i < SLOT_KEYS.length; i++) {
      const c = state.slots[SLOT_KEYS[i]];
      if (c !== null) s.add(c);
    }
    return s;
  }

  function getActiveTargetSlot() {
    if (state.manualTarget && state.slots[state.manualTarget] === null) {
      return state.manualTarget;
    }
    for (let i = 0; i < SLOT_KEYS.length; i++) {
      if (state.slots[SLOT_KEYS[i]] === null) return SLOT_KEYS[i];
    }
    return null;
  }

  function getHoleAndBoard() {
    const hole = [];
    if (state.slots.h0 !== null) hole.push(state.slots.h0);
    if (state.slots.h1 !== null) hole.push(state.slots.h1);
    const board = [];
    ['b0', 'b1', 'b2', 'b3', 'b4'].forEach(function (k) {
      if (state.slots[k] !== null) board.push(state.slots[k]);
    });
    return { hole: hole, board: board };
  }

  function placeCard(cardInt) {
    const used = usedCardsSet();
    if (used.has(cardInt)) {
      showToast('这张牌已在桌上');
      return;
    }
    const slot = getActiveTargetSlot();
    if (!slot) {
      showToast('7 张牌已满，点「下一手」或点击某张牌替换');
      return;
    }
    state.slots[slot] = cardInt;
    state.lastDealtSlot = slot;
    state.manualTarget = null;
    state.pendingRank = null;
    state.pendingSuit = null;
    renderAll();
    // Clear deal animation flag after transition completes
    setTimeout(function () {
      if (state.lastDealtSlot === slot) state.lastDealtSlot = null;
      const btn = document.querySelector('.card-slot[data-slot="' + slot + '"]');
      if (btn) btn.classList.remove('just-dealt');
    }, 450);
  }

  function removeLastCard() {
    if (state.pendingRank !== null || state.pendingSuit !== null) {
      state.pendingRank = null;
      state.pendingSuit = null;
      renderPicker();
      return;
    }
    for (let i = SLOT_KEYS.length - 1; i >= 0; i--) {
      const k = SLOT_KEYS[i];
      if (state.slots[k] !== null) {
        state.slots[k] = null;
        state.manualTarget = k;
        state.lastDealtSlot = null;
        renderAll();
        return;
      }
    }
  }

  function resetHand(toastMsg) {
    SLOT_KEYS.forEach(function (k) { state.slots[k] = null; });
    state.manualTarget = null;
    state.pendingRank = null;
    state.pendingSuit = null;
    state.lastDealtSlot = null;
    state.preflopFacing = 'unopened';
    state.betMode = 'ratio';
    state.betRatio = 0.5;
    state.pot = '';
    state.toCall = '';
    state.handCounted = false;
    state.brakeCountedKey = null;
    els.potInput.value = '';
    els.callInput.value = '';
    els.exactInputs.classList.add('hidden');
    els.exactToggleBtn.textContent = '填筹码';
    renderAll();
    if (toastMsg) showToast(toastMsg);
  }

  // ---------------------------------------------------------------------------
  // Static Builders (Build 3D Card Shells once so flips animate smoothly!)
  // ---------------------------------------------------------------------------
  function initCardSlots3D() {
    document.querySelectorAll('.card-slot').forEach(function (btn) {
      const k = btn.dataset.slot;
      btn.innerHTML =
        '<div class="card-3d-inner">' +
          '<div class="card-face card-face-back"><span class="c-ph">' + PH_LABELS[k] + '</span></div>' +
          '<div class="card-face card-face-front">' +
            '<span class="c-corner"></span>' +
            '<span class="c-rank"></span>' +
            '<span class="c-suit"></span>' +
          '</div>' +
        '</div>';
    });
  }

  function initTableSizePills() {
    let html = '';
    for (let n = 2; n <= 9; n++) {
      html += '<button class="size-pill" data-n="' + n + '" type="button">' + n + '人</button>';
    }
    els.tableSizePills.innerHTML = html;
    els.tableSizePills.addEventListener('click', function (ev) {
      const btn = ev.target.closest('.size-pill');
      if (!btn) return;
      const n = Number(btn.dataset.n);
      state.tableSize = n;
      const validPos = E.positionsForTableSize(n);
      if (validPos.indexOf(state.position) === -1) {
        state.position = validPos[validPos.length - 1];
      }
      if (state.activeOpponents >= n) {
        state.activeOpponents = n - 1;
      }
      persist();
      els.tableSizeDrawer.classList.add('hidden');
      els.tableSizeBtn.setAttribute('aria-expanded', 'false');
      renderAll();
      showToast('已切换为 ' + n + ' 人桌');
    });
  }

  function initRankGrid() {
    let html = '';
    for (let i = 0; i < RANK_DISPLAY.length; i++) {
      html += '<button class="rank-btn" data-rank="' + RANK_INDEX[i] + '" type="button">' + RANK_DISPLAY[i] + '</button>';
    }
    html += '<button class="rank-btn backspace-btn" data-act="back" type="button" aria-label="删一张">⌫</button>';
    els.rankGrid.innerHTML = html;

    els.rankGrid.addEventListener('click', function (ev) {
      const btn = ev.target.closest('.rank-btn');
      if (!btn || btn.disabled) return;
      if (btn.dataset.act === 'back') {
        removeLastCard();
        return;
      }
      const r = Number(btn.dataset.rank);
      if (state.pendingSuit !== null) {
        placeCard((r << 2) | state.pendingSuit);
      } else {
        state.pendingRank = (state.pendingRank === r) ? null : r;
        renderPicker();
      }
    });

    els.suitGrid.addEventListener('click', function (ev) {
      const btn = ev.target.closest('.suit-btn');
      if (!btn || btn.disabled) return;
      const s = Number(btn.dataset.suit);
      if (state.pendingRank !== null) {
        placeCard((state.pendingRank << 2) | s);
      } else {
        state.pendingSuit = (state.pendingSuit === s) ? null : s;
        renderPicker();
      }
    });
  }

  // Interactive 3D Table Tilt & Spotlight Parallax
  function init3DParallax() {
    const rootStyle = document.documentElement.style;
    function setTilt(rx, ry, lx, ly) {
      rootStyle.setProperty('--rx', rx.toFixed(2) + 'deg');
      rootStyle.setProperty('--ry', ry.toFixed(2) + 'deg');
      rootStyle.setProperty('--lx', lx.toFixed(1) + '%');
      rootStyle.setProperty('--ly', ly.toFixed(1) + '%');
    }
    function resetTilt() {
      setTilt(14, 0, 50, 28);
    }

    function onPoint(clientX, clientY) {
      if (!state.mode3d) return;
      const rect = els.tableStage.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const nx = Math.max(-1, Math.min(1, ((clientX - rect.left) / rect.width) * 2 - 1));
      const ny = Math.max(-1, Math.min(1, ((clientY - rect.top) / rect.height) * 2 - 1));
      const rx = 14 - ny * 8;   // 6deg .. 22deg
      const ry = nx * 11;       // -11deg .. +11deg
      const lx = 50 + nx * 36;
      const ly = 32 + ny * 32;
      setTilt(rx, ry, lx, ly);
    }

    els.tableStage.addEventListener('pointermove', function (ev) {
      if (ev.pointerType === 'mouse' || ev.buttons > 0) {
        onPoint(ev.clientX, ev.clientY);
      }
    });
    els.tableStage.addEventListener('pointerleave', resetTilt);
    els.tableStage.addEventListener('pointerup', resetTilt);

    // Subtle gyroscope tilt on mobile browsers that expose DeviceOrientation without blocking
    if (typeof window.DeviceOrientationEvent !== 'undefined' && typeof DeviceOrientationEvent.requestPermission !== 'function') {
      window.addEventListener('deviceorientation', function (ev) {
        if (!state.mode3d || ev.gamma === null || ev.beta === null) return;
        const ry = Math.max(-10, Math.min(10, ev.gamma * 0.28));
        const rx = Math.max(8, Math.min(22, 14 + (ev.beta - 45) * 0.14));
        setTilt(rx, ry, 50 + ry * 2.4, 28 + (rx - 14) * 2);
      }, { passive: true });
    }
  }

  // ---------------------------------------------------------------------------
  // Render Helpers
  // ---------------------------------------------------------------------------
  function renderTopBar() {
    document.body.classList.toggle('mode-3d', state.mode3d);
    document.body.classList.toggle('brake-active', state.tiltBrake);

    els.mode3dBtn.classList.toggle('active', state.mode3d);
    els.mode3dBtn.setAttribute('aria-pressed', String(state.mode3d));

    els.tableSizeLabel.textContent = state.tableSize + '人桌';
    const pills = els.tableSizePills.querySelectorAll('.size-pill');
    pills.forEach(function (p) {
      p.classList.toggle('active', Number(p.dataset.n) === state.tableSize);
    });

    els.tiltBrakeToggle.checked = state.tiltBrake;
    els.brakeSwitch.classList.toggle('on', state.tiltBrake);
    els.brakeBanner.classList.toggle('hidden', !state.tiltBrake);
  }

  function renderChipStack3D(isPostflop) {
    let level = 2;
    let heat = false;
    if (!isPostflop) {
      level = state.preflopFacing === '3bet' ? 5 : (state.preflopFacing === 'raise' ? 3 : 2);
      heat = state.preflopFacing === '3bet';
    } else {
      let r = state.betRatio;
      if (state.betMode === 'exact') {
        const p = Number(state.pot) || 0;
        const c = Number(state.toCall) || 0;
        r = c <= 0 ? 0 : (p > 0 ? c / p : 2.0);
      }
      if (r <= 0) level = 1;
      else if (r <= 0.4) level = 2;
      else if (r <= 0.6) level = 3;
      else if (r <= 0.85) level = 4;
      else if (r <= 1.2) level = 5;
      else { level = 7; heat = true; }
    }

    const palette = [
      { top: '#38bdf8', side: '#0369a1' },
      { top: '#34d399', side: '#047857' },
      { top: '#facc15', side: '#a16207' },
      { top: '#fb923c', side: '#c2410c' },
      { top: '#f87171', side: '#b91c1c' },
    ];
    let html = '';
    for (let i = 0; i < level; i++) {
      const col = heat
        ? (i >= level - 2 ? palette[4] : palette[2])
        : palette[Math.min(i, palette.length - 1)];
      const bottomPx = i * 3;
      html += '<span class="chip-disc" style="bottom:' + bottomPx + 'px;--chip-top:' + col.top + ';--chip-side:' + col.side + '"></span>';
    }
    els.chipStack3d.innerHTML = html;
    els.chipStack3d.classList.toggle('heat', heat);
  }

  function renderSlots() {
    const target = getActiveTargetSlot();
    const slotBtns = document.querySelectorAll('.card-slot');

    slotBtns.forEach(function (btn) {
      const k = btn.dataset.slot;
      const c = state.slots[k];
      const front = btn.querySelector('.card-face-front');
      btn.classList.toggle('active-target', k === target);
      btn.classList.toggle('filled', c !== null);
      btn.classList.toggle('just-dealt', c !== null && state.lastDealtSlot === k);

      if (c !== null && front) {
        const d = E.cardDisplay(c);
        front.className = 'card-face card-face-front s-' + d.suitIdx;
        front.querySelector('.c-corner').textContent = d.rank;
        front.querySelector('.c-rank').textContent = d.rank;
        front.querySelector('.c-suit').textContent = d.suit;
      }
    });

    const hb = getHoleAndBoard();
    const bLen = hb.board.length;
    const streetMap = { 0: '翻前', 1: '翻牌中', 2: '翻牌中', 3: '翻牌', 4: '转牌', 5: '河牌' };
    els.streetBadge.textContent = streetMap[bLen];

    els.dealerPuck.classList.toggle('inactive', state.position !== 'BTN');
    renderChipStack3D(bLen >= 3);

    if (bLen === 1 || bLen === 2) {
      els.partialBoardHint.textContent = '已选 ' + bLen + '/3 张翻牌，再点 ' + (3 - bLen) + ' 张立即更新翻牌后概率分析…';
      els.partialBoardHint.classList.remove('hidden');
    } else {
      els.partialBoardHint.classList.add('hidden');
    }
  }

  function renderControls() {
    const hb = getHoleAndBoard();
    const isPostflop = hb.board.length >= 3;
    els.preflopControls.classList.toggle('hidden', isPostflop);
    els.postflopControls.classList.toggle('hidden', !isPostflop);

    const positions = E.positionsForTableSize(state.tableSize);
    if (positions.indexOf(state.position) === -1) state.position = positions[positions.length - 1];
    els.posPills.innerHTML = positions.map(function (pos) {
      const act = pos === state.position ? ' active' : '';
      return '<button class="seg-btn' + act + '" data-pos="' + pos + '" type="button">' + pos + '</button>';
    }).join('');

    els.facingPills.querySelectorAll('.seg-btn').forEach(function (b) {
      b.classList.toggle('active', b.dataset.facing === state.preflopFacing);
    });

    els.ratioPills.querySelectorAll('.seg-btn').forEach(function (b) {
      const active = state.betMode === 'ratio' && Number(b.dataset.ratio) === state.betRatio;
      b.classList.toggle('active', active);
    });

    const maxOpp = Math.max(1, state.tableSize - 1);
    if (state.activeOpponents > maxOpp) state.activeOpponents = maxOpp;
    const choices = [];
    for (let k = 1; k <= Math.min(4, maxOpp); k++) choices.push(k);
    if (maxOpp > 4) choices[3] = maxOpp;
    els.oppCountPills.innerHTML = choices.map(function (k) {
      const act = state.activeOpponents === k ? ' active' : '';
      return '<button class="seg-btn' + act + '" data-opp="' + k + '" type="button">' + k + '人</button>';
    }).join('');

    els.oppStylePills.querySelectorAll('.seg-btn').forEach(function (b) {
      b.classList.toggle('active', b.dataset.style === state.oppStyle);
    });
  }

  function renderPicker() {
    const used = usedCardsSet();
    const target = getActiveTargetSlot();
    els.targetSlotName.textContent = target ? SLOT_NAMES[target] : '已满（点牌可替换）';
    els.clearPendingBtn.classList.toggle('hidden', state.pendingRank === null && state.pendingSuit === null);

    const rankBtns = els.rankGrid.querySelectorAll('.rank-btn[data-rank]');
    rankBtns.forEach(function (btn) {
      const r = Number(btn.dataset.rank);
      btn.classList.toggle('selected', state.pendingRank === r);
      if (state.pendingSuit !== null) {
        btn.disabled = used.has((r << 2) | state.pendingSuit);
      } else {
        let allUsed = true;
        for (let s = 0; s < 4; s++) {
          if (!used.has((r << 2) | s)) { allUsed = false; break; }
        }
        btn.disabled = allUsed;
      }
    });

    const suitBtns = els.suitGrid.querySelectorAll('.suit-btn');
    suitBtns.forEach(function (btn) {
      const s = Number(btn.dataset.suit);
      btn.classList.toggle('selected', state.pendingSuit === s);
      if (state.pendingRank !== null) {
        btn.disabled = used.has((state.pendingRank << 2) | s);
      } else {
        let allUsed = true;
        for (let r = 0; r < 13; r++) {
          if (!used.has((r << 2) | s)) { allUsed = false; break; }
        }
        btn.disabled = allUsed;
      }
    });
  }

  function renderStats() {
    els.statSaved.textContent = state.stats.savedFolds;
    els.statSavedBig.textContent = state.stats.savedFolds;
    els.statBrakeBig.textContent = state.stats.brakeHits;
    els.statHandsBig.textContent = state.stats.handsAnalyzed;
  }

  function renderVerdict() {
    const hb = getHoleAndBoard();
    const card = els.verdictCard;
    card.className = 'verdict-card';

    if (hb.hole.length < 2) {
      card.classList.add('tone-neutral');
      els.verdictBadge.textContent = state.tiltBrake ? '🛡️ 上头刹车待命' : '等待选牌';
      els.verdictTitle.textContent = hb.hole.length === 0
        ? '点选 2 张手牌，秒出理性建议'
        : '再选第 2 张手牌，立即分析翻前留/走';
      els.handTag.classList.add('hidden');
      els.speedTag.classList.add('hidden');
      els.meterWrap.classList.add('hidden');
      els.tagRow.classList.add('hidden');
      els.foldActionBar.classList.add('hidden');
      els.reasonList.innerHTML =
        '<li>单手点选下方「点数 + 花色」（先点点数或先点花色都行），1.5 秒同步手牌。</li>' +
        '<li>当前配置：<b>' + state.tableSize + ' 人桌</b>（' + (POS_CN[state.position] || state.position) + '），轻划牌桌可体验 3D 视差光影。</li>';
      return;
    }

    const effBoard = hb.board.length >= 3 ? hb.board : [];
    const res = E.analyzeSpot({
      hole: hb.hole,
      board: effBoard,
      tableSize: state.tableSize,
      position: state.position,
      activeOpponents: state.activeOpponents,
      oppStyle: state.oppStyle,
      betMode: state.betMode,
      betRatio: state.betRatio,
      pot: state.pot,
      toCall: state.toCall,
      preflopFacing: state.preflopFacing,
      tiltBrake: state.tiltBrake,
      sims: 2800,
    });

    if (!state.handCounted) {
      state.handCounted = true;
      state.stats.handsAnalyzed += 1;
      persist();
      renderStats();
    }
    const brakeKey = res.street + '|' + hb.hole.join(',') + '|' + effBoard.join(',') + '|' + state.betRatio;
    if (res.brakeTriggered && state.brakeCountedKey !== brakeKey) {
      state.brakeCountedKey = brakeKey;
      state.stats.brakeHits += 1;
      persist();
      renderStats();
    }

    card.classList.add('tone-' + res.verdictTone);
    const badgeMap = {
      fold: res.brakeTriggered ? '🛡️ 刹车拦截' : '建议走',
      caution: '边缘慎留',
      call: '建议留',
      raise: '强牌加注',
      check: '免费过牌',
    };
    els.verdictBadge.textContent = badgeMap[res.verdict] || '分析完成';
    els.verdictTitle.textContent = res.verdictTitle;

    els.handTag.textContent = res.street === 'preflop'
      ? (res.preflopCode + ' · ' + res.preflopTier)
      : (res.handName + ' · ' + res.preflopCode);
    els.handTag.classList.remove('hidden');
    els.speedTag.textContent = res.computeMs.toFixed(1) + 'ms';
    els.speedTag.classList.remove('hidden');

    const eqPct = Math.round(res.equity * 1000) / 10;
    els.meterWrap.classList.remove('hidden');
    els.eqNum.textContent = eqPct.toFixed(1) + '%';
    els.eqFill.style.width = Math.min(100, Math.max(2, eqPct)) + '%';

    if (res.street === 'preflop') {
      els.reqLabel.textContent = '起手牌排位';
      els.reqNum.textContent = '前 ' + Math.max(1, Math.round(res.preflopPct * 100)) + '%';
      els.evChip.classList.add('hidden');
      els.potOddsMarker.classList.add('hidden');
      els.reqMarker.classList.add('hidden');
      els.legendLeft.textContent = '对抗 ' + state.activeOpponents + ' 位常规对手翻前胜率';
      els.legendRight.textContent = state.tableSize + '人短桌 · ' + state.position;
    } else if (res.potOdds > 0) {
      const oddsPct = res.potOdds * 100;
      const reqPct = res.requiredEquity * 100;
      els.reqLabel.textContent = state.tiltBrake ? '刹车安全线' : '回本底池赔率';
      els.reqNum.textContent = (state.tiltBrake ? reqPct : oddsPct).toFixed(1) + '%';

      els.potOddsMarker.style.left = Math.min(98, oddsPct) + '%';
      els.potOddsMarker.classList.remove('hidden');
      els.reqMarker.style.left = Math.min(98, reqPct) + '%';
      els.reqMarker.classList.remove('hidden');

      if (res.exactEv !== null) {
        const sign = res.exactEv >= 0 ? '+' : '';
        els.evChip.textContent = '本笔 EV ' + sign + res.exactEv;
        els.evChip.className = 'ev-chip ' + (res.exactEv > 1 ? 'pos' : (res.exactEv < -1 ? 'neg' : 'flat'));
        els.evChip.classList.remove('hidden');
      } else if (res.evPer100 !== null) {
        const v = Math.round(res.evPer100);
        els.evChip.textContent = v >= 0 ? ('每跟100赚 +' + v) : ('每跟100亏 ' + v);
        els.evChip.className = 'ev-chip ' + (v > 3 ? 'pos' : (v < -3 ? 'neg' : 'flat'));
        els.evChip.classList.remove('hidden');
      } else {
        els.evChip.classList.add('hidden');
      }

      const styleCn = { tight: '紧', normal: '常规', loose: '松浪' }[state.oppStyle] || '常规';
      els.legendLeft.textContent = '对 ' + state.activeOpponents + ' 人(' + styleCn + ')';
      els.legendRight.textContent = '虚线回本 ' + oddsPct.toFixed(0) + '% · 实线安全 ' + reqPct.toFixed(0) + '%';
    } else {
      els.reqLabel.textContent = '需投入筹码';
      els.reqNum.textContent = '免费';
      els.evChip.textContent = '免费看牌';
      els.evChip.className = 'ev-chip pos';
      els.evChip.classList.remove('hidden');
      els.potOddsMarker.classList.add('hidden');
      els.reqMarker.classList.add('hidden');
      els.legendLeft.textContent = '当前胜率 ' + eqPct.toFixed(1) + '%';
      els.legendRight.textContent = '无需跟注，切勿盲目乱打';
    }

    const tags = [];
    if (res.isTrapHand && res.street === 'preflop') {
      tags.push({ text: '⚠️ 易被压制陷阱牌', cls: 'warn' });
    }
    if (res.draws && res.draws.outs > 0 && res.street !== 'river') {
      const hitStr = res.street === 'flop'
        ? ('下张' + Math.round(res.draws.hitNext * 100) + '% / 河牌' + Math.round(res.draws.hitRiver * 100) + '%')
        : ('河牌' + Math.round(res.draws.hitNext * 100) + '%');
      tags.push({ text: '🎯 补牌 ' + res.draws.outs + '张 · ' + hitStr, cls: 'draw' });
      res.draws.labels.slice(0, 2).forEach(function (lbl) {
        tags.push({ text: lbl, cls: 'draw' });
      });
    }
    if (res.dangers && res.dangers.tags.length > 0) {
      res.dangers.tags.forEach(function (t) {
        const cls = t === '干燥面' ? 'safe' : (res.dangers.level === 'high' ? 'warn' : '');
        tags.push({ text: t, cls: cls });
      });
    }

    if (tags.length > 0) {
      els.tagRow.innerHTML = tags.map(function (t) {
        return '<span class="info-tag ' + t.cls + '">' + t.text + '</span>';
      }).join('');
      els.tagRow.classList.remove('hidden');
    } else {
      els.tagRow.classList.add('hidden');
    }

    els.reasonList.innerHTML = res.reasons.slice(0, 3).map(function (r) {
      return '<li>' + r + '</li>';
    }).join('');

    els.foldActionBar.classList.toggle('hidden', res.verdict !== 'fold');
  }

  function renderAll() {
    renderTopBar();
    renderSlots();
    renderControls();
    renderPicker();
    renderVerdict();
    renderStats();
  }

  // ---------------------------------------------------------------------------
  // Event Wiring
  // ---------------------------------------------------------------------------
  function bindEvents() {
    els.tableSizeBtn.addEventListener('click', function () {
      const open = els.tableSizeDrawer.classList.toggle('hidden');
      els.tableSizeBtn.setAttribute('aria-expanded', String(!open));
    });

    els.mode3dBtn.addEventListener('click', function () {
      state.mode3d = !state.mode3d;
      persist();
      renderTopBar();
      showToast(state.mode3d ? '已开启 3D 立体牌桌模式' : '已切换为平面极简模式');
    });

    els.tiltBrakeToggle.addEventListener('change', function () {
      state.tiltBrake = els.tiltBrakeToggle.checked;
      persist();
      renderTopBar();
      renderVerdict();
      showToast(state.tiltBrake ? '🛡️ 上头刹车已开启：收紧门槛防冲动' : '上头刹车已关闭：恢复标准 EV 模式');
    });

    document.querySelectorAll('.card-slot').forEach(function (btn) {
      btn.addEventListener('click', function () {
        const k = btn.dataset.slot;
        if (state.slots[k] !== null) {
          state.slots[k] = null;
          state.manualTarget = k;
        } else {
          state.manualTarget = k;
        }
        state.pendingRank = null;
        state.pendingSuit = null;
        state.lastDealtSlot = null;
        renderAll();
      });
    });

    els.nextHandBtn.addEventListener('click', function () {
      resetHand('已洗牌清空，开始下一手');
    });

    els.heededFoldBtn.addEventListener('click', function () {
      state.stats.savedFolds += 1;
      persist();
      resetHand('理性 +1！本场已听劝躲坑 ' + state.stats.savedFolds + ' 次');
    });

    els.posPills.addEventListener('click', function (ev) {
      const btn = ev.target.closest('.seg-btn');
      if (!btn) return;
      state.position = btn.dataset.pos;
      persist();
      renderSlots();
      renderControls();
      renderVerdict();
    });

    els.facingPills.addEventListener('click', function (ev) {
      const btn = ev.target.closest('.seg-btn');
      if (!btn) return;
      state.preflopFacing = btn.dataset.facing;
      renderSlots();
      renderControls();
      renderVerdict();
    });

    els.ratioPills.addEventListener('click', function (ev) {
      const btn = ev.target.closest('.seg-btn');
      if (!btn) return;
      state.betMode = 'ratio';
      state.betRatio = Number(btn.dataset.ratio);
      els.exactInputs.classList.add('hidden');
      els.exactToggleBtn.textContent = '填筹码';
      renderSlots();
      renderControls();
      renderVerdict();
    });

    els.exactToggleBtn.addEventListener('click', function () {
      const showExact = els.exactInputs.classList.toggle('hidden');
      if (!showExact) {
        state.betMode = 'exact';
        els.exactToggleBtn.textContent = '用比例';
        els.potInput.focus();
      } else {
        state.betMode = 'ratio';
        els.exactToggleBtn.textContent = '填筹码';
      }
      renderSlots();
      renderControls();
      renderVerdict();
    });

    function onExactInput() {
      state.betMode = 'exact';
      state.pot = els.potInput.value;
      state.toCall = els.callInput.value;
      renderSlots();
      renderControls();
      renderVerdict();
    }
    els.potInput.addEventListener('input', onExactInput);
    els.callInput.addEventListener('input', onExactInput);

    els.oppCountPills.addEventListener('click', function (ev) {
      const btn = ev.target.closest('.seg-btn');
      if (!btn) return;
      state.activeOpponents = Number(btn.dataset.opp);
      persist();
      renderControls();
      renderVerdict();
    });

    els.oppStylePills.addEventListener('click', function (ev) {
      const btn = ev.target.closest('.seg-btn');
      if (!btn) return;
      state.oppStyle = btn.dataset.style;
      persist();
      renderControls();
      renderVerdict();
    });

    els.clearPendingBtn.addEventListener('click', function () {
      state.pendingRank = null;
      state.pendingSuit = null;
      renderPicker();
    });

    els.resetStatsBtn.addEventListener('click', function () {
      state.stats = { savedFolds: 0, brakeHits: 0, handsAnalyzed: 0 };
      persist();
      renderStats();
      showToast('本场统计已归零');
    });

    document.addEventListener('keydown', function (ev) {
      if (ev.target.tagName === 'INPUT') return;
      const k = ev.key.toUpperCase();
      if (k === 'BACKSPACE') { ev.preventDefault(); removeLastCard(); return; }
      if (k === 'ESCAPE') { resetHand('已洗牌清空，开始下一手'); return; }
      const rIdx = E.RANKS.indexOf(k === '0' ? 'T' : k);
      if (rIdx >= 0) {
        if (state.pendingSuit !== null) placeCard((rIdx << 2) | state.pendingSuit);
        else { state.pendingRank = rIdx; renderPicker(); }
        return;
      }
      const sIdx = E.SUITS.indexOf(ev.key.toLowerCase());
      if (sIdx >= 0) {
        if (state.pendingRank !== null) placeCard((state.pendingRank << 2) | sIdx);
        else { state.pendingSuit = sIdx; renderPicker(); }
      }
    });
  }

  if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost' || location.hostname === '127.0.0.1')) {
    const hadController = !!navigator.serviceWorker.controller;
    let reloaded = false;
    navigator.serviceWorker.addEventListener('controllerchange', function () {
      if (hadController && !reloaded) {
        reloaded = true;
        location.reload();
      }
    });
    navigator.serviceWorker.register('sw.js').catch(function () {});
  }

  initCardSlots3D();
  initTableSizePills();
  initRankGrid();
  init3DParallax();
  bindEvents();
  renderAll();
})();
