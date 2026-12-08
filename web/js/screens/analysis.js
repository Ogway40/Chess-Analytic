// Plateau d'analyse : on y joue librement les coups des deux camps, et le moteur
// du serveur évalue la position en direct (barre d'évaluation, meilleures
// variantes, flèche du meilleur coup). Chaque coup joué reçoit aussi son
// appréciation (brillant, meilleur coup, gaffe…), comme dans un bilan.
// Le navigateur ne connaît toujours pas les règles : le serveur lui donne les
// coups légaux de chaque position et lui envoie les résultats du moteur.

import { BEST_ARROW, CLASSES, FLAWLESS } from '../analysis/format.js';
import { Board } from '../board/board.js';
import { h } from '../dom.js';
import { EngineLines } from '../ui/enginelines.js';
import { EvalBar } from '../ui/evalbar.js';
import { Timeline } from '../ui/timeline.js';

const START_FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
const DEBOUNCE = 120; // en ms : évite de lancer le moteur sur chaque position quand on défile vite
const OVER = { checkmate: 'Échec et mat.', stalemate: 'Pat : la partie est nulle.' };
const HINT = 'Jouez les coups des deux camps : le moteur les note et analyse la position en direct.';

export class AnalysisScreen {
  // api : { position(fen), move(fen, uci), analyse(fen), judge(fen, ucis), stop() }, des appels au serveur.
  constructor({ api, onError, onLeave }) {
    this.api = api;
    this.onError = onError;
    this.active = false; // l'écran est-il affiché ?
    this.startFen = START_FEN;
    this.moves = []; // ligne jouée : [{ uci, san, fen, check }]
    this.notes = []; // appréciation de chaque coup de la ligne : [{ class, best, opening }]
    this.given = []; // celles des premiers coups, reprises d'un bilan : elles ne changent plus
    this.line = ''; // la ligne jouée, en une chaîne : sert à reconnaître une réponse périmée
    this.judged = null; // ligne dont l'appréciation a été demandée
    this.info = new Map(); // FEN -> { fen, turn, check, legalMoves, over }, donné par le serveur
    this.engineOn = true;
    this.engineError = null; // message si le moteur est indisponible
    this.searching = null; // FEN de la position confiée au moteur
    this.analysis = null; // dernier résultat reçu du moteur
    this.timer = null;

    this.board = new Board({ onMove: (uci) => this.play(uci) });
    this.evalbar = new EvalBar();
    this.lines = new EngineLines({ onPlay: (uci) => this.play(uci) });
    this.timeline = new Timeline({ onChange: () => this.renderPosition() });
    this.top = h('div', { class: 'player' });
    this.bottom = h('div', { class: 'player' });
    this.engineButton = h('button', { class: 'btn small', type: 'button', onclick: () => this.toggleEngine() });
    this.fenInput = h('input', { class: 'input', type: 'text', spellcheck: false, 'aria-label': 'Position au format FEN' });
    this.fenError = h('p', { class: 'error', hidden: true });
    this.comment = h('div', { class: 'comment' });

    const flip = () => {
      this.board.flip();
      this.renderEngine();
    };
    this.el = h(
      'section',
      { class: 'game with-eval' },
      h('div', { class: 'board-area' }, this.evalbar.el, h('div', { class: 'board-column' }, this.top, this.board.el, this.bottom)),
      h(
        'aside',
        { class: 'side card' },
        h('div', { class: 'status' }, h('h2', {}, 'Plateau d’analyse')),
        this.comment,
        h('div', { class: 'engine-head' }, h('strong', {}, 'Moteur'), this.lines.depth, this.engineButton),
        this.lines.el,
        this.timeline.el,
        h(
          'form',
          {
            class: 'fen-row',
            onsubmit: (event) => {
              event.preventDefault();
              this.loadFen(this.fenInput.value);
            },
          },
          this.fenInput,
          h('button', { class: 'btn small', type: 'submit' }, 'Charger'),
        ),
        this.fenError,
        h(
          'div',
          { class: 'actions' },
          h('button', { class: 'btn', type: 'button', onclick: flip }, 'Retourner'),
          h('button', { class: 'btn', type: 'button', onclick: () => this.open() }, 'Position initiale'),
          h('button', { class: 'btn primary', type: 'button', onclick: onLeave }, 'Retour'),
        ),
      ),
    );
  }

  // Ouvre le plateau sur une ligne de coups (par défaut : la position initiale).
  // `notes` : appréciations déjà connues de ces coups, quand on vient d'un bilan.
  open({ startFen = START_FEN, moves = [], ply = moves.length, notes = [] } = {}) {
    this.active = true;
    this.startFen = startFen;
    this.fenError.hidden = true;
    this.judged = null;
    this.given = notes.slice(0, moves.length);
    this.notes = this.given.slice();
    this.setLine(moves.slice(), ply, moves.length);
    this.renderPosition();
  }

  // Change la ligne jouée. Les `kept` premiers coups sont inchangés : ils gardent
  // leur appréciation en attendant celle de la nouvelle ligne.
  setLine(moves, ply, kept = 0) {
    this.moves = moves;
    this.given = this.given.slice(0, kept);
    this.notes = this.notes.slice(0, kept);
    this.line = [this.startFen, ...moves.map((move) => move.uci)].join(' ');
    this.timeline.setMoves(moves, ply, this.glyphs());
  }

  // L'écran n'est plus affiché : on libère le moteur.
  leave() {
    this.active = false;
    this.stopEngine();
  }

  // Après une coupure de connexion, le serveur a arrêté l'analyse : on la relance.
  resume() {
    this.searching = null;
    this.engineError = null;
    this.judged = null;
    if (this.active) this.renderPosition();
  }

  handleKey(event) {
    return this.timeline.handleKey(event);
  }

  get fen() {
    const ply = this.timeline.ply;
    return ply ? this.moves[ply - 1].fen : this.startFen;
  }

  // --- Jouer -------------------------------------------------------------------

  async play(uci) {
    const fen = this.fen;
    const ply = this.timeline.ply;
    if (this.moves[ply]?.uci === uci) {
      this.timeline.go(ply + 1); // le coup suit la ligne déjà jouée : on avance simplement
      return;
    }
    try {
      const { move, position } = await this.api.move(fen, uci);
      if (this.fen !== fen || this.timeline.ply !== ply) return; // on a navigué entre-temps
      this.info.set(move.fen, position);
      this.setLine([...this.moves.slice(0, ply), move], ply + 1, ply); // jouer depuis un coup passé remplace la suite
    } catch (error) {
      this.onError(error.message);
    }
    this.renderPosition();
  }

  async loadFen(text) {
    try {
      const position = await this.api.position(text.trim());
      this.info.set(position.fen, position);
      this.open({ startFen: position.fen });
    } catch (error) {
      this.fenError.textContent = error.message;
      this.fenError.hidden = false;
    }
  }

  // --- Moteur ------------------------------------------------------------------

  // Le bouton du moteur : l'arrête, le relance, ou réessaie après une erreur.
  toggleEngine() {
    if (this.engineError) this.engineError = null;
    else this.engineOn = !this.engineOn;
    if (!this.engineOn) this.stopEngine();
    this.renderEngine();
    this.scheduleAnalysis();
    this.requestNotes();
  }

  stopEngine() {
    clearTimeout(this.timer);
    if (this.searching) this.api.stop();
    this.searching = null;
  }

  // Confie la position affichée au moteur, sauf s'il y travaille déjà.
  scheduleAnalysis() {
    clearTimeout(this.timer);
    const info = this.info.get(this.fen);
    if (!this.active || !info) return; // les coups légaux d'abord : l'analyse suivra
    if (!this.engineOn || this.engineError || OVER[info.over]) {
      this.stopEngine();
      return;
    }
    if (this.searching === info.fen) return;
    this.timer = setTimeout(async () => {
      this.searching = info.fen;
      try {
        await this.api.analyse(info.fen);
      } catch (error) {
        if (this.searching !== info.fen) return;
        this.searching = null;
        this.engineError = error.message;
        this.renderEngine();
      }
    }, DEBOUNCE);
  }

  // Événement « analysis » du serveur : { fen, depth, lines, done } ou { fen, error }.
  receive(data) {
    if (!this.active || data.fen !== this.searching) return; // résultat d'une position déjà quittée
    if (data.error) {
      this.searching = null;
      this.engineError = data.error;
    } else {
      this.analysis = data;
    }
    this.renderEngine();
  }

  // --- Appréciation des coups ----------------------------------------------------

  // Demande au serveur d'apprécier les coups de la ligne, sauf si c'est déjà fait.
  async requestNotes() {
    const line = this.line;
    if (!this.active || !this.engineOn || this.engineError || !this.moves.length || this.judged === line) return;
    this.judged = line;
    let result = null;
    try {
      result = await this.api.judge(this.startFen, this.moves.map((move) => move.uci));
    } catch {
      // Moteur indisponible : l'analyse en direct affiche déjà l'erreur.
    }
    if (this.line !== line) return; // la ligne a changé entre-temps
    if (!result?.moves) {
      this.judged = null; // demande interrompue ou refusée : on réessaiera
      return;
    }
    // Les coups déjà notés par un bilan gardent leur note : le moteur ne redonne
    // pas toujours exactement la même évaluation d'une analyse à l'autre.
    this.notes = [...this.given, ...result.moves.slice(this.given.length)];
    this.timeline.setMoves(this.moves, this.timeline.ply, this.glyphs());
    this.renderEngine();
  }

  // Les appréciations, telles que la liste des coups les affiche.
  glyphs() {
    return this.notes.map((note) => {
      const kind = CLASSES[note.class];
      return { symbol: kind.symbol, color: kind.color, title: kind.label };
    });
  }

  // --- Affichage ---------------------------------------------------------------

  renderPosition() {
    const fen = this.fen;
    const ply = this.timeline.ply;
    const move = ply ? this.moves[ply - 1] : null;
    const info = this.info.get(fen);
    this.board.show(fen, { lastMove: move?.uci, check: info?.check ?? move?.check, moves: info?.legalMoves ?? [] });
    this.fenInput.value = fen;
    if (!info) this.fetchInfo(fen);
    this.renderEngine();
    this.scheduleAnalysis();
    this.requestNotes();
  }

  async fetchInfo(fen) {
    try {
      this.info.set(fen, await this.api.position(fen));
    } catch (error) {
      this.onError(error.message);
      return;
    }
    if (this.active && this.fen === fen) this.renderPosition();
  }

  renderEngine() {
    const info = this.info.get(this.fen);
    const analysis = info && this.analysis?.fen === info.fen ? this.analysis : null;
    let evaluation = null;
    let arrows = [];

    if (info && OVER[info.over]) {
      this.lines.message(OVER[info.over]);
      const mated = info.over === 'checkmate';
      evaluation = { over: info.over, win: mated ? (info.turn === 'w' ? 0 : 1) : 0.5 };
    } else if (this.engineError) {
      this.lines.message(this.engineError);
    } else if (!this.engineOn) {
      this.lines.message('Le moteur est arrêté.');
    } else if (analysis) {
      this.lines.show(analysis);
      evaluation = analysis.lines[0];
      // Flèche franche pour le meilleur coup, discrète pour le deuxième choix.
      arrows = analysis.lines.slice(0, 2).map((line, index) => ({
        from: line.uci[0].slice(0, 2),
        to: line.uci[0].slice(2, 4),
        color: BEST_ARROW,
        opacity: index === 0 ? 0.8 : 0.35,
      }));
    } else {
      this.lines.message('Le moteur réfléchit…');
    }

    // Le coup qui a mené à cette position, et ce que le moteur en pense.
    const ply = this.timeline.ply;
    const move = ply ? this.moves[ply - 1] : null;
    const note = move ? this.notes[ply - 1] : null;
    const kind = note ? CLASSES[note.class] : null;

    this.evalbar.show(evaluation, this.board.orientation);
    this.board.annotate({
      badge: kind && { square: move.uci.slice(2, 4), symbol: kind.symbol, color: kind.color, title: kind.label },
      arrows,
    });
    this.engineButton.textContent = this.engineError ? 'Réessayer' : this.engineOn ? 'Arrêter' : 'Lancer';
    this.renderComment(move, ply, note, kind);
    this.renderPlayers(info);
  }

  // Le commentaire du coup affiché : son appréciation et, s'il y avait mieux, le meilleur coup.
  renderComment(move, ply, note, kind) {
    if (!move) {
      this.comment.replaceChildren(h('p', { class: 'muted small-text' }, HINT));
      return;
    }
    const played = `${Math.ceil(ply / 2)}${ply % 2 ? '.' : '…'} ${move.san}`;
    if (!kind) {
      const waiting = this.engineOn && !this.engineError ? 'Le moteur note ce coup…' : 'Le moteur est arrêté : ce coup n’est pas noté.';
      this.comment.replaceChildren(h('div', {}, h('strong', {}, played), h('p', { class: 'muted small-text' }, waiting)));
      return;
    }
    // Pas de « meilleur coup » en face d'un coup d'ouverture connu ou d'un coup qui vaut le meilleur.
    const better = !FLAWLESS.includes(note.class) && note.best && note.best.uci !== move.uci ? note.best : null;
    const glyph = h('span', { class: 'glyph big' }, kind.symbol);
    glyph.style.background = kind.color;
    this.comment.replaceChildren(
      glyph,
      h(
        'div',
        {},
        h('strong', {}, `${played} ${kind.phrase}`),
        note.opening && h('p', { class: 'small-text' }, note.opening), // la variante d'un coup théorique
        better && h('p', { class: 'muted small-text' }, `Le meilleur coup était ${better.san}.`),
      ),
    );
  }

  renderPlayers(info) {
    const bottom = this.board.orientation;
    for (const [node, color] of [
      [this.bottom, bottom],
      [this.top, bottom === 'w' ? 'b' : 'w'],
    ]) {
      const toMove = Boolean(info) && !OVER[info.over] && info.turn === color;
      node.classList.toggle('to-move', toMove);
      const parts = [
        h('span', { class: `side-dot ${color === 'w' ? 'white' : 'black'}` }),
        h('span', { class: 'player-name' }, color === 'w' ? 'Blancs' : 'Noirs'),
        toMove && h('span', { class: 'turn' }, 'au trait'),
      ];
      node.replaceChildren(...parts.filter(Boolean));
    }
  }
}
