// Liste des coups et navigation dans la partie (boutons et flèches du clavier).
// `ply` est le nombre de demi-coups joués dans la position affichée :
// 0 = position de départ, moves.length = dernière position.

import { h } from '../dom.js';

const KEYS = {
  ArrowLeft: (timeline) => timeline.step(-1),
  ArrowRight: (timeline) => timeline.step(1),
  ArrowUp: (timeline) => timeline.go(0),
  ArrowDown: (timeline) => timeline.go(timeline.moves.length),
  Home: (timeline) => timeline.go(0),
  End: (timeline) => timeline.go(timeline.moves.length),
};

export class Timeline {
  constructor({ onChange }) {
    this.onChange = onChange; // appelé avec le nouveau `ply`
    this.moves = [];
    this.notes = [];
    this.ply = 0;

    this.list = h('ol', {
      class: 'moves',
      onclick: (event) => {
        const move = event.target.closest('[data-ply]');
        if (move) this.go(Number(move.dataset.ply));
      },
    });
    this.buttons = {
      first: navButton('«', 'Début de la partie (↑)', () => this.go(0)),
      previous: navButton('‹', 'Coup précédent (←)', () => this.step(-1)),
      next: navButton('›', 'Coup suivant (→)', () => this.step(1)),
      last: navButton('»', 'Dernier coup (↓)', () => this.go(this.moves.length)),
    };
    this.el = h('div', { class: 'timeline' }, this.list, h('div', { class: 'nav' }, Object.values(this.buttons)));
  }

  // `notes[i]`, facultatif, annote le coup i : { symbol, color, title }.
  setMoves(moves, ply, notes = []) {
    this.moves = moves;
    this.notes = notes;
    this.ply = Math.max(0, Math.min(ply, moves.length));
    this.renderList();
    this.refresh();
  }

  go(ply) {
    const target = Math.max(0, Math.min(ply, this.moves.length));
    if (target === this.ply) return;
    this.ply = target;
    this.refresh();
    this.onChange(target);
  }

  step(delta) {
    this.go(this.ply + delta);
  }

  // Renvoie true si la touche a servi à naviguer.
  handleKey(event) {
    const action = KEYS[event.key];
    if (!action) return false;
    action(this);
    return true;
  }

  renderList() {
    if (!this.moves.length) {
      this.list.replaceChildren(h('li', { class: 'empty' }, 'Aucun coup joué pour l’instant.'));
      return;
    }
    const rows = [];
    for (let index = 0; index < this.moves.length; index += 2) {
      rows.push(
        h(
          'li',
          {},
          h('span', { class: 'number' }, `${index / 2 + 1}.`),
          moveButton(this.moves[index], index + 1, this.notes[index]),
          this.moves[index + 1] ? moveButton(this.moves[index + 1], index + 2, this.notes[index + 1]) : null,
        ),
      );
    }
    this.list.replaceChildren(...rows);
  }

  refresh() {
    let current = null;
    for (const button of this.list.querySelectorAll('[data-ply]')) {
      const active = Number(button.dataset.ply) === this.ply;
      button.classList.toggle('current', active);
      if (active) current = button;
    }
    this.buttons.first.disabled = this.buttons.previous.disabled = this.ply === 0;
    this.buttons.next.disabled = this.buttons.last.disabled = this.ply === this.moves.length;

    // On fait défiler la liste elle-même, sans jamais déplacer la page.
    if (!current) {
      this.list.scrollTop = 0;
      return;
    }
    const box = this.list.getBoundingClientRect();
    const item = current.getBoundingClientRect();
    if (item.top < box.top) this.list.scrollTop -= box.top - item.top;
    else if (item.bottom > box.bottom) this.list.scrollTop += item.bottom - box.bottom;
  }
}

function moveButton(move, ply, note) {
  const button = h('button', { class: 'san', type: 'button', title: note?.title }, move.san);
  if (note) {
    const glyph = h('span', { class: 'glyph' }, note.symbol);
    glyph.style.background = note.color;
    button.append(glyph);
  }
  button.dataset.ply = ply;
  return button;
}

function navButton(label, title, onclick) {
  return h('button', { class: 'btn nav-button', type: 'button', title, onclick }, label);
}
