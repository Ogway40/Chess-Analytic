// Courbe d'évaluation d'une partie : la zone claire montre les chances des
// Blancs position après position. Un clic emmène au coup correspondant.

import { CLASSES, HIGHLIGHTS } from '../analysis/format.js';
import { h } from '../dom.js';

const SVG = 'http://www.w3.org/2000/svg';

export class EvalGraph {
  constructor({ onSelect }) {
    this.count = 0; // nombre de positions
    this.area = document.createElementNS(SVG, 'polygon');
    this.area.setAttribute('class', 'evalgraph-area');
    const svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', '0 0 100 100');
    svg.setAttribute('preserveAspectRatio', 'none');
    svg.append(this.area);

    this.dots = h('div', { class: 'evalgraph-dots' });
    this.cursor = h('div', { class: 'evalgraph-cursor' });
    this.el = h(
      'div',
      {
        class: 'evalgraph',
        title: 'Courbe d’évaluation : cliquez pour aller à un coup',
        onclick: (event) => {
          if (this.count < 2) return;
          const box = this.el.getBoundingClientRect();
          const ratio = Math.max(0, Math.min(1, (event.clientX - box.left) / box.width));
          onSelect(Math.round(ratio * (this.count - 1)));
        },
      },
      svg,
      h('div', { class: 'evalgraph-middle' }),
      this.dots,
      this.cursor,
    );
  }

  // `positions[i].win` : chances des Blancs après i demi-coups ; `moves[i].class` : appréciation du coup i.
  setData(positions, moves) {
    this.count = positions.length;
    const x = (index) => (this.count > 1 ? (index / (this.count - 1)) * 100 : 0);
    const y = (win) => (1 - win) * 100;
    const points = positions.map((position, index) => `${x(index).toFixed(2)},${y(position.win).toFixed(2)}`);
    this.area.setAttribute('points', [`0,100`, ...points, `100,100`].join(' '));
    this.dots.replaceChildren(
      ...moves.flatMap((move, index) => {
        if (!HIGHLIGHTS.includes(move.class)) return [];
        const dot = h('span', { class: 'evalgraph-dot', title: CLASSES[move.class].label });
        dot.style.left = `${x(index + 1)}%`;
        dot.style.top = `${y(positions[index + 1].win)}%`;
        dot.style.background = CLASSES[move.class].color;
        return [dot];
      }),
    );
  }

  setCursor(ply) {
    this.cursor.style.left = `${this.count > 1 ? (ply / (this.count - 1)) * 100 : 0}%`;
  }
}
