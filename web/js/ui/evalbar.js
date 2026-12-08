// Barre d'évaluation verticale, à côté du plateau : la part claire représente
// les chances des Blancs. Elle suit l'orientation du plateau.

import { evalLabel } from '../analysis/format.js';
import { h } from '../dom.js';

export class EvalBar {
  constructor() {
    this.white = h('div', { class: 'evalbar-white' });
    this.label = h('span', { class: 'evalbar-label' });
    this.el = h('div', { class: 'evalbar', title: 'Évaluation de la position' }, this.white, this.label);
    this.show(null, 'w');
  }

  // `evaluation` porte { win, cp, mate, over } ; null quand on ne sait pas encore.
  show(evaluation, orientation) {
    const win = evaluation ? evaluation.win : 0.5;
    this.el.classList.toggle('flipped', orientation === 'b');
    this.el.classList.toggle('unknown', !evaluation);
    this.white.style.height = `${(win * 100).toFixed(1)}%`;
    this.label.textContent = evalLabel(evaluation).replace(/^[+-]/, '');
    // Le score s'affiche du côté de celui qui a l'avantage.
    this.label.classList.toggle('for-white', win >= 0.5);
  }
}
