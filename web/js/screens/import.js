// Import d'une partie jouée ailleurs : on cherche les dernières parties d'un
// joueur de Chess.com (ou on colle un PGN), et la partie choisie s'ouvre
// directement dans le bilan.

import { h } from '../dom.js';
import { dateLabel, resultLabel } from '../labels.js';

const USERNAME_KEY = 'chess-analytic.chesscom';
const TIME_CLASSES = { bullet: 'Bullet', blitz: 'Blitz', rapid: 'Rapide', daily: 'Par correspondance' };

// Le dernier pseudo cherché est retenu d'une visite à l'autre.
function remembered() {
  try {
    return localStorage.getItem(USERNAME_KEY) ?? '';
  } catch {
    return '';
  }
}

function remember(username) {
  try {
    localStorage.setItem(USERNAME_KEY, username);
  } catch {
    // Stockage indisponible : le pseudo sera simplement redemandé.
  }
}

export class ImportScreen {
  // search(username) : dernières parties du joueur sur Chess.com -> { player, games }.
  // importPgn(pgn) : enregistre la partie et ouvre son bilan.
  // Les deux lèvent une erreur, dont le message est affiché, en cas de refus.
  constructor({ search, importPgn, onLeave }) {
    this.api = { search, importPgn };
    this.found = null; // { player, games } après une recherche réussie
    this.busy = false; // une recherche ou un import est en cours

    this.username = h('input', {
      class: 'input',
      type: 'text',
      name: 'chesscom',
      placeholder: 'Pseudo Chess.com',
      maxLength: 25,
      autocomplete: 'off',
      spellcheck: false,
    });
    this.searchButton = h('button', { class: 'btn primary', type: 'submit' }, 'Chercher');
    this.searchError = h('p', { class: 'error', hidden: true });
    this.heading = h('p', { class: 'muted small-text', hidden: true });
    this.games = h('ul', { class: 'rows' });

    this.pgn = h('textarea', { class: 'input', name: 'pgn', placeholder: '1. e4 e5 2. Nf3 Nc6 3. Bb5 …', spellcheck: false });
    this.pgnButton = h('button', { class: 'btn primary', type: 'submit' }, 'Analyser cette partie');
    this.pgnError = h('p', { class: 'error', hidden: true });

    this.el = h(
      'section',
      { class: 'import' },
      h(
        'div',
        { class: 'import-head' },
        h('h1', {}, 'Importer une partie'),
        h('button', { class: 'btn', type: 'button', onclick: onLeave }, 'Retour au salon'),
      ),
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Depuis Chess.com'),
        h('p', { class: 'muted' }, 'Entrez un pseudo, puis choisissez une partie : elle s’ouvre directement dans le bilan.'),
        h(
          'form',
          {
            class: 'import-search',
            onsubmit: (event) => {
              event.preventDefault();
              this.search();
            },
          },
          this.username,
          this.searchButton,
        ),
        this.searchError,
        this.heading,
        this.games,
      ),
      h(
        'form',
        {
          class: 'card',
          onsubmit: (event) => {
            event.preventDefault();
            this.importPasted();
          },
        },
        h('h2', {}, 'Coller un PGN'),
        h('p', { class: 'muted' }, 'Pour une partie venue d’ailleurs (Lichess, un fichier…).'),
        this.pgn,
        this.pgnError,
        this.pgnButton,
      ),
    );
    this.renderGames();
  }

  // L'écran vient d'être affiché.
  open() {
    if (!this.username.value) this.username.value = remembered();
    if (this.username.value && !this.found) this.search();
    else this.username.focus();
  }

  async search() {
    const username = this.username.value.trim();
    if (!username || this.busy) return;
    this.found = null;
    this.searchError.hidden = true;
    this.setBusy(true);
    this.renderGames('Recherche sur Chess.com…');
    try {
      this.found = await this.api.search(username);
      remember(this.found.player);
    } catch (error) {
      showError(this.searchError, error.message);
    }
    this.setBusy(false);
    this.renderGames();
  }

  importPasted() {
    const pgn = this.pgn.value.trim();
    if (pgn) this.importGame(pgn, this.pgnError, () => (this.pgn.value = ''));
  }

  async importGame(pgn, errorNode, onDone) {
    if (this.busy) return;
    this.searchError.hidden = true;
    this.pgnError.hidden = true;
    this.setBusy(true);
    try {
      await this.api.importPgn(pgn);
      onDone?.();
    } catch (error) {
      showError(errorNode, error.message);
    }
    this.setBusy(false);
  }

  setBusy(busy) {
    this.busy = busy;
    for (const button of [this.searchButton, this.pgnButton, ...this.games.querySelectorAll('button')]) {
      button.disabled = busy;
    }
  }

  renderGames(message = 'Les dernières parties du joueur s’afficheront ici.') {
    const found = this.found;
    this.heading.hidden = !found?.games.length;
    if (!found) {
      this.games.replaceChildren(h('li', { class: 'empty' }, message));
      return;
    }
    if (!found.games.length) {
      this.games.replaceChildren(h('li', { class: 'empty' }, `Aucune partie récente pour ${found.player}.`));
      return;
    }
    this.heading.textContent = `Dernières parties de ${found.player}`;
    this.games.replaceChildren(
      ...found.games.map((game) =>
        h(
          'li',
          {},
          h(
            'button',
            { class: 'row row-button', type: 'button', onclick: () => this.importGame(game.pgn, this.searchError) },
            h('span', { class: `result ${game.outcome}` }, resultLabel(game.result)),
            h(
              'span',
              { class: 'row-main' },
              h('span', { class: 'pairing' }, `${playerLabel(game.white, game.whiteRating)} – ${playerLabel(game.black, game.blackRating)}`),
              h('span', { class: 'muted small-text' }, [TIME_CLASSES[game.timeClass] ?? game.timeClass, dateLabel(game.endedAt)].filter(Boolean).join(' · ')),
            ),
            h('span', { class: 'chevron', 'aria-hidden': 'true' }, '›'),
          ),
        ),
      ),
    );
  }
}

function playerLabel(name, rating) {
  return rating ? `${name} (${rating})` : name;
}

function showError(node, message) {
  node.textContent = message;
  node.hidden = false;
}
