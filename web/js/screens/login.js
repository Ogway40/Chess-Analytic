// Écran d'accueil : on choisit un pseudo, rien d'autre.

import { h } from '../dom.js';

export class LoginScreen {
  constructor({ onSubmit }) {
    this.input = h('input', {
      class: 'input',
      type: 'text',
      name: 'pseudo',
      placeholder: 'Votre pseudo',
      maxLength: 20,
      autocomplete: 'off',
      required: true,
    });
    this.error = h('p', { class: 'error', hidden: true });
    this.button = h('button', { class: 'btn primary', type: 'submit' }, 'Jouer');
    this.el = h(
      'section',
      { class: 'login' },
      h(
        'form',
        {
          class: 'card',
          onsubmit: async (event) => {
            event.preventDefault();
            const name = this.input.value.trim();
            if (!name) return;
            this.button.disabled = true;
            this.setError(await onSubmit(name)); // renvoie un message en cas de refus
            this.button.disabled = false;
          },
        },
        h('h1', {}, 'Jouer aux échecs'),
        h('p', { class: 'muted' }, 'Choisissez un pseudo pour rejoindre le salon et défier les joueurs connectés.'),
        this.input,
        this.error,
        this.button,
      ),
    );
  }

  setError(message) {
    this.error.textContent = message ?? '';
    this.error.hidden = !message;
  }

  focus() {
    this.input.focus();
  }
}
