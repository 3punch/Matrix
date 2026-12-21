/* Matrix World Renderer — an animated, top-down campus drawn on <canvas>.
 *
 * The simulation still lives on the Python side; this file only visualises the
 * state returned by GET /api/state:
 *   - textured rooms with furniture, raised walls and doors (cached static layer)
 *   - agents that walk smoothly between tiles, bob, face their direction and
 *     show an icon for what they are doing
 *   - speech bubbles for new dialogue lines, fading footstep trails
 *   - a day/night cycle with room lights, plus rain and power-outage effects
 *   - hover tooltips for rooms and click-to-inspect agent cards
 */
(() => {
  'use strict';

  const AGENT_STYLE = {
    aria: { shirt: '#4ade80', dark: '#15803d', hair: '#3b2416', skin: '#f2c9a0' },
    sara: { shirt: '#a78bfa', dark: '#6d28d9', hair: '#1f1309', skin: '#e9b98f', long: true },
    karimi: { shirt: '#fb923c', dark: '#c2410c', hair: '#9ca3af', skin: '#d9a57b', glasses: true, tie: true },
    nima: { shirt: '#38bdf8', dark: '#0369a1', hair: '#2a1b10', skin: '#f0c49b', cap: '#0c4a6e' },
    leila: { shirt: '#f472b6', dark: '#be185d', hair: '#4a2511', skin: '#f2c9a0', long: true, glasses: true },
    reza: { shirt: '#facc15', dark: '#a16207', hair: '#111827', skin: '#d9a57b', band: '#ef4444' },
  };
  const FALLBACK_STYLES = [
    { shirt: '#38bdf8', dark: '#0369a1', hair: '#2a1b10', skin: '#f0c49b' },
    { shirt: '#f472b6', dark: '#be185d', hair: '#40220f', skin: '#e3b08a' },
    { shirt: '#facc15', dark: '#a16207', hair: '#111827', skin: '#d9a57b' },
  ];
  const FLOOR = {
    classroom: ['#2b4a73', '#284569'],
    library: ['#4a3720', '#45331d'],
    office: ['#3d2a57', '#392750'],
    cafeteria: ['#d9d4c7', '#bdb6a6'],
    yard: ['#2f6b3a', '#2a6234'],
    dorm: ['#4f2c3c', '#4a2938'],
    corridor: ['#29354d', '#253047'],
  };
  const ACTION_ICONS = {
    move_to: '🚶', eat: '🍽️', rest: '☕', sleep: '💤', study: '📖', talk_to: '💬', buy: '🛒',
    attend_class: '🎓', submit_assignment: '📝', take_exam: '✍️', office_hours: '🧑‍🏫',
  };
  const ACTION_LABELS = {
    idle: 'بیکار', move_to: 'در حال رفتن', eat: 'غذا خوردن', rest: 'استراحت', sleep: 'خواب', study: 'مطالعه',
    talk_to: 'گفت‌وگو', buy: 'خرید', attend_class: 'حضور در کلاس', submit_assignment: 'تحویل تکلیف',
    take_exam: 'امتحان', office_hours: 'مشاوره',
  };
  const NEED_LABELS = { energy: 'انرژی', hunger: 'گرسنگی', focus: 'تمرکز', social: 'اجتماع' };
  const NEED_COLORS = { energy: '#4ade80', hunger: '#fb923c', focus: '#38bdf8', social: '#a78bfa' };
  const WEATHER_WINDOW_MINUTES = 150;
  const BUBBLE_MS = 4200;
  const BUBBLE_GAP_MS = 2600;

  const clamp = (value, lo, hi) => Math.max(lo, Math.min(hi, value));
  const lerp = (a, b, t) => a + (b - a) * t;
  const ease = (t) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2);
  const minutesOf = (day, time) => {
    const [h, m] = String(time || '0:0').split(':').map(Number);
    return (Number(day) - 1) * 1440 + (h || 0) * 60 + (m || 0);
  };
  function rng(seed) {
    let s = seed >>> 0;
    return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
  }
  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }
  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  class WorldView {
    constructor(root) {
      this.root = root;
      this.root.classList.add('world-view');
      this.root.innerHTML = `
        <canvas class="world-canvas" aria-label="نقشهٔ زندهٔ دانشگاه"></canvas>
        <div class="world-hud" dir="rtl">
          <span class="hud-chip" data-hud="phase">☀️ روز</span>
          <span class="hud-chip" data-hud="weather" hidden></span>
        </div>
        <div class="world-tools" dir="rtl">
          <button type="button" data-tool="labels" class="on" title="نام اتاق‌ها">🏷️</button>
          <button type="button" data-tool="trails" class="on" title="رد پا">👣</button>
          <button type="button" data-tool="night" class="on" title="چرخهٔ روز و شب">🌙</button>
          <button type="button" data-tool="full" title="تمام‌صفحه">⛶</button>
        </div>
        <div class="world-tooltip" hidden></div>
        <div class="world-sheet-backdrop" hidden></div>
        <div class="world-card" role="dialog" aria-label="جزئیات ایجنت" tabindex="-1" hidden></div>`;
      this.canvas = root.querySelector('canvas');
      this.ctx = this.canvas.getContext('2d');
      this.tooltip = root.querySelector('.world-tooltip');
      this.card = root.querySelector('.world-card');
      this.backdrop = root.querySelector('.world-sheet-backdrop');
      this.compactQuery = window.matchMedia('(max-width: 640px), (pointer: coarse) and (max-width: 900px)');
      this.compact = this.compactQuery.matches;
      this.drag = null;
      this.hud = {
        phase: root.querySelector('[data-hud="phase"]'),
        weather: root.querySelector('[data-hud="weather"]'),
      };
      this.options = { labels: true, trails: true, night: true };
      this.state = null;
      this.worldKey = '';
      this.staticLayer = document.createElement('canvas');
      this.lightLayer = document.createElement('canvas');
      this.sprites = new Map();
      this.bubbles = [];
      this.seenEvents = new Set();
      this.firstState = true;
      this.selected = null;
      this.hover = null;
      this.rain = [];
      this.tickMs = 900;
      this.lastTickAt = performance.now();
      this.lastTick = null;
      this.bindEvents();
      this.resizeObserver = new ResizeObserver(() => this.resize());
      this.resizeObserver.observe(root);
      this.resize();
      requestAnimationFrame((t) => this.frame(t));
    }

    /* ---------- input ---------- */
    bindEvents() {
      this.canvas.addEventListener('mousemove', (event) => this.onMove(event));
      this.canvas.addEventListener('mouseleave', () => { this.hover = null; this.tooltip.hidden = true; });
      this.canvas.addEventListener('click', (event) => this.onClick(event));
      this.root.querySelectorAll('[data-tool]').forEach((button) => {
        button.addEventListener('click', () => {
          const tool = button.dataset.tool;
          if (tool === 'full') {
            if (document.fullscreenElement) document.exitFullscreen();
            else this.root.requestFullscreen?.();
            return;
          }
          this.options[tool] = !this.options[tool];
          button.classList.toggle('on', this.options[tool]);
          if (tool === 'labels') this.buildStatic();
        });
      });
      this.card.addEventListener('click', (event) => {
        if (event.target.closest('[data-close]')) { this.closeCard(); return; }
        const tab = event.target.closest('[data-agent]');
        if (tab) this.selectAgent(tab.dataset.agent);
      });
      this.backdrop.addEventListener('click', () => this.closeCard());
      document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && this.selected) this.closeCard();
      });
      const onModeChange = () => { this.compact = this.compactQuery.matches; this.applyCardMode(); };
      if (this.compactQuery.addEventListener) this.compactQuery.addEventListener('change', onModeChange);
      else this.compactQuery.addListener?.(onModeChange);
      // swipe the bottom sheet down to dismiss it
      this.card.addEventListener('pointerdown', (event) => this.dragStart(event));
      this.card.addEventListener('pointermove', (event) => this.dragMove(event));
      this.card.addEventListener('pointerup', (event) => this.dragEnd(event));
      this.card.addEventListener('pointercancel', (event) => this.dragEnd(event, true));
    }

    selectAgent(id) {
      if (!id || !this.sprites.has(id)) return;
      const opening = !this.selected;
      this.selected = id;
      this.renderCard(true);
      if (opening && this.compact) this.card.focus({ preventScroll: true });
      this.root.dispatchEvent(new CustomEvent('agentselect', { detail: { id }, bubbles: true }));
    }

    closeCard() {
      if (!this.selected) return;
      this.selected = null;
      this.drag = null;
      if (this.compact && !this.card.hidden) {
        this.card.classList.add('closing');
        this.card.style.transform = '';
        this.backdrop.classList.add('closing');
        clearTimeout(this.closeTimer);
        this.closeTimer = setTimeout(() => {
          if (this.selected) return;
          this.card.hidden = true; this.backdrop.hidden = true;
          this.card.classList.remove('closing'); this.backdrop.classList.remove('closing');
        }, 220);
      } else {
        this.card.hidden = true; this.backdrop.hidden = true;
      }
      this.lockScroll(false);
    }

    applyCardMode() {
      this.card.classList.toggle('sheet', this.compact);
      this.card.setAttribute('aria-modal', this.compact ? 'true' : 'false');
      const open = Boolean(this.selected) && !this.card.hidden;
      this.backdrop.hidden = !(this.compact && open);
      this.lockScroll(this.compact && open);
    }

    lockScroll(lock) {
      if (lock === this.scrollLocked) return;
      this.scrollLocked = lock;
      document.documentElement.classList.toggle('world-sheet-open', lock);
    }

    dragStart(event) {
      if (!this.compact || event.target.closest('button')) return;
      const body = this.card.querySelector('.wc-body');
      const onHandle = event.target.closest('[data-drag]');
      if (!onHandle && body && body.scrollTop > 0) return;
      this.drag = { id: event.pointerId, y: event.clientY, dy: 0, t: performance.now(), moved: false };
    }

    dragMove(event) {
      if (!this.drag || event.pointerId !== this.drag.id) return;
      const dy = event.clientY - this.drag.y;
      if (!this.drag.moved && Math.abs(dy) < 6) return;
      if (!this.drag.moved) { this.drag.moved = true; this.card.setPointerCapture?.(event.pointerId); this.card.classList.add('dragging'); }
      this.drag.dy = Math.max(0, dy);
      this.card.style.transform = `translateY(${this.drag.dy}px)`;
      this.backdrop.style.opacity = String(clamp(1 - this.drag.dy / 320, 0.2, 1));
      event.preventDefault();
    }

    dragEnd(event, cancelled = false) {
      if (!this.drag || event.pointerId !== this.drag.id) return;
      const { dy, t, moved } = this.drag;
      this.drag = null;
      this.card.classList.remove('dragging');
      this.backdrop.style.opacity = '';
      if (!moved) return;
      const velocity = dy / Math.max(1, performance.now() - t);
      if (!cancelled && (dy > 90 || velocity > 0.6)) this.closeCard();
      else { this.card.style.transform = ''; this.renderCard(); }
    }

    pointer(event) {
      const rect = this.canvas.getBoundingClientRect();
      return { x: event.clientX - rect.left, y: event.clientY - rect.top };
    }

    agentAt(px, py) {
      let best = null; let bestDistance = Infinity;
      for (const sprite of this.sprites.values()) {
        const dx = px - sprite.sx; const dy = py - (sprite.sy - this.T * 0.25);
        const distance = Math.hypot(dx, dy);
        if (distance < Math.max(this.T * 0.6, this.compact ? 24 : 14) && distance < bestDistance) { best = sprite; bestDistance = distance; }
      }
      return best;
    }

    onMove(event) {
      if (!this.state) return;
      const p = this.pointer(event);
      const sprite = this.agentAt(p.x, p.y);
      const tx = Math.floor((p.x - this.ox) / this.T); const ty = Math.floor((p.y - this.oy) / this.T);
      this.canvas.style.cursor = sprite ? 'pointer' : 'default';
      let html = '';
      if (sprite) {
        html = `<b>${escapeHtml(sprite.agent.name)}</b><span>${escapeHtml(this.actionLabel(sprite.agent))}</span>`;
      } else {
        const location = this.locationAt(tx, ty);
        if (location) {
          const count = this.state.agents.filter((agent) => agent.location?.id === location.id).length;
          html = `<b>${escapeHtml(location.name)}</b><span>${count ? `${count} نفر حاضر` : 'خالی'}</span>`;
        }
      }
      if (!html) { this.tooltip.hidden = true; return; }
      this.tooltip.innerHTML = html;
      this.tooltip.hidden = false;
      const width = this.root.clientWidth;
      this.tooltip.style.left = `${clamp(p.x + 14, 4, width - 170)}px`;
      this.tooltip.style.top = `${p.y + 16}px`;
    }

    onClick(event) {
      const p = this.pointer(event);
      const sprite = this.agentAt(p.x, p.y);
      if (sprite) this.selectAgent(sprite.id);
      else this.closeCard();
    }

    locationAt(x, y) {
      if (!this.state) return null;
      const tile = this.tile(x, y);
      if (!tile || !tile.location) return null;
      return this.state.world.locations.find((item) => item.id === tile.location) || null;
    }

    tile(x, y) {
      if (!this.state) return null;
      const { width, height } = this.state.world;
      if (x < 0 || y < 0 || x >= width || y >= height) return null;
      return this.tiles[y * width + x];
    }

    /* ---------- layout ---------- */
    resize() {
      const width = Math.max(320, this.root.clientWidth);
      const cols = this.state?.world.width || 20; const rows = this.state?.world.height || 10;
      const fullscreen = document.fullscreenElement === this.root;
      const maxHeight = fullscreen ? window.innerHeight : Infinity;
      this.T = Math.max(14, Math.floor(Math.min(width / cols, maxHeight / rows)));
      this.cssW = width; this.cssH = this.T * rows;
      this.ox = Math.floor((width - this.T * cols) / 2); this.oy = 0;
      this.dpr = Math.min(window.devicePixelRatio || 1, 2);
      for (const canvas of [this.canvas, this.staticLayer, this.lightLayer]) {
        canvas.width = Math.round(this.cssW * this.dpr);
        canvas.height = Math.round(this.cssH * this.dpr);
      }
      this.canvas.style.height = `${this.cssH}px`;
      this.buildStatic();
      for (const sprite of this.sprites.values()) this.placeSprite(sprite, 1);
    }

    /* ---------- state updates ---------- */
    update(state) {
      const key = `${state.world.width}x${state.world.height}:${state.world.locations.map((l) => l.id).join(',')}`;
      this.state = state;
      this.tiles = state.world.tiles;
      if (key !== this.worldKey) { this.worldKey = key; this.resize(); }

      const now = performance.now();
      if (this.lastTick !== null && state.clock.tick !== this.lastTick) {
        const delta = now - this.lastTickAt;
        if (state.clock.tick > this.lastTick && delta > 120) this.tickMs = clamp(delta * 0.85, 200, 1500);
        this.lastTickAt = now;
      }
      const reset = this.lastTick !== null && state.clock.tick < this.lastTick;
      const jump = this.lastTick !== null && state.clock.tick - this.lastTick > 3;
      this.lastTick = state.clock.tick;

      const ids = new Set();
      state.agents.forEach((agent, index) => {
        ids.add(agent.id);
        let sprite = this.sprites.get(agent.id);
        if (!sprite) {
          sprite = { id: agent.id, agent, style: AGENT_STYLE[agent.id] || FALLBACK_STYLES[index % FALLBACK_STYLES.length],
            fromX: agent.position.x, fromY: agent.position.y, toX: agent.position.x, toY: agent.position.y,
            start: now, facing: 1, trail: [], phase: index * 1.7 };
          this.sprites.set(agent.id, sprite);
          this.placeSprite(sprite, 1);
        }
        sprite.agent = agent;
        if (agent.position.x !== sprite.toX || agent.position.y !== sprite.toY) {
          const current = this.spriteTile(sprite, now);
          if (reset || jump) {
            sprite.trail = [];
            sprite.fromX = agent.position.x; sprite.fromY = agent.position.y;
          } else {
            sprite.trail.push({ x: sprite.toX, y: sprite.toY, at: now });
            if (sprite.trail.length > 14) sprite.trail.shift();
            sprite.fromX = current.x; sprite.fromY = current.y;
          }
          const dx = agent.position.x - sprite.fromX;
          if (Math.abs(dx) > 0.01) sprite.facing = dx > 0 ? 1 : -1;
          sprite.toX = agent.position.x; sprite.toY = agent.position.y; sprite.start = now;
        }
      });
      for (const id of [...this.sprites.keys()]) if (!ids.has(id)) this.sprites.delete(id);
      if (reset) { this.bubbles = []; this.seenEvents.clear(); }

      this.collectBubbles(state, now);
      this.updateWeather(state);
      this.updateHud(state);
      if (this.selected && !this.sprites.has(this.selected)) this.selected = null;
      this.renderCard();
      this.firstState = false;
    }

    collectBubbles(state, now) {
      const current = minutesOf(state.clock.day, state.clock.time);
      for (const event of state.events) {
        const key = `${event.day}|${event.time}|${event.kind}|${event.agent}|${event.message}`;
        if (this.seenEvents.has(key)) continue;
        this.seenEvents.add(key);
        if (!event.agent) continue;
        const fresh = current - minutesOf(event.day, event.time) <= state.clock.minutes_per_tick;
        if (!fresh) continue;
        let text = null; let tone = 'speech';
        if (event.kind === 'dialogue') {
          const index = event.message.indexOf(':');
          text = index >= 0 ? event.message.slice(index + 1).trim() : event.message;
        } else if (event.kind === 'purchase' || event.kind === 'academic' || event.kind === 'reflection') {
          text = event.message; tone = 'thought';
        }
        if (!text) continue;
        // dialogue lines play one after another so a conversation reads like a back-and-forth
        const last = this.bubbles.length ? this.bubbles[this.bubbles.length - 1].start : -Infinity;
        const startAt = Math.max(now, last + BUBBLE_GAP_MS);
        this.bubbles.push({ agent: event.agent, text, tone, start: startAt });
      }
      if (this.seenEvents.size > 600) this.seenEvents = new Set([...this.seenEvents].slice(-300));
      this.bubbles = this.bubbles.filter((bubble) => now - bubble.start < BUBBLE_MS).slice(-12);
    }

    updateWeather(state) {
      const current = minutesOf(state.clock.day, state.clock.time);
      const recent = (state.analysis?.world_events || []).filter((item) => current - minutesOf(item.day, item.time) <= WEATHER_WINDOW_MINUTES && current >= minutesOf(item.day, item.time));
      const types = new Set(recent.map((item) => item.type || item.event_type || item.id));
      for (const event of state.events) {
        if (event.kind === 'random_event' && event.event_type && current - minutesOf(event.day, event.time) <= WEATHER_WINDOW_MINUTES) types.add(event.event_type);
      }
      this.raining = types.has('rain');
      this.outage = types.has('power_outage');
      this.fair = types.has('club_fair');
      this.special = types.has('cafeteria_special');
      if (this.raining && this.rain.length === 0) {
        const random = rng(7);
        this.rain = Array.from({ length: 140 }, () => ({ x: random(), y: random(), s: 0.6 + random() * 0.6 }));
      }
      if (!this.raining) this.rain = [];
    }

    phase(state) {
      const [h, m] = state.clock.time.split(':').map(Number);
      const hour = h + m / 60;
      // darkness 0 (noon) .. 1 (midnight)
      let dark;
      if (hour >= 7 && hour < 17.5) dark = 0;
      else if (hour >= 17.5 && hour < 20) dark = (hour - 17.5) / 2.5;
      else if (hour >= 5 && hour < 7) dark = 1 - (hour - 5) / 2;
      else dark = 1;
      const dusk = hour >= 16.5 && hour < 20 ? 1 - Math.abs(hour - 18.3) / 1.8 : hour >= 5 && hour < 7.5 ? 1 - Math.abs(hour - 6.2) / 1.3 : 0;
      return { hour, dark: clamp(dark, 0, 1), dusk: clamp(dusk, 0, 1) };
    }

    updateHud(state) {
      const { hour, dark } = this.phase(state);
      let label = '☀️ روز';
      if (dark > 0.85) label = '🌙 شب';
      else if (dark > 0.05) label = hour < 12 ? '🌅 سپیده‌دم' : '🌇 غروب';
      this.hud.phase.textContent = `${label} · ${state.clock.time}`;
      const weather = [];
      if (this.raining) weather.push('🌧️ باران');
      if (this.outage) weather.push('⚡ قطع برق');
      if (this.fair) weather.push('🎪 نمایشگاه باشگاه‌ها');
      if (this.special) weather.push('🍲 غذای ویژه');
      this.hud.weather.hidden = !weather.length;
      this.hud.weather.textContent = weather.join(' · ');
    }

    actionLabel(agent) {
      const kind = agent.active_action?.kind || agent.current_action || 'idle';
      let text = ACTION_LABELS[kind] || kind;
      if (kind === 'move_to' && agent.active_action?.target) {
        const target = this.state.world.locations.find((item) => item.id === agent.active_action.target);
        text += ` → ${target ? target.name : agent.active_action.target}`;
      }
      if (agent.conversation_partner) {
        const partner = this.state.agents.find((item) => item.id === agent.conversation_partner);
        text = `گفت‌وگو با ${partner ? partner.name : agent.conversation_partner}`;
      }
      return text;
    }

    renderCard(force = false) {
      if (!this.selected || !this.state) {
        if (!this.card.classList.contains('closing')) { this.card.hidden = true; this.backdrop.hidden = true; }
        this.lockScroll(false);
        return;
      }
      if (this.drag && this.drag.moved && !force) return; // don't rebuild mid-swipe
      const agent = this.state.agents.find((item) => item.id === this.selected);
      if (!agent) { this.closeCard(); return; }
      clearTimeout(this.closeTimer);
      this.card.classList.remove('closing'); this.backdrop.classList.remove('closing');
      const scrollTop = this.card.querySelector('.wc-body')?.scrollTop || 0;
      const style = this.sprites.get(agent.id)?.style || FALLBACK_STYLES[0];
      const needs = Object.entries(agent.needs).map(([key, value]) => `
        <div class="wc-need"><span>${NEED_LABELS[key] || key}</span><i><b style="width:${clamp(value, 0, 100)}%;background:${NEED_COLORS[key] || '#94a3b8'}"></b></i><em>${value}</em></div>`).join('');
      const relations = Object.entries(agent.relationships || {}).map(([id, rel]) => {
        const other = this.state.agents.find((item) => item.id === id);
        return other ? `<span>${escapeHtml(other.name)}: ${escapeHtml(rel.label)} (${rel.affinity})</span>` : '';
      }).join('');
      const tabs = this.state.agents.length > 1 ? `<div class="wc-tabs" role="tablist">${this.state.agents.map((item) => {
        const tabStyle = this.sprites.get(item.id)?.style || FALLBACK_STYLES[0];
        return `<button type="button" role="tab" data-agent="${escapeHtml(item.id)}" aria-selected="${item.id === agent.id}" class="${item.id === agent.id ? 'active' : ''}" style="--agent:${tabStyle.shirt}"><i></i>${escapeHtml(item.name)}</button>`;
      }).join('')}</div>` : '';
      this.card.innerHTML = `
        <div class="wc-handle" data-drag aria-hidden="true"><span></span></div>
        <button type="button" class="wc-close" data-close aria-label="بستن">×</button>
        ${tabs}
        <div class="wc-body">
        <div class="wc-head"><span class="wc-avatar" style="background:${style.shirt}">${escapeHtml(agent.marker)}</span>
          <div><b>${escapeHtml(agent.name)} <small>${escapeHtml(agent.display_name)}</small></b><small>${escapeHtml(agent.role)}</small></div></div>
        <div class="wc-now">${ACTION_ICONS[agent.active_action?.kind || agent.current_action] || '•'} ${escapeHtml(this.actionLabel(agent))}<small>${escapeHtml(agent.location?.name || '')}</small></div>
        <div class="wc-needs">${needs}</div>
        <div class="wc-meta"><span>🎯 ${escapeHtml(agent.goal || '')}</span>${agent.money != null ? `<span>💰 ${agent.money}</span>` : ''}${(agent.traits || []).map((t) => `<span>${escapeHtml(t)}</span>`).join('')}</div>
        ${relations ? `<div class="wc-meta">${relations}</div>` : ''}
        </div>`;
      const body = this.card.querySelector('.wc-body');
      if (body) body.scrollTop = scrollTop;
      this.card.style.setProperty('--agent', style.shirt);
      this.card.hidden = false;
      this.applyCardMode();
    }

    /* ---------- sprite motion ---------- */
    spriteTile(sprite, now) {
      const t = clamp((now - sprite.start) / this.tickMs, 0, 1);
      const k = ease(t);
      return { x: lerp(sprite.fromX, sprite.toX, k), y: lerp(sprite.fromY, sprite.toY, k), t };
    }

    placeSprite(sprite, t) {
      const x = t >= 1 ? sprite.toX : sprite.fromX; const y = t >= 1 ? sprite.toY : sprite.fromY;
      sprite.sx = this.ox + (x + 0.5) * this.T; sprite.sy = this.oy + (y + 0.78) * this.T;
    }

    /* ---------- static layer (floors, walls, furniture) ---------- */
    buildStatic() {
      if (!this.state || !this.T) return;
      const ctx = this.staticLayer.getContext('2d');
      ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      ctx.clearRect(0, 0, this.cssW, this.cssH);
      ctx.fillStyle = '#060b16';
      ctx.fillRect(0, 0, this.cssW, this.cssH);
      const { width, height } = this.state.world;
      const T = this.T; const random = rng(1337);
      for (let y = 0; y < height; y += 1) {
        for (let x = 0; x < width; x += 1) this.drawFloor(ctx, this.tile(x, y), x, y, random);
      }
      for (const location of this.state.world.locations) this.drawFurniture(ctx, location, random);
      for (let y = 0; y < height; y += 1) {
        for (let x = 0; x < width; x += 1) {
          const tile = this.tile(x, y);
          if (tile.kind === 'wall') this.drawWall(ctx, x, y);
          else if (tile.door) this.drawDoor(ctx, x, y);
        }
      }
      if (this.options.labels && T >= 24) {
        for (const location of this.state.world.locations) {
          if (location.kind === 'corridor') continue;
          const [left, top, right] = location.bounds;
          const cx = this.ox + ((left + right + 1) / 2) * T; const cy = this.oy + top * T + T * 0.5;
          ctx.font = `700 ${Math.max(9, T * 0.3)}px Tahoma, Arial, sans-serif`;
          ctx.direction = 'rtl'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
          const w = ctx.measureText(location.name).width + T * 0.5;
          roundRect(ctx, cx - w / 2, cy - T * 0.22, w, T * 0.44, T * 0.2);
          ctx.fillStyle = 'rgba(6,11,22,.72)'; ctx.fill();
          ctx.fillStyle = '#e8eefb'; ctx.fillText(location.name, cx, cy + 1);
        }
      }
    }

    tileRect(x, y) { return [this.ox + x * this.T, this.oy + y * this.T, this.T, this.T]; }

    drawFloor(ctx, tile, x, y, random) {
      const [px, py, T] = this.tileRect(x, y);
      if (tile.kind === 'wall') { ctx.fillStyle = '#1b2538'; ctx.fillRect(px, py, T, T); return; }
      const [a, b] = FLOOR[tile.kind] || ['#334155', '#2b3648'];
      const checker = (x + y) % 2 === 0;
      ctx.fillStyle = checker ? a : b;
      ctx.fillRect(px, py, T, T);
      ctx.save();
      ctx.beginPath(); ctx.rect(px, py, T, T); ctx.clip();
      if (tile.kind === 'classroom' || tile.kind === 'library' || tile.kind === 'office') {
        // wooden planks
        ctx.strokeStyle = 'rgba(0,0,0,.18)'; ctx.lineWidth = 1;
        for (let i = 1; i < 4; i += 1) { ctx.beginPath(); ctx.moveTo(px, py + (T * i) / 4); ctx.lineTo(px + T, py + (T * i) / 4); ctx.stroke(); }
        const off = ((x * 7 + y * 3) % 4) / 4;
        ctx.beginPath(); ctx.moveTo(px + T * off, py); ctx.lineTo(px + T * off, py + T / 4); ctx.stroke();
      } else if (tile.kind === 'yard') {
        for (let i = 0; i < 9; i += 1) {
          ctx.fillStyle = random() > 0.5 ? 'rgba(134,239,172,.22)' : 'rgba(20,83,45,.35)';
          ctx.fillRect(px + random() * T, py + random() * T, 2, 3);
        }
        if (random() > 0.82) { ctx.fillStyle = random() > 0.5 ? '#fde047' : '#f9a8d4'; ctx.beginPath(); ctx.arc(px + random() * T, py + random() * T, 1.6, 0, Math.PI * 2); ctx.fill(); }
      } else if (tile.kind === 'corridor') {
        ctx.strokeStyle = 'rgba(148,163,184,.12)';
        ctx.strokeRect(px + 0.5, py + 0.5, T - 1, T - 1);
        ctx.fillStyle = 'rgba(255,255,255,.035)'; ctx.fillRect(px, py, T, T * 0.45);
      } else if (tile.kind === 'dorm') {
        ctx.fillStyle = 'rgba(255,255,255,.04)';
        for (let i = 0; i < T; i += 4) ctx.fillRect(px + i, py, 1, T);
      } else if (tile.kind === 'cafeteria') {
        ctx.strokeStyle = 'rgba(0,0,0,.08)'; ctx.strokeRect(px + 0.5, py + 0.5, T - 1, T - 1);
      }
      ctx.restore();
    }

    drawWall(ctx, x, y) {
      const [px, py, T] = this.tileRect(x, y);
      const below = this.tile(x, y + 1);
      ctx.fillStyle = '#2a3650'; ctx.fillRect(px, py, T, T);
      ctx.fillStyle = '#34425f'; ctx.fillRect(px, py, T, T * 0.62);
      ctx.fillStyle = 'rgba(255,255,255,.05)'; ctx.fillRect(px, py, T, 2);
      if (below && below.kind !== 'wall') {
        // front face of the wall, facing the room below it
        const grad = ctx.createLinearGradient(0, py + T * 0.62, 0, py + T);
        grad.addColorStop(0, '#1d273b'); grad.addColorStop(1, '#141c2c');
        ctx.fillStyle = grad; ctx.fillRect(px, py + T * 0.62, T, T * 0.38);
        ctx.fillStyle = 'rgba(0,0,0,.35)'; ctx.fillRect(px, py + T, T, 3);
        // windows on the outer north wall
        if (y === 0 && x % 2 === 1) {
          ctx.fillStyle = '#7dd3fc55'; ctx.fillRect(px + T * 0.25, py + T * 0.12, T * 0.5, T * 0.36);
          ctx.strokeStyle = '#94a3b8'; ctx.lineWidth = 1; ctx.strokeRect(px + T * 0.25, py + T * 0.12, T * 0.5, T * 0.36);
        }
      }
    }

    drawDoor(ctx, x, y) {
      const [px, py, T] = this.tileRect(x, y);
      ctx.fillStyle = '#6b4f2f'; ctx.fillRect(px + T * 0.12, py, T * 0.76, T);
      ctx.fillStyle = '#8a6a43'; ctx.fillRect(px + T * 0.18, py + T * 0.05, T * 0.64, T * 0.9);
      ctx.fillStyle = '#facc15'; ctx.beginPath(); ctx.arc(px + T * 0.7, py + T * 0.55, Math.max(1.5, T * 0.05), 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = 'rgba(250,204,21,.18)'; ctx.fillRect(px, py + T - 3, T, 3);
    }

    interior(location) {
      const cells = [];
      const [left, top, right, bottom] = location.bounds;
      for (let y = top; y <= bottom; y += 1) for (let x = left; x <= right; x += 1) {
        const tile = this.tile(x, y);
        if (tile && tile.kind !== 'wall' && !tile.door && tile.location === location.id) cells.push({ x, y });
      }
      return cells;
    }

    drawFurniture(ctx, location, random) {
      const T = this.T; const cells = this.interior(location);
      if (!cells.length) return;
      const minY = Math.min(...cells.map((c) => c.y)); const maxY = Math.max(...cells.map((c) => c.y));
      const minX = Math.min(...cells.map((c) => c.x)); const maxX = Math.max(...cells.map((c) => c.x));
      const X = (x) => this.ox + x * T; const Y = (y) => this.oy + y * T;
      const shadow = (x, y, w, h) => { ctx.fillStyle = 'rgba(0,0,0,.28)'; roundRect(ctx, x + 2, y + 3, w, h, 3); ctx.fill(); };
      switch (location.kind) {
        case 'classroom': {
          // blackboard on the back wall
          const bx = X(minX) + T * 0.2; const bw = (maxX - minX + 1) * T - T * 0.4;
          ctx.fillStyle = '#6b4f2f'; ctx.fillRect(bx - 2, Y(minY) - T * 0.42, bw + 4, T * 0.4);
          ctx.fillStyle = '#14532d'; ctx.fillRect(bx, Y(minY) - T * 0.38, bw, T * 0.32);
          ctx.strokeStyle = 'rgba(255,255,255,.55)'; ctx.lineWidth = 1;
          ctx.beginPath(); ctx.moveTo(bx + T * 0.3, Y(minY) - T * 0.25); ctx.lineTo(bx + T * 0.9, Y(minY) - T * 0.25);
          ctx.moveTo(bx + T * 0.3, Y(minY) - T * 0.15); ctx.lineTo(bx + T * 1.4, Y(minY) - T * 0.15); ctx.stroke();
          ctx.font = `${Math.max(7, T * 0.2)}px monospace`; ctx.fillStyle = 'rgba(255,255,255,.7)'; ctx.textAlign = 'right'; ctx.direction = 'ltr';
          ctx.fillText(location.label === '101' ? '∫ x² dx' : 'print()', bx + bw - T * 0.2, Y(minY) - T * 0.14);
          // teacher desk + student desks
          const cx = X((minX + maxX + 1) / 2);
          shadow(cx - T * 0.45, Y(minY) + T * 0.1, T * 0.9, T * 0.28);
          ctx.fillStyle = '#8b5e34'; roundRect(ctx, cx - T * 0.45, Y(minY) + T * 0.1, T * 0.9, T * 0.28, 3); ctx.fill();
          for (const cell of cells.filter((c) => c.y > minY)) {
            const dx = X(cell.x) + T * 0.18; const dy = Y(cell.y) + T * 0.08;
            shadow(dx, dy, T * 0.64, T * 0.3);
            ctx.fillStyle = '#c08a52'; roundRect(ctx, dx, dy, T * 0.64, T * 0.3, 2); ctx.fill();
            ctx.fillStyle = '#e5e7eb'; ctx.fillRect(dx + T * 0.12, dy + T * 0.06, T * 0.22, T * 0.15);
          }
          break;
        }
        case 'library': {
          const colors = ['#ef4444', '#3b82f6', '#22c55e', '#eab308', '#a855f7', '#f97316', '#14b8a6'];
          for (let x = minX; x <= maxX; x += 1) {
            const sx = X(x) + 1; const sy = Y(minY) - T * 0.45;
            ctx.fillStyle = '#5b3a1e'; ctx.fillRect(sx, sy, T - 2, T * 0.45);
            for (let row = 0; row < 2; row += 1) {
              let bx = sx + 2;
              while (bx < sx + T - 4) {
                const w = 2 + random() * 3;
                ctx.fillStyle = colors[Math.floor(random() * colors.length)];
                ctx.fillRect(bx, sy + 2 + row * T * 0.21, w, T * 0.18);
                bx += w + 0.8;
              }
            }
          }
          const tx = X(minX) + T * 0.7; const tw = (maxX - minX + 1) * T - T * 1.4; const ty = Y(maxY) + T * 0.05;
          shadow(tx, ty, tw, T * 0.36);
          ctx.fillStyle = '#7c4a22'; roundRect(ctx, tx, ty, tw, T * 0.36, 4); ctx.fill();
          ctx.fillStyle = '#fde68a'; ctx.beginPath(); ctx.arc(tx + tw * 0.5, ty + T * 0.18, T * 0.08, 0, Math.PI * 2); ctx.fill();
          ctx.fillStyle = '#f8fafc'; ctx.fillRect(tx + T * 0.2, ty + T * 0.1, T * 0.25, T * 0.16);
          break;
        }
        case 'office': {
          const rx = X(minX) + T * 0.3; const ry = Y(minY) + T * 0.25;
          ctx.fillStyle = 'rgba(244,114,182,.18)'; roundRect(ctx, rx, ry, (maxX - minX + 1) * T - T * 0.6, (maxY - minY + 1) * T - T * 0.5, 6); ctx.fill();
          const dx = X(maxX) - T * 0.9; const dy = Y(minY) + T * 0.05;
          shadow(dx, dy, T * 1.5, T * 0.4);
          ctx.fillStyle = '#5b3a1e'; roundRect(ctx, dx, dy, T * 1.5, T * 0.4, 3); ctx.fill();
          ctx.fillStyle = '#0f172a'; ctx.fillRect(dx + T * 0.3, dy + T * 0.06, T * 0.42, T * 0.26);
          ctx.fillStyle = '#38bdf8'; ctx.fillRect(dx + T * 0.33, dy + T * 0.09, T * 0.36, T * 0.18);
          this.plant(ctx, X(minX) + T * 0.3, Y(minY) + T * 0.3);
          break;
        }
        case 'cafeteria': {
          const cx = X(minX) + T * 0.15; const cw = (maxX - minX + 1) * T - T * 0.3;
          ctx.fillStyle = '#9ca3af'; ctx.fillRect(cx, Y(minY) - T * 0.05, cw, T * 0.32);
          ctx.fillStyle = '#e5e7eb'; ctx.fillRect(cx, Y(minY) - T * 0.05, cw, T * 0.08);
          for (let i = 0; i < 4; i += 1) { ctx.fillStyle = ['#f97316', '#facc15', '#84cc16', '#ef4444'][i]; ctx.beginPath(); ctx.arc(cx + T * (0.5 + i * 0.7), Y(minY) + T * 0.12, T * 0.09, 0, Math.PI * 2); ctx.fill(); }
          for (const [tx, ty] of [[minX + 0.5, maxY + 0.45], [maxX - 0.5, maxY + 0.45]]) {
            const px = X(tx) + T * 0.5; const py = Y(ty);
            ctx.fillStyle = 'rgba(0,0,0,.25)'; ctx.beginPath(); ctx.ellipse(px + 2, py + 3, T * 0.38, T * 0.26, 0, 0, Math.PI * 2); ctx.fill();
            ctx.fillStyle = '#b45309'; ctx.beginPath(); ctx.ellipse(px, py, T * 0.38, T * 0.26, 0, 0, Math.PI * 2); ctx.fill();
            ctx.fillStyle = '#fbbf24'; ctx.beginPath(); ctx.ellipse(px, py - 1, T * 0.3, T * 0.19, 0, 0, Math.PI * 2); ctx.fill();
            for (const sx of [-0.55, 0.55]) { ctx.fillStyle = '#ef4444'; ctx.beginPath(); ctx.arc(px + T * sx, py, T * 0.1, 0, Math.PI * 2); ctx.fill(); }
          }
          break;
        }
        case 'yard': {
          const px = X((minX + maxX + 1) / 2); const py = Y((minY + maxY + 1) / 2) + T * 0.1;
          ctx.fillStyle = '#a8a29e'; ctx.fillRect(px - T * 0.25, Y(minY), T * 0.5, (maxY - minY + 1) * T);
          ctx.fillStyle = 'rgba(0,0,0,.25)'; ctx.beginPath(); ctx.arc(px + 2, py + 3, T * 0.55, 0, Math.PI * 2); ctx.fill();
          ctx.fillStyle = '#78716c'; ctx.beginPath(); ctx.arc(px, py, T * 0.55, 0, Math.PI * 2); ctx.fill();
          ctx.fillStyle = '#38bdf8'; ctx.beginPath(); ctx.arc(px, py, T * 0.42, 0, Math.PI * 2); ctx.fill();
          ctx.fillStyle = '#e0f2fe'; ctx.beginPath(); ctx.arc(px, py, T * 0.1, 0, Math.PI * 2); ctx.fill();
          this.fountain = { x: px, y: py };
          this.tree(ctx, X(minX) + T * 0.55, Y(minY) + T * 0.5);
          this.tree(ctx, X(maxX) + T * 0.45, Y(maxY) + T * 0.35);
          this.tree(ctx, X(maxX) + T * 0.4, Y(minY) + T * 0.55, 0.8);
          ctx.fillStyle = '#7c4a22'; ctx.fillRect(X(minX) + T * 0.2, Y(maxY) + T * 0.45, T * 1.1, T * 0.18);
          ctx.fillStyle = '#5b3a1e'; ctx.fillRect(X(minX) + T * 0.2, Y(maxY) + T * 0.63, T * 1.1, T * 0.06);
          break;
        }
        case 'dorm': {
          const beds = cells.filter((c) => c.y === maxY && (c.x - minX) % 2 === 0);
          for (const cell of beds) {
            const bx = X(cell.x) + T * 0.15; const by = Y(cell.y) - T * 0.05;
            shadow(bx, by, T * 0.7, T * 0.95);
            ctx.fillStyle = '#e2e8f0'; roundRect(ctx, bx, by, T * 0.7, T * 0.95, 4); ctx.fill();
            ctx.fillStyle = ['#60a5fa', '#f472b6', '#34d399', '#fbbf24'][(cell.x - minX) / 2 % 4]; roundRect(ctx, bx, by + T * 0.35, T * 0.7, T * 0.6, 4); ctx.fill();
            ctx.fillStyle = '#fff'; roundRect(ctx, bx + T * 0.1, by + T * 0.07, T * 0.5, T * 0.2, 3); ctx.fill();
          }
          ctx.fillStyle = 'rgba(251,191,36,.12)'; roundRect(ctx, X(minX) + T * 0.4, Y(minY) + T * 0.2, T * 1.8, T * 0.7, 8); ctx.fill();
          this.plant(ctx, X(maxX) + T * 0.6, Y(minY) + T * 0.3);
          break;
        }
        case 'corridor': {
          this.plant(ctx, X(minX) + T * 0.5, Y(minY) + T * 0.35);
          this.plant(ctx, X(maxX) + T * 0.5, Y(minY) + T * 0.35);
          const nx = X(Math.floor((minX + maxX) / 2) - 1); const ny = Y(maxY) + T * 0.62;
          ctx.fillStyle = '#7c4a22'; ctx.fillRect(nx, ny, T * 2, T * 0.32);
          ctx.fillStyle = '#fef3c7'; ctx.fillRect(nx + T * 0.15, ny + T * 0.06, T * 0.5, T * 0.2);
          ctx.fillStyle = '#bfdbfe'; ctx.fillRect(nx + T * 0.8, ny + T * 0.05, T * 0.45, T * 0.22);
          ctx.fillStyle = '#fecaca'; ctx.fillRect(nx + T * 1.4, ny + T * 0.07, T * 0.45, T * 0.18);
          break;
        }
        default: break;
      }
    }

    plant(ctx, x, y) {
      const T = this.T;
      ctx.fillStyle = 'rgba(0,0,0,.25)'; ctx.beginPath(); ctx.ellipse(x + 2, y + T * 0.2, T * 0.17, T * 0.07, 0, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = '#b45309'; ctx.fillRect(x - T * 0.12, y, T * 0.24, T * 0.2);
      ctx.fillStyle = '#22c55e';
      for (const [dx, dy, r] of [[0, -0.12, 0.16], [-0.12, -0.02, 0.12], [0.12, -0.02, 0.12]]) { ctx.beginPath(); ctx.arc(x + T * dx, y + T * dy, T * r, 0, Math.PI * 2); ctx.fill(); }
    }

    tree(ctx, x, y, scale = 1) {
      const T = this.T * scale;
      ctx.fillStyle = 'rgba(0,0,0,.3)'; ctx.beginPath(); ctx.ellipse(x + T * 0.12, y + T * 0.25, T * 0.45, T * 0.2, 0, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = '#78350f'; ctx.fillRect(x - T * 0.06, y, T * 0.12, T * 0.25);
      for (const [dx, dy, r, c] of [[0, -0.2, 0.38, '#166534'], [-0.18, -0.05, 0.26, '#15803d'], [0.18, -0.08, 0.26, '#16a34a'], [0.02, -0.32, 0.2, '#22c55e']]) {
        ctx.fillStyle = c; ctx.beginPath(); ctx.arc(x + T * dx, y + T * dy, T * r, 0, Math.PI * 2); ctx.fill();
      }
    }

    /* ---------- per-frame drawing ---------- */
    frame(now) {
      requestAnimationFrame((t) => this.frame(t));
      if (!this.state || !this.T) return;
      const ctx = this.ctx;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
      ctx.drawImage(this.staticLayer, 0, 0);
      ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      const T = this.T;

      // fountain shimmer
      if (this.fountain) {
        ctx.strokeStyle = 'rgba(224,242,254,.55)'; ctx.lineWidth = 1;
        const r = ((now / 900) % 1) * T * 0.38;
        ctx.globalAlpha = 1 - r / (T * 0.38);
        ctx.beginPath(); ctx.arc(this.fountain.x, this.fountain.y, r, 0, Math.PI * 2); ctx.stroke();
        ctx.globalAlpha = 1;
      }

      // occupancy glow per room
      for (const location of this.state.world.locations) {
        if (location.kind === 'corridor') continue;
        const count = this.state.agents.filter((agent) => agent.location?.id === location.id).length;
        if (!count) continue;
        const [left, top, right, bottom] = location.bounds;
        ctx.strokeStyle = `rgba(250,204,21,${0.25 + 0.15 * Math.sin(now / 500)})`; ctx.lineWidth = 2;
        roundRect(ctx, this.ox + left * T + 3, this.oy + top * T + 3, (right - left + 1) * T - 6, (bottom - top + 1) * T - 6, 6); ctx.stroke();
      }

      // update sprite positions
      const sprites = [...this.sprites.values()];
      for (const sprite of sprites) {
        const pos = this.spriteTile(sprite, now);
        sprite.moving = pos.t < 1 && (sprite.fromX !== sprite.toX || sprite.fromY !== sprite.toY);
        sprite.sx = this.ox + (pos.x + 0.5) * T; sprite.sy = this.oy + (pos.y + 0.78) * T;
      }
      // agents sharing a tile are spread out a little
      const groups = new Map();
      for (const sprite of sprites) {
        if (sprite.moving) continue;
        const key = `${sprite.toX},${sprite.toY}`;
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(sprite);
      }
      for (const group of groups.values()) {
        if (group.length < 2) continue;
        group.forEach((sprite, i) => { sprite.sx += (i - (group.length - 1) / 2) * T * 0.42; });
      }

      if (this.options.trails) this.drawTrails(ctx, sprites, now);
      // conversation links
      for (const sprite of sprites) {
        const partner = sprite.agent.conversation_partner && this.sprites.get(sprite.agent.conversation_partner);
        if (!partner || sprite.id > partner.id) continue;
        ctx.save(); ctx.setLineDash([4, 4]); ctx.lineDashOffset = -now / 60;
        ctx.strokeStyle = 'rgba(250,250,250,.6)'; ctx.lineWidth = 1.5;
        ctx.beginPath(); ctx.moveTo(sprite.sx, sprite.sy - T * 0.4); ctx.lineTo(partner.sx, partner.sy - T * 0.4); ctx.stroke();
        ctx.restore();
      }
      sprites.sort((a, b) => a.sy - b.sy);
      for (const sprite of sprites) this.drawAgent(ctx, sprite, now);

      if (this.raining) this.drawRain(ctx, now);
      this.drawLighting(ctx, sprites, now);
      this.placedTags = [];
      for (const sprite of sprites) this.drawAgentOverlay(ctx, sprite, now);
      this.drawBubbles(ctx, now);
    }

    drawTrails(ctx, sprites, now) {
      const T = this.T;
      for (const sprite of sprites) {
        for (const step of sprite.trail) {
          const age = (now - step.at) / 9000;
          if (age >= 1) continue;
          ctx.fillStyle = sprite.style.shirt;
          ctx.globalAlpha = 0.35 * (1 - age);
          ctx.beginPath(); ctx.arc(this.ox + (step.x + 0.5) * T, this.oy + (step.y + 0.7) * T, T * 0.07, 0, Math.PI * 2); ctx.fill();
        }
        sprite.trail = sprite.trail.filter((step) => now - step.at < 9000);
      }
      ctx.globalAlpha = 1;
    }

    drawAgent(ctx, sprite, now) {
      const T = this.T; const s = sprite.style; const agent = sprite.agent;
      const sleeping = (agent.active_action?.kind || agent.current_action) === 'sleep';
      const bob = sprite.moving ? Math.abs(Math.sin(now / 90 + sprite.phase)) * T * 0.08 : Math.sin(now / 700 + sprite.phase) * T * 0.015;
      const x = sprite.sx; const y = sprite.sy - bob; const u = T / 32;
      const selected = this.selected === sprite.id;

      ctx.fillStyle = 'rgba(0,0,0,.35)';
      ctx.beginPath(); ctx.ellipse(sprite.sx, sprite.sy + u, 9 * u, 3.5 * u, 0, 0, Math.PI * 2); ctx.fill();
      if (selected) {
        ctx.strokeStyle = '#facc15'; ctx.lineWidth = 2;
        ctx.beginPath(); ctx.ellipse(sprite.sx, sprite.sy + u, 12 * u + Math.sin(now / 200) * u, 5 * u, 0, 0, Math.PI * 2); ctx.stroke();
      }
      ctx.save();
      if (sleeping) { ctx.translate(x, y - 6 * u); ctx.rotate(-Math.PI / 2 * 0.85); ctx.translate(-x, -(y - 6 * u)); }
      // legs
      const swing = sprite.moving ? Math.sin(now / 90 + sprite.phase) * 3 * u : 0;
      ctx.fillStyle = '#1e293b';
      ctx.fillRect(x - 4 * u + swing * 0.3, y - 6 * u, 3 * u, 6 * u);
      ctx.fillRect(x + 1 * u - swing * 0.3, y - 6 * u, 3 * u, 6 * u);
      // body
      ctx.fillStyle = s.shirt; roundRect(ctx, x - 7 * u, y - 17 * u, 14 * u, 12 * u, 4 * u); ctx.fill();
      ctx.fillStyle = s.dark; ctx.fillRect(x - 7 * u, y - 8 * u, 14 * u, 2 * u);
      if (s.tie) { ctx.fillStyle = '#1e3a8a'; ctx.beginPath(); ctx.moveTo(x, y - 16 * u); ctx.lineTo(x - 1.8 * u, y - 10 * u); ctx.lineTo(x, y - 8 * u); ctx.lineTo(x + 1.8 * u, y - 10 * u); ctx.closePath(); ctx.fill(); }
      // arms
      ctx.fillStyle = s.skin;
      ctx.fillRect(x - 9 * u, y - 15 * u - swing * 0.4, 2.5 * u, 7 * u);
      ctx.fillRect(x + 6.5 * u, y - 15 * u + swing * 0.4, 2.5 * u, 7 * u);
      // head
      ctx.fillStyle = s.skin; ctx.beginPath(); ctx.arc(x, y - 22 * u, 6.5 * u, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = s.hair;
      ctx.beginPath(); ctx.arc(x, y - 23.5 * u, 6.8 * u, Math.PI * 1.05, Math.PI * 1.95); ctx.fill();
      if (s.long) { ctx.fillRect(x - 6.8 * u, y - 24 * u, 2.6 * u, 9 * u); ctx.fillRect(x + 4.2 * u, y - 24 * u, 2.6 * u, 9 * u); }
      if (s.cap) {
        ctx.fillStyle = s.cap;
        ctx.beginPath(); ctx.arc(x, y - 24.5 * u, 6.9 * u, Math.PI, Math.PI * 2); ctx.fill();
        ctx.fillRect(x + (sprite.facing > 0 ? 2 : -9) * u, y - 25 * u, 7 * u, 2 * u);
      }
      if (s.band) { ctx.fillStyle = s.band; ctx.fillRect(x - 6.6 * u, y - 26 * u, 13.2 * u, 2 * u); }
      // face
      const look = sprite.facing * 1.6 * u;
      if (sleeping) {
        ctx.strokeStyle = '#1f2937'; ctx.lineWidth = Math.max(1, u);
        ctx.beginPath(); ctx.moveTo(x - 3.5 * u, y - 22 * u); ctx.lineTo(x - 1.5 * u, y - 22 * u); ctx.moveTo(x + 1.5 * u, y - 22 * u); ctx.lineTo(x + 3.5 * u, y - 22 * u); ctx.stroke();
      } else {
        const blink = Math.sin(now / 1900 + sprite.phase * 3) > 0.985;
        ctx.fillStyle = '#111827';
        if (blink) { ctx.fillRect(x - 3 * u + look, y - 22 * u, 2 * u, 0.8 * u); ctx.fillRect(x + 1.2 * u + look, y - 22 * u, 2 * u, 0.8 * u); }
        else { ctx.beginPath(); ctx.arc(x - 2 * u + look, y - 22 * u, 1.1 * u, 0, Math.PI * 2); ctx.arc(x + 2.2 * u + look, y - 22 * u, 1.1 * u, 0, Math.PI * 2); ctx.fill(); }
        if (s.glasses) { ctx.strokeStyle = '#111827'; ctx.lineWidth = Math.max(1, 0.8 * u); ctx.beginPath(); ctx.arc(x - 2 * u + look, y - 22 * u, 2.2 * u, 0, Math.PI * 2); ctx.moveTo(x + 4.4 * u + look, y - 22 * u); ctx.arc(x + 2.2 * u + look, y - 22 * u, 2.2 * u, 0, Math.PI * 2); ctx.stroke(); }
        ctx.strokeStyle = '#7c2d12'; ctx.lineWidth = Math.max(1, 0.7 * u);
        ctx.beginPath(); ctx.arc(x + look * 0.6, y - 19.5 * u, 1.6 * u, 0.15 * Math.PI, 0.85 * Math.PI); ctx.stroke();
      }
      ctx.restore();
    }

    drawAgentOverlay(ctx, sprite, now) {
      const T = this.T; const u = T / 32; const agent = sprite.agent;
      const x = sprite.sx; const top = sprite.sy - 32 * u;
      // name tag
      ctx.font = `700 ${Math.max(9, 9.5 * u)}px Tahoma, Arial, sans-serif`;
      ctx.direction = 'rtl'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      const w = ctx.measureText(agent.name).width + 10;
      let tagY = sprite.sy + 3 * u;
      const h = 12 * u;
      for (let guard = 0; guard < 4; guard += 1) {
        const hit = this.placedTags.some((r) => x - w / 2 < r.x + r.w && x + w / 2 > r.x && tagY < r.y + r.h && tagY + h > r.y);
        if (!hit) break;
        tagY += h + 1;
      }
      this.placedTags.push({ x: x - w / 2, y: tagY, w, h });
      roundRect(ctx, x - w / 2, tagY, w, 12 * u, 6 * u);
      ctx.fillStyle = 'rgba(6,11,22,.8)'; ctx.fill();
      ctx.strokeStyle = sprite.style.shirt; ctx.lineWidth = 1; ctx.stroke();
      ctx.fillStyle = '#f8fafc'; ctx.fillText(agent.name, x, tagY + 6.3 * u);
      // energy mini bar
      const energy = clamp(agent.needs?.energy ?? 0, 0, 100) / 100;
      ctx.fillStyle = 'rgba(15,23,42,.85)'; ctx.fillRect(x - 9 * u, top, 18 * u, 2.5 * u);
      ctx.fillStyle = energy > 0.5 ? '#4ade80' : energy > 0.25 ? '#facc15' : '#f87171';
      ctx.fillRect(x - 9 * u, top, 18 * u * energy, 2.5 * u);
      // action icon
      const kind = agent.conversation_partner ? 'talk_to' : agent.active_action?.kind || agent.current_action;
      const icon = ACTION_ICONS[kind];
      if (icon && !this.bubbles.some((b) => b.agent === agent.id && now >= b.start)) {
        const float = Math.sin(now / 400 + sprite.phase) * 1.5 * u;
        ctx.font = `${Math.max(10, 12 * u)}px "Apple Color Emoji","Segoe UI Emoji","Noto Color Emoji",sans-serif`;
        ctx.direction = 'ltr';
        ctx.fillText(icon, x + 11 * u, top - 3 * u + float);
      }
      if (kind === 'sleep') {
        ctx.font = `700 ${Math.max(9, 10 * u)}px Arial`; ctx.fillStyle = '#e0e7ff';
        for (let i = 0; i < 3; i += 1) {
          const p = ((now / 1400 + i / 3) % 1);
          ctx.globalAlpha = 1 - p;
          ctx.fillText('z', x + 6 * u + p * 10 * u, top - p * 14 * u);
        }
        ctx.globalAlpha = 1;
      }
    }

    wrap(ctx, text, maxWidth, maxLines) {
      const words = text.split(/\s+/); const lines = []; let line = '';
      for (const word of words) {
        const probe = line ? `${line} ${word}` : word;
        if (ctx.measureText(probe).width > maxWidth && line) { lines.push(line); line = word; } else line = probe;
        if (lines.length === maxLines) break;
      }
      if (lines.length < maxLines && line) lines.push(line);
      if (lines.length === maxLines && words.join(' ').length > lines.join(' ').length) lines[maxLines - 1] = `${lines[maxLines - 1].replace(/\s*\S*$/, '')} …`;
      return lines;
    }

    drawBubbles(ctx, now) {
      const T = this.T; const u = T / 32;
      const active = new Map();
      for (const bubble of this.bubbles) {
        if (now < bubble.start || now - bubble.start > BUBBLE_MS) continue;
        active.set(bubble.agent, bubble); // latest started bubble per agent wins
      }
      const placed = [];
      const ordered = [...active.values()].sort((a, b) => a.start - b.start);
      for (const bubble of ordered) {
        const sprite = this.sprites.get(bubble.agent);
        if (!sprite) continue;
        const age = now - bubble.start;
        const alpha = Math.min(1, age / 250, (BUBBLE_MS - age) / 600);
        const size = Math.max(10, 10.5 * u);
        ctx.font = `${size}px Tahoma, Arial, sans-serif`; ctx.direction = 'rtl'; ctx.textAlign = 'right'; ctx.textBaseline = 'top';
        const maxWidth = Math.min(T * 5, 240);
        const lines = this.wrap(ctx, bubble.text, maxWidth, 3);
        const width = Math.max(...lines.map((l) => ctx.measureText(l).width)) + 16;
        const height = lines.length * size * 1.45 + 10;
        let bx = clamp(sprite.sx - width / 2, 4, this.cssW - width - 4);
        let by = sprite.sy - 38 * u - height - (1 - Math.min(1, age / 250)) * 6;
        if (by < 4) by = sprite.sy + 18 * u; // flip below when near the top edge
        for (const other of placed) {
          if (bx < other.x + other.w && bx + width > other.x && by < other.y + other.h && by + height > other.y) {
            const above = other.y - height - 6;
            by = above >= 4 ? above : other.y + other.h + 6;
          }
        }
        placed.push({ x: bx, y: by, w: width, h: height });
        ctx.globalAlpha = alpha;
        ctx.fillStyle = bubble.tone === 'thought' ? 'rgba(30,41,59,.94)' : 'rgba(248,250,252,.97)';
        ctx.strokeStyle = bubble.tone === 'thought' ? sprite.style.shirt : 'rgba(15,23,42,.25)'; ctx.lineWidth = 1.2;
        roundRect(ctx, bx, by, width, height, 9); ctx.fill(); ctx.stroke();
        if (by < sprite.sy) {
          ctx.beginPath(); ctx.moveTo(clamp(sprite.sx - 5, bx + 8, bx + width - 16), by + height - 0.5);
          ctx.lineTo(sprite.sx, by + height + 7); ctx.lineTo(clamp(sprite.sx + 5, bx + 14, bx + width - 8), by + height - 0.5); ctx.closePath(); ctx.fill();
        }
        ctx.fillStyle = bubble.tone === 'thought' ? '#e2e8f0' : '#0f172a';
        lines.forEach((line, i) => ctx.fillText(line, bx + width - 8, by + 6 + i * size * 1.45));
        ctx.globalAlpha = 1;
      }
    }

    drawRain(ctx, now) {
      ctx.strokeStyle = 'rgba(186,230,253,.45)'; ctx.lineWidth = 1;
      ctx.beginPath();
      for (const drop of this.rain) {
        const y = ((drop.y + now / 1400 * drop.s) % 1) * this.cssH;
        const x = ((drop.x + now / 9000) % 1) * this.cssW;
        ctx.moveTo(x, y); ctx.lineTo(x - 2, y + 8 * drop.s);
      }
      ctx.stroke();
      ctx.fillStyle = 'rgba(30,58,138,.12)'; ctx.fillRect(0, 0, this.cssW, this.cssH);
    }

    drawLighting(ctx, sprites, now) {
      const { dark, dusk } = this.phase(this.state);
      const enabled = this.options.night;
      const darkness = enabled ? dark * 0.78 : 0;
      if (enabled && dusk > 0) { ctx.fillStyle = `rgba(251,146,60,${0.12 * dusk})`; ctx.fillRect(0, 0, this.cssW, this.cssH); }
      const outageRooms = new Set(['classroom_101', 'classroom_102', 'library']);
      if (darkness <= 0.01 && !this.outage) return;
      const lctx = this.lightLayer.getContext('2d');
      lctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      lctx.globalCompositeOperation = 'source-over';
      lctx.clearRect(0, 0, this.cssW, this.cssH);
      const T = this.T;
      if (darkness > 0.01) { lctx.fillStyle = `rgba(4,8,28,${darkness})`; lctx.fillRect(0, 0, this.cssW, this.cssH); }
      if (this.outage) {
        for (const location of this.state.world.locations) {
          if (!outageRooms.has(location.id)) continue;
          const [l, t, r, b] = location.bounds;
          lctx.fillStyle = `rgba(2,4,12,${0.55 + 0.05 * Math.sin(now / 120)})`;
          lctx.fillRect(this.ox + l * T, this.oy + t * T, (r - l + 1) * T, (b - t + 1) * T);
        }
      }
      lctx.globalCompositeOperation = 'destination-out';
      const light = (x, y, radius, strength) => {
        const grad = lctx.createRadialGradient(x, y, 0, x, y, radius);
        grad.addColorStop(0, `rgba(0,0,0,${strength})`); grad.addColorStop(1, 'rgba(0,0,0,0)');
        lctx.fillStyle = grad; lctx.beginPath(); lctx.arc(x, y, radius, 0, Math.PI * 2); lctx.fill();
      };
      if (darkness > 0.01) {
        const sleepHours = this.phase(this.state).hour >= 23 || this.phase(this.state).hour < 6;
        for (const location of this.state.world.locations) {
          if (this.outage && outageRooms.has(location.id)) continue;
          const occupied = this.state.agents.some((agent) => agent.location?.id === location.id);
          if (location.kind === 'yard' && !occupied) continue;
          if (location.kind === 'dorm' && sleepHours && !occupied) continue;
          const [l, t, r, b] = location.bounds;
          const cx = this.ox + ((l + r + 1) / 2) * T; const cy = this.oy + ((t + b + 1) / 2) * T;
          light(cx, cy, Math.max(r - l + 1, b - t + 1) * T * (occupied ? 0.6 : 0.38), occupied ? 0.85 : 0.25);
        }
        for (let x = 2; x < this.state.world.width; x += 5) light(this.ox + (x + 0.5) * T, this.oy + 4.6 * T, T * 1.4, 0.45);
      }
      for (const sprite of sprites) light(sprite.sx, sprite.sy - T * 0.4, T * 1.1, 0.8);
      lctx.globalCompositeOperation = 'source-over';
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.drawImage(this.lightLayer, 0, 0);
      ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      if (darkness > 0.2) {
        // warm glow from lit windows / lamps
        ctx.globalCompositeOperation = 'lighter';
        for (let x = 2; x < this.state.world.width; x += 5) {
          const px = this.ox + (x + 0.5) * T; const py = this.oy + 4.6 * T;
          const grad = ctx.createRadialGradient(px, py, 0, px, py, T * 0.9);
          grad.addColorStop(0, `rgba(253,224,71,${0.25 * darkness})`); grad.addColorStop(1, 'rgba(253,224,71,0)');
          ctx.fillStyle = grad; ctx.beginPath(); ctx.arc(px, py, T * 0.9, 0, Math.PI * 2); ctx.fill();
        }
        ctx.globalCompositeOperation = 'source-over';
      }
    }
  }

  window.WorldView = WorldView;
})();
