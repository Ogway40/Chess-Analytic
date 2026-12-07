// Écran de partie. Il sert aussi bien à jouer (« live ») qu'à relire une partie
// enregistrée (« review ») : seul change ce qu'on a le droit de faire.
// C'est ici qu'un futur panneau d'analyse viendra se brancher : il lui suffit
// de connaître `game.moves` et le demi-coup affiché (`timeline.ply`).

import { Board } from '../board/board.js';
import { h } from '../dom.js';
import { outcome } from '../labels.js';
import { Timeline } from '../ui/timeline.js';

export class GameScreen {
  constructor({ onMove, onResign, onLeave }) {
    this.game = null;
    this.mode = 'live';
    this.resignArmed = false;

    this.board = new Board({ onMove });
    this.timeline = new Timeline({ onChange: () => this.renderPosition() });
    this.top = h('div', { class: 'player' });
    this.bottom = h('div', { class: 'player' });
    this.status = h('div', { class: 'status' });

    this.resignButton = h('button', { class: 'btn danger', type: 'button', onclick: () => this.resign(onResign) });
    this.leaveButton = h('button', { class: 'btn primary', type: 'button', onclick: onLeave }, 'Retour au salon');
    const flipButton = h(
      'button',
      {
        class: 'btn',
        type: 'button',
        onclick: () => {
          this.board.flip();
          this.renderPlayers();
        },
      },
      'Retourner le plateau',
    );

    this.el = h(
      'section',
      { class: 'game' },
      h('div', { class: 'board-column' }, this.top, this.board.el, this.bottom),
      h(
        'aside',
        { class: 'side card' },
        this.status,
        this.timeline.el,
        h('div', { class: 'actions' }, flipButton, this.resignButton, this.leaveButton),
        h('p', { class: 'help' }, '← → pour parcourir les coups, ↑ ↓ pour le début et la fin. Clic droit sur le plateau pour dessiner des flèches.'),
      ),
    );
  }

  show(game, mode) {
    const fresh = !this.game || this.game.id !== game.id || this.mode !== mode;
    // Si on regardait le dernier coup, on suit la partie ; sinon on reste où on est.
    const following = !fresh && this.timeline.ply === this.game.moves.length;
    this.game = game;
    this.mode = mode;

    let ply = this.timeline.ply;
    if (fresh) {
      this.board.setOrientation(mode === 'live' ? game.you : 'w');
      this.armResign(false);
      ply = mode === 'live' ? game.moves.length : 0; // une relecture commence au début
    } else if (following) {
      ply = game.moves.length;
    }
    this.timeline.setMoves(game.moves, ply);
    this.renderPosition();
  }

  handleKey(event) {
    return this.timeline.handleKey(event);
  }

  get playing() {
    return this.mode === 'live' && this.game.status === 'playing';
  }

  renderPosition() {
    const { game } = this;
    const ply = this.timeline.ply;
    const move = ply ? game.moves[ply - 1] : null;
    // On ne peut jouer que sur la dernière position, et à son tour.
    const canMove = this.playing && ply === game.moves.length && game.turn === game.you;
    this.board.show(move ? move.fen : game.startFen, {
      lastMove: move?.uci,
      check: move?.check,
      moves: canMove ? game.legalMoves : [],
    });
    this.renderPlayers();
    this.renderStatus();
  }

  renderPlayers() {
    const bottom = this.board.orientation;
    this.fillPlayer(this.bottom, bottom);
    this.fillPlayer(this.top, bottom === 'w' ? 'b' : 'w');
  }

  fillPlayer(node, color) {
    const { game } = this;
    const mine = this.mode === 'live' && game.you === color;
    const toMove = this.playing && game.turn === color;
    const offline = this.playing && !mine && !game.opponentOnline;
    node.classList.toggle('to-move', toMove);
    const parts = [
      h('span', { class: `side-dot ${color === 'w' ? 'white' : 'black'}` }),
      h('span', { class: 'player-name' }, color === 'w' ? game.white : game.black),
      mine && h('span', { class: 'tag' }, 'vous'),
      offline && h('span', { class: 'tag warn' }, 'déconnecté'),
      toMove && h('span', { class: 'turn' }, 'au trait'),
    ];
    node.replaceChildren(...parts.filter(Boolean));
  }

  renderStatus() {
    const { game } = this;
    let title;
    let detail = '';
    let tone = '';
    if (this.playing) {
      const opponent = game.you === 'w' ? game.black : game.white;
      title = game.turn === game.you ? 'À vous de jouer' : `Au tour de ${opponent}`;
      if (this.timeline.ply < game.moves.length) detail = 'Vous regardez un coup passé : appuyez sur ↓ pour revenir à la partie.';
      else if (!game.opponentOnline) detail = `${opponent} est déconnecté. Sans retour de sa part, vous gagnerez par forfait.`;
      tone = game.turn === game.you ? 'active' : '';
    } else {
      ({ title, detail, tone } = outcome(game));
    }
    this.status.className = `status ${tone}`;
    this.status.replaceChildren(...[h('h2', {}, title), detail && h('p', {}, detail)].filter(Boolean));
    this.resignButton.hidden = !this.playing;
    this.leaveButton.hidden = this.playing;
  }

  // L'abandon demande un second clic, pour éviter les accidents.
  resign(onResign) {
    if (!this.resignArmed) {
      this.armResign(true);
      return;
    }
    this.armResign(false);
    onResign();
  }

  armResign(armed) {
    clearTimeout(this.resignTimer);
    this.resignArmed = armed;
    this.resignButton.textContent = armed ? 'Confirmer l’abandon' : 'Abandonner';
    this.resignButton.classList.toggle('armed', armed);
    if (armed) this.resignTimer = setTimeout(() => this.armResign(false), 4000);
  }
}
