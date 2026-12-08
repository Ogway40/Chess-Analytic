// Bilan d'une partie enregistrée : on la relit coup par coup, avec pour chacun
// l'appréciation du moteur (brillant, meilleur coup, gaffe…), la barre et la
// courbe d'évaluation, et la précision de chaque joueur.
// Le calcul se fait sur le serveur ; cet écran ne fait qu'afficher le résultat.

import { BEST_ARROW, CLASSES, FAULTS, FLAWLESS, evalLabel } from '../analysis/format.js';
import { Board } from '../board/board.js';
import { h } from '../dom.js';
import { reasonLabel, resultLabel } from '../labels.js';
import { EvalBar } from '../ui/evalbar.js';
import { EvalGraph } from '../ui/evalgraph.js';
import { Timeline } from '../ui/timeline.js';

export class ReviewScreen {
  // loadReview(id) : demande le bilan au serveur (il le calcule s'il n'existe pas).
  // onAnalyse({ startFen, moves, ply, notes }) : ouvre la position sur le plateau d'analyse.
  constructor({ loadReview, onAnalyse, onLeave }) {
    this.loadReview = loadReview;
    this.game = null;
    this.review = null; // le bilan, une fois calculé
    this.progress = null; // { done, total } pendant le calcul
    this.error = null;
    this.tab = 'moves'; // "moves" ou "summary"

    this.board = new Board();
    this.evalbar = new EvalBar();
    this.timeline = new Timeline({ onChange: () => this.renderPosition() });
    this.graph = new EvalGraph({ onSelect: (ply) => this.timeline.go(ply) });
    this.top = h('div', { class: 'player' });
    this.bottom = h('div', { class: 'player' });

    this.title = h('p', { class: 'muted' });
    this.body = h('div', { class: 'review-body' });
    this.comment = h('div', { class: 'comment' });
    this.summary = h('div', { class: 'counts' });
    this.timeline.list.before(this.summary); // même emplacement que la liste des coups
    this.tabs = h(
      'div',
      { class: 'tabs' },
      h('button', { class: 'tab', type: 'button', onclick: () => this.setTab('moves') }, 'Coups'),
      h('button', { class: 'tab', type: 'button', onclick: () => this.setTab('summary') }, 'Résumé'),
    );

    const flip = () => {
      this.board.flip();
      this.renderPosition();
    };
    const analyse = () => {
      // Le plateau reprend les appréciations du bilan pour les coups de la partie.
      const notes = this.review ? this.review.moves.map((verdict, index) => ({ class: verdict.class, best: this.review.positions[index].best, opening: verdict.opening })) : [];
      onAnalyse({ startFen: this.game.startFen, moves: this.game.moves, ply: this.timeline.ply, notes });
    };
    this.el = h(
      'section',
      { class: 'game with-eval' },
      h('div', { class: 'board-area' }, this.evalbar.el, h('div', { class: 'board-column' }, this.top, this.board.el, this.bottom)),
      h(
        'aside',
        { class: 'side card' },
        h('div', { class: 'status' }, h('h2', {}, 'Bilan de la partie'), this.title),
        this.body,
        this.comment,
        this.tabs,
        this.timeline.el,
        h(
          'div',
          { class: 'actions' },
          h('button', { class: 'btn', type: 'button', onclick: flip }, 'Retourner'),
          h('button', { class: 'btn', type: 'button', title: 'Ouvrir cette position sur le plateau d’analyse', onclick: analyse }, 'Analyser'),
          h('button', { class: 'btn primary', type: 'button', title: 'Fermer le bilan', onclick: onLeave }, 'Retour'),
        ),
      ),
    );
  }

  show(game) {
    if (this.game?.id === game.id) return; // déjà affichée : on garde le coup en cours
    this.game = game;
    this.review = null;
    this.title.textContent = `${game.white} – ${game.black} · ${resultLabel(game.result)} ${reasonLabel(game.reason)}`;
    this.board.setOrientation('w');
    this.timeline.setMoves(game.moves, 0);
    this.setTab('moves');
    this.request();
  }

  handleKey(event) {
    return this.timeline.handleKey(event);
  }

  // --- Dialogue avec le serveur -------------------------------------------------

  async request() {
    const id = this.game.id;
    this.error = null;
    this.progress = { done: 0, total: this.game.moves.length + 1 };
    this.render();
    try {
      this.receive({ gameId: id, ...(await this.loadReview(id)) });
    } catch (error) {
      this.receive({ gameId: id, error: error.message });
    }
  }

  // Après une coupure de connexion, on redemande un bilan resté en suspens.
  resume() {
    if (this.game && !this.review && !this.error) this.request();
  }

  // Réponse à la demande de bilan, ou événement « review » du serveur :
  // { gameId, review } | { gameId, done, total } | { gameId, error }.
  receive(data) {
    if (!this.game || data.gameId !== this.game.id || this.review) return;
    if (data.review) {
      this.review = data.review;
      this.progress = null;
      const notes = data.review.moves.map((move) => {
        const kind = CLASSES[move.class];
        return { symbol: kind.symbol, color: kind.color, title: kind.label };
      });
      this.timeline.setMoves(this.game.moves, this.timeline.ply, notes);
      this.graph.setData(data.review.positions, data.review.moves);
    } else if (data.error) {
      this.error = data.error;
      this.progress = null;
    } else if (data.total) {
      // La réponse à la demande peut arriver après les premiers événements : on ne recule pas.
      this.progress = { done: Math.max(data.done, this.progress?.done ?? 0), total: data.total };
    }
    this.render();
  }

  // --- Affichage ------------------------------------------------------------------

  setTab(tab) {
    this.tab = tab;
    const [moves, summary] = this.tabs.children;
    moves.classList.toggle('current', tab === 'moves');
    summary.classList.toggle('current', tab === 'summary');
    this.timeline.list.hidden = tab !== 'moves';
    this.summary.hidden = tab !== 'summary';
  }

  render() {
    this.renderBody();
    this.renderPosition();
  }

  renderBody() {
    const { game, review, progress } = this;
    this.tabs.hidden = !review;
    if (!review) this.setTab('moves');

    if (review) {
      const parts = [
        h(
          'div',
          { class: 'accuracy' },
          accuracyBox('white', game.white, review.white),
          accuracyBox('black', game.black, review.black),
        ),
        review.opening && h('p', { class: 'muted small-text' }, `Ouverture : ${review.opening.name}`),
        this.graph.el,
      ];
      this.body.replaceChildren(...parts.filter(Boolean));
      this.summary.replaceChildren(
        ...Object.entries(CLASSES).map(([name, kind]) =>
          h(
            'div',
            { class: 'count-row' },
            h('span', { class: 'count' }, String(review.white.counts[name])),
            h('span', { class: 'count-label' }, glyph(kind), kind.label),
            h('span', { class: 'count' }, String(review.black.counts[name])),
          ),
        ),
      );
    } else if (progress) {
      const percent = Math.round((progress.done / progress.total) * 100);
      const fill = h('div', { class: 'progress-fill' });
      fill.style.width = `${percent}%`;
      this.body.replaceChildren(
        h('div', { class: 'progress' }, fill),
        h('p', { class: 'muted small-text' }, `Le moteur analyse la partie… ${percent} %`),
      );
    } else {
      this.body.replaceChildren(
        h('p', { class: 'error' }, this.error ?? 'Le bilan est indisponible.'),
        h('button', { class: 'btn small', type: 'button', onclick: () => this.request() }, 'Réessayer'),
      );
    }
  }

  renderPosition() {
    const { game, review } = this;
    const ply = this.timeline.ply;
    const move = ply ? game.moves[ply - 1] : null;
    this.board.show(move ? move.fen : game.startFen, { lastMove: move?.uci, check: move?.check });

    const verdict = review && move ? review.moves[ply - 1] : null;
    const kind = verdict ? CLASSES[verdict.class] : null;
    const best = verdict ? review.positions[ply - 1].best : null;
    // Le coup qu'il aurait fallu jouer ; rien en face d'un coup théorique ou d'un coup qui vaut le meilleur.
    const better = best && best.uci !== move.uci && !FLAWLESS.includes(verdict.class) ? best : null;
    this.board.annotate({
      badge: kind && { square: move.uci.slice(2, 4), symbol: kind.symbol, color: kind.color, title: kind.label },
      arrows: better && FAULTS.includes(verdict.class) ? [{ from: better.uci.slice(0, 2), to: better.uci.slice(2, 4), color: BEST_ARROW }] : [],
    });
    this.evalbar.show(review ? review.positions[ply] : null, this.board.orientation);
    this.graph.setCursor(ply);
    this.renderPlayers();
    this.renderComment(move, ply, kind, better, verdict?.opening);
  }

  renderPlayers() {
    const bottom = this.board.orientation;
    for (const [node, color] of [
      [this.bottom, bottom],
      [this.top, bottom === 'w' ? 'b' : 'w'],
    ]) {
      node.replaceChildren(
        h('span', { class: `side-dot ${color === 'w' ? 'white' : 'black'}` }),
        h('span', { class: 'player-name' }, color === 'w' ? this.game.white : this.game.black),
      );
    }
  }

  // Le commentaire du coup affiché : son appréciation, la variante d'ouverture s'il est
  // théorique et, s'il y avait mieux, le meilleur coup.
  renderComment(move, ply, kind, better, opening) {
    this.comment.hidden = !this.review;
    if (!this.review) return;
    const evaluation = `Évaluation : ${evalLabel(this.review.positions[ply])}`;
    if (!move) {
      this.comment.replaceChildren(h('div', {}, h('strong', {}, 'Position de départ'), h('p', { class: 'muted small-text' }, 'Utilisez → pour avancer dans la partie.')));
      return;
    }
    const number = `${Math.ceil(ply / 2)}${ply % 2 ? '.' : '…'}`;
    const detail = better ? `Le meilleur coup était ${better.san}. ${evaluation}` : evaluation;
    this.comment.replaceChildren(
      glyph(kind, 'big'),
      h(
        'div',
        {},
        h('strong', {}, `${number} ${move.san} ${kind.phrase}`),
        opening && h('p', { class: 'small-text' }, opening),
        h('p', { class: 'muted small-text' }, detail),
      ),
    );
  }
}

function glyph(kind, size = '') {
  const node = h('span', { class: `glyph ${size}` }, kind.symbol);
  node.style.background = kind.color;
  return node;
}

// Le résumé d'un joueur : sa précision et le niveau Elo que laisse deviner sa partie.
function accuracyBox(color, name, { accuracy, elo }) {
  return h(
    'div',
    { class: `accuracy-box ${color}` },
    h('span', { class: 'accuracy-name' }, name),
    h('strong', { title: 'Précision : 100 = que des meilleurs coups' }, accuracy == null ? '–' : accuracy.toFixed(1)),
    elo != null && h('span', { class: 'accuracy-elo', title: 'Niveau que laisse deviner cette partie, à 50 points près' }, `Elo estimé : ${elo}`),
  );
}
