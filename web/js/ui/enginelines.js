// Variantes proposées par le moteur pour la position affichée : évaluation et
// suite de coups. Un clic sur une variante joue son premier coup.

import { evalLabel, numberedLine } from '../analysis/format.js';
import { h } from '../dom.js';

export class EngineLines {
  constructor({ onPlay }) {
    this.onPlay = onPlay; // appelé avec le premier coup de la variante choisie, en UCI
    this.rows = []; // lignes déjà créées : { el, score, moves, uci }
    this.note = h('li', { class: 'empty' });
    this.list = h('ol', { class: 'engine-lines' }, this.note);
    this.depth = h('span', { class: 'tag engine-depth' }); // à placer où l'écran le souhaite
    this.el = this.list;
    this.message('');
  }

  // `analysis` est un événement « analysis » du serveur : { fen, depth, lines }.
  // Les lignes sont mises à jour sur place : le moteur écrit plusieurs fois par
  // seconde, et un bouton remplacé sous le pointeur ferait rater les clics.
  show(analysis) {
    this.note.hidden = true;
    this.depth.hidden = false;
    this.depth.textContent = `profondeur ${analysis.depth}`;
    analysis.lines.forEach((line, index) => {
      const row = this.rows[index] ?? this.addRow();
      row.uci = line.uci[0];
      row.el.hidden = false;
      row.score.textContent = evalLabel(line);
      row.score.className = `engine-eval ${line.win >= 0.5 ? 'for-white' : 'for-black'}`;
      row.moves.textContent = numberedLine(analysis.fen, line.san);
    });
    for (const row of this.rows.slice(analysis.lines.length)) row.el.hidden = true;
  }

  // Remplace les variantes par un message (moteur arrêté, partie finie, erreur…).
  message(text) {
    for (const row of this.rows) row.el.hidden = true;
    this.depth.hidden = true;
    this.note.hidden = false;
    this.note.textContent = text;
  }

  addRow() {
    const row = { uci: null, score: h('span', {}), moves: h('span', { class: 'engine-moves' }) };
    const button = h('button', { class: 'engine-line', type: 'button', title: 'Jouer ce coup', onclick: () => this.onPlay(row.uci) }, row.score, row.moves);
    row.el = h('li', {}, button);
    this.rows.push(row);
    this.list.append(row.el);
    return row;
  }
}
