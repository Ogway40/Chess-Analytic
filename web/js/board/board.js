// Le plateau : affiche une position et gère la souris.
//   - clic gauche ou glisser-déposer : jouer un coup parmi ceux fournis ;
//   - clic droit : cercle sur une case, ou flèche en glissant vers une autre case ;
//   - un clic gauche efface les annotations.
// Le plateau ne connaît pas les règles : il ne propose que les coups reçus.

import { FILES, isWhite, parseFen } from '../chess/fen.js';
import { h } from '../dom.js';
import { Marks, markColor } from './marks.js';
import { pieceElement } from './pieces.js';

const DRAG_THRESHOLD = 4; // en pixels : au-delà, un clic devient un glisser
const PROMOTIONS = { q: 'Dame', r: 'Tour', b: 'Fou', n: 'Cavalier' };

export class Board {
  constructor({ onMove } = {}) {
    this.onMove = onMove; // appelé avec le coup choisi, en notation UCI
    this.orientation = 'w'; // couleur affichée en bas
    this.fen = null;
    this.pieces = new Map(); // "e4" -> "P"
    this.legal = []; // coups jouables, en UCI
    this.lastMove = null; // [départ, arrivée]
    this.checkSquare = null;
    this.selected = null;
    this.drag = null; // pièce en cours de déplacement
    this.drawing = null; // flèche en cours de tracé
    this.promotion = null; // fenêtre de choix de promotion
    this.badge = null; // pastille posée sur une case : { square, symbol, color, title }

    this.squares = new Map(); // "e4" -> élément
    this.grid = h('div', { class: 'squares' });
    this.marks = new Marks((square) => this.center(square));
    this.el = h('div', { class: 'board' }, this.grid, this.marks.el);

    this.el.addEventListener('pointerdown', (event) => this.onPointerDown(event));
    this.el.addEventListener('pointermove', (event) => this.onPointerMove(event));
    this.el.addEventListener('pointerup', (event) => this.onPointerUp(event));
    this.el.addEventListener('pointercancel', () => this.cancelInput());
    this.el.addEventListener('contextmenu', (event) => event.preventDefault());

    this.buildSquares();
  }

  // --- Ce que l'écran de jeu utilise ------------------------------------------

  show(fen, { lastMove = null, check = false, moves = [] } = {}) {
    const unchanged =
      fen === this.fen &&
      moves.length === this.legal.length &&
      moves.every((move, index) => move === this.legal[index]);
    if (unchanged) return; // ne pas interrompre un geste en cours pour rien

    if (fen !== this.fen) this.marks.clear();
    this.cancelInput();
    const { pieces, turn } = parseFen(fen);
    this.fen = fen;
    this.pieces = pieces;
    this.legal = moves;
    this.lastMove = lastMove ? [lastMove.slice(0, 2), lastMove.slice(2, 4)] : null;
    this.checkSquare = null;
    if (check) {
      const king = turn === 'w' ? 'K' : 'k';
      for (const [square, piece] of pieces) if (piece === king) this.checkSquare = square;
    }
    this.render();
  }

  setOrientation(color) {
    if (color === this.orientation) return;
    this.cancelInput();
    this.orientation = color;
    this.buildSquares();
  }

  flip() {
    this.setOrientation(this.orientation === 'w' ? 'b' : 'w');
  }

  // Annotations posées par l'écran, et non par l'utilisateur : une pastille sur
  // une case (appréciation d'un coup) et des flèches (coups du moteur).
  annotate({ badge = null, arrows = [] } = {}) {
    this.badge = badge;
    this.renderBadge();
    this.marks.setHints(arrows);
  }

  // --- Géométrie --------------------------------------------------------------

  // Colonne et ligne d'affichage (0 à 7 depuis le coin haut gauche) -> case.
  squareAtCell(column, row) {
    const white = this.orientation === 'w';
    return FILES[white ? column : 7 - column] + (white ? 8 - row : row + 1);
  }

  center(square) {
    const file = FILES.indexOf(square[0]);
    const rank = Number(square[1]);
    const white = this.orientation === 'w';
    return [(white ? file : 7 - file) + 0.5, (white ? 8 - rank : rank - 1) + 0.5];
  }

  squareAt(event) {
    const box = this.grid.getBoundingClientRect();
    const column = Math.floor(((event.clientX - box.left) / box.width) * 8);
    const row = Math.floor(((event.clientY - box.top) / box.height) * 8);
    const inside = column >= 0 && column < 8 && row >= 0 && row < 8;
    return inside ? this.squareAtCell(column, row) : null;
  }

  // --- Affichage --------------------------------------------------------------

  buildSquares() {
    this.squares.clear();
    for (let row = 0; row < 8; row++) {
      for (let column = 0; column < 8; column++) {
        const square = this.squareAtCell(column, row);
        const dark = (FILES.indexOf(square[0]) + Number(square[1])) % 2 === 1;
        const node = h('div', { class: `square ${dark ? 'dark' : 'light'}` });
        if (column === 0) node.append(h('span', { class: 'coord rank' }, square[1]));
        if (row === 7) node.append(h('span', { class: 'coord file' }, square[0]));
        this.squares.set(square, node);
      }
    }
    this.grid.replaceChildren(...this.squares.values());
    this.render();
  }

  render() {
    for (const [square, node] of this.squares) {
      node.querySelector('.piece')?.remove();
      const piece = this.pieces.get(square);
      if (piece) node.append(pieceElement(piece));
    }
    this.renderHighlights();
    this.renderBadge();
    this.marks.render();
  }

  renderBadge() {
    this.el.querySelector('.badge')?.remove();
    const node = this.badge && this.squares.get(this.badge.square);
    if (!node) return;
    const badge = h('span', { class: 'badge', title: this.badge.title }, this.badge.symbol);
    badge.style.background = this.badge.color;
    node.append(badge);
  }

  renderHighlights() {
    const targets = this.selected
      ? this.legal.filter((move) => move.startsWith(this.selected)).map((move) => move.slice(2, 4))
      : [];
    for (const [square, node] of this.squares) {
      const target = targets.includes(square);
      const occupied = this.pieces.has(square);
      node.classList.toggle('last', Boolean(this.lastMove?.includes(square)));
      node.classList.toggle('selected', square === this.selected);
      node.classList.toggle('check', square === this.checkSquare);
      node.classList.toggle('hint', target && !occupied);
      node.classList.toggle('hint-capture', target && occupied);
      node.classList.toggle('movable', this.canMoveFrom(square));
    }
  }

  // --- Jouer un coup ----------------------------------------------------------

  canMoveFrom(square) {
    return this.legal.some((move) => move.startsWith(square));
  }

  select(square) {
    this.selected = square;
    this.renderHighlights();
  }

  tryMove(from, to) {
    const options = this.legal.filter((move) => move.startsWith(from + to));
    if (!options.length) return false;
    if (options.length === 1) this.commit(options[0]);
    else this.askPromotion(from, to); // plusieurs coups possibles : choix de la pièce
    return true;
  }

  commit(uci) {
    // On affiche le coup tout de suite ; la réponse du serveur fera foi.
    const from = uci.slice(0, 2);
    const to = uci.slice(2, 4);
    let piece = this.pieces.get(from);
    if (uci[4]) piece = isWhite(piece) ? uci[4].toUpperCase() : uci[4];
    this.pieces.delete(from);
    this.pieces.set(to, piece);
    this.legal = [];
    this.selected = null;
    this.lastMove = [from, to];
    this.checkSquare = null;
    this.render();
    this.onMove?.(uci);
  }

  askPromotion(from, to) {
    const white = isWhite(this.pieces.get(from));
    const choices = Object.entries(PROMOTIONS).map(([kind, name]) =>
      h(
        'button',
        {
          class: 'promotion-choice',
          type: 'button',
          title: name,
          onclick: () => {
            this.closePromotion();
            this.commit(from + to + kind);
          },
        },
        pieceElement(white ? kind.toUpperCase() : kind),
      ),
    );
    this.promotion = h(
      'div',
      {
        class: 'promotion',
        onclick: (event) => {
          if (event.target !== this.promotion) return;
          this.closePromotion(); // clic à côté : on annule
          this.select(null);
        },
      },
      h('div', { class: 'promotion-box' }, h('p', {}, 'Promouvoir en'), h('div', { class: 'promotion-choices' }, choices)),
    );
    this.el.append(this.promotion);
  }

  closePromotion() {
    this.promotion?.remove();
    this.promotion = null;
  }

  // --- Souris -----------------------------------------------------------------

  onPointerDown(event) {
    if (this.promotion || this.drag || this.drawing) return;
    const square = this.squareAt(event);
    if (!square) return;

    if (event.button === 2) {
      this.select(null);
      this.drawing = { from: square, color: markColor(event) };
      this.el.setPointerCapture(event.pointerId);
      return;
    }
    if (event.button !== 0) return;

    event.preventDefault();
    this.marks.clear();
    if (this.selected && square !== this.selected && this.tryMove(this.selected, square)) return;
    if (!this.canMoveFrom(square)) {
      this.select(null);
      return;
    }
    const wasSelected = square === this.selected;
    this.select(square);
    this.drag = { from: square, x: event.clientX, y: event.clientY, wasSelected, ghost: null, over: null };
    this.el.setPointerCapture(event.pointerId);
  }

  onPointerMove(event) {
    if (this.drawing) {
      const { from, color } = this.drawing;
      const to = this.squareAt(event);
      this.marks.setPreview(to && to !== from ? { from, to, color } : null);
      return;
    }
    const drag = this.drag;
    if (!drag) return;
    if (!drag.ghost) {
      if (Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < DRAG_THRESHOLD) return;
      this.liftPiece(drag);
    }
    drag.ghost.style.left = `${event.clientX}px`;
    drag.ghost.style.top = `${event.clientY}px`;
    const over = this.squareAt(event);
    if (over !== drag.over) {
      this.squares.get(drag.over)?.classList.remove('hover');
      this.squares.get(over)?.classList.add('hover');
      drag.over = over;
    }
  }

  onPointerUp(event) {
    if (this.drawing) {
      if (event.button !== 2) return;
      const { from, color } = this.drawing;
      const to = this.squareAt(event);
      this.drawing = null;
      this.marks.setPreview(null);
      if (to === from) this.marks.toggleCircle(from, color);
      else if (to) this.marks.toggleArrow(from, to, color);
      return;
    }
    const drag = this.drag;
    if (!drag || event.button !== 0) return;
    const dragged = drag.ghost !== null;
    const target = this.squareAt(event);
    this.dropPiece();
    if (dragged) {
      if (target && target !== drag.from) this.tryMove(drag.from, target);
    } else if (drag.wasSelected) {
      this.select(null); // second clic sur la même pièce : on la relâche
    }
  }

  // La pièce saisie suit le pointeur sous la forme d'une copie flottante.
  liftPiece(drag) {
    const origin = this.squares.get(drag.from);
    const piece = origin.querySelector('.piece');
    const size = origin.getBoundingClientRect().width;
    drag.ghost = piece.cloneNode(true);
    drag.ghost.classList.add('ghost');
    drag.ghost.style.width = drag.ghost.style.height = `${size}px`;
    drag.ghost.style.fontSize = getComputedStyle(piece).fontSize;
    document.body.append(drag.ghost);
    piece.classList.add('lifted');
  }

  dropPiece() {
    const drag = this.drag;
    if (!drag) return;
    drag.ghost?.remove();
    this.squares.get(drag.over)?.classList.remove('hover');
    this.squares.get(drag.from)?.querySelector('.piece')?.classList.remove('lifted');
    this.drag = null;
  }

  cancelInput() {
    this.dropPiece();
    this.drawing = null;
    this.marks.setPreview(null);
    this.closePromotion();
    this.selected = null;
  }
}
