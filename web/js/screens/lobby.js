// Salon : joueurs connectés à défier, et parties déjà jouées à relire.

import { h } from '../dom.js';
import { dateLabel, reasonLabel, resultLabel } from '../labels.js';

export class LobbyScreen {
  constructor({ onChallenge, onCancel, onOpenGame }) {
    this.actions = { onChallenge, onCancel, onOpenGame };
    this.players = h('ul', { class: 'rows' });
    this.games = h('ul', { class: 'rows' });
    this.el = h(
      'section',
      { class: 'lobby' },
      h('div', { class: 'card' }, h('h2', {}, 'Joueurs connectés'), this.players),
      h('div', { class: 'card' }, h('h2', {}, 'Parties jouées'), this.games),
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
              h('span', { class: 'muted small-text' }, `${reasonLabel(game.reason)} · ${Math.ceil(game.moveCount / 2)} coups · ${dateLabel(game.endedAt)}`),
            ),
            h('span', { class: 'chevron', 'aria-hidden': 'true' }, '›'),
          ),
        ),
      ),
    );
  }
}
