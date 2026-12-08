// Salon : joueurs connectés à défier, parties déjà jouées ou importées à relire.

import { h } from '../dom.js';
import { dateLabel, reasonLabel, resultLabel, sourceLabel } from '../labels.js';

export class LobbyScreen {
  constructor({ onChallenge, onCancel, onOpenGame, onAnalyse, onImport }) {
    this.actions = { onChallenge, onCancel, onOpenGame };
    this.players = h('ul', { class: 'rows' });
    this.games = h('ul', { class: 'rows' });
    this.el = h(
      'section',
      { class: 'lobby' },
      h('div', { class: 'card' }, h('h2', {}, 'Joueurs connectés'), this.players),
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Parties jouées'),
        h('p', { class: 'muted small-text lobby-note' }, 'Ouvrez une partie pour voir son bilan : appréciation de chaque coup et précision des joueurs.'),
        this.games,
      ),
      h(
        'div',
        { class: 'card tool' },
        h('div', {}, h('h2', {}, 'Importer une partie'), h('p', { class: 'muted' }, 'Récupérez une partie jouée sur Chess.com pour l’analyser.')),
        h('button', { class: 'btn primary', type: 'button', onclick: onImport }, 'Importer'),
      ),
      h(
        'div',
        { class: 'card tool' },
        h('div', {}, h('h2', {}, 'Plateau d’analyse'), h('p', { class: 'muted' }, 'Jouez librement les coups des deux camps : le moteur note chaque coup et évalue la position en direct.')),
        h('button', { class: 'btn primary', type: 'button', onclick: onAnalyse }, 'Ouvrir le plateau'),
      ),
    );
  }

  update({ lobby, archive }) {
    this.renderPlayers(lobby);
    this.renderGames(archive);
  }

  renderPlayers({ players, outgoing }) {
    if (!players.length) {
      this.players.replaceChildren(
        h('li', { class: 'empty' }, 'Personne d’autre n’est connecté. Pour essayer seul, ouvrez le site dans un second onglet avec un autre pseudo.'),
      );
      return;
    }
    this.players.replaceChildren(
      ...players.map((player) => {
        const sent = outgoing.find((challenge) => challenge.to === player.name);
        let action;
        if (player.playing) {
          action = h('span', { class: 'tag' }, 'en partie');
        } else if (sent) {
          action = [
            h('span', { class: 'tag' }, 'défi envoyé'),
            h('button', { class: 'btn small', type: 'button', onclick: () => this.actions.onCancel(sent.id) }, 'Annuler'),
          ];
        } else {
          action = h(
            'button',
            { class: 'btn primary small', type: 'button', onclick: () => this.actions.onChallenge(player.name) },
            'Défier',
          );
        }
        return h(
          'li',
          { class: 'row' },
          h('span', { class: 'avatar' }, player.name[0].toUpperCase()),
          h('span', { class: 'row-main' }, player.name),
          action,
        );
      }),
    );
  }

  renderGames(archive) {
    if (!archive.length) {
      this.games.replaceChildren(h('li', { class: 'empty' }, 'Aucune partie enregistrée pour l’instant.'));
      return;
    }
    this.games.replaceChildren(
      ...archive.map((game) =>
        h(
          'li',
          {},
          h(
            'button',
            { class: 'row row-button', type: 'button', onclick: () => this.actions.onOpenGame(game.id) },
            h('span', { class: 'result' }, resultLabel(game.result)),
            h(
              'span',
              { class: 'row-main' },
              h('span', { class: 'pairing' }, `${game.white} – ${game.black}`),
              h(
                'span',
                { class: 'muted small-text' },
                [sourceLabel(game.source), reasonLabel(game.reason), `${Math.ceil(game.moveCount / 2)} coups`, dateLabel(game.endedAt)].filter(Boolean).join(' · '),
              ),
            ),
            h('span', { class: 'chevron', 'aria-hidden': 'true' }, '›'),
          ),
        ),
      ),
    );
  }
}
