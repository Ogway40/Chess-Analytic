// Point d'entrée : garde l'état de l'application, écoute le serveur et affiche
// l'écran qui convient (connexion, salon ou partie).

import { ApiError, Client, clearSession, loadSession, newToken, saveSession } from './api.js';
import { h } from './dom.js';
import { GameScreen } from './screens/game.js';
import { LobbyScreen } from './screens/lobby.js';
import { LoginScreen } from './screens/login.js';

const EMPTY_LOBBY = { players: [], incoming: [], outgoing: [] };

const state = {
  name: null, // pseudo, une fois connecté
  lobby: EMPTY_LOBBY,
  game: null, // partie en cours, ou qui vient de se terminer
  review: null, // partie enregistrée en cours de relecture
  archive: [], // résumés des parties enregistrées
  link: 'online', // "online", "reconnecting" ou "replaced"
};

const client = new Client();
const app = document.getElementById('app');
const notices = document.getElementById('notices');
const toastBox = document.getElementById('toast');

const screens = {
  login: new LoginScreen({ onSubmit: (name) => signIn(name, newToken()) }),
  lobby: new LobbyScreen({
    onChallenge: (name) => attempt(client.challenge(name)),
    onCancel: (id) => attempt(client.declineChallenge(id)),
    onOpenGame: openGame,
  }),
  game: new GameScreen({
    onMove: (uci) => attempt(client.move(uci)),
    onResign: () => attempt(client.resign()),
    onLeave: () => {
      state.game = null;
      state.review = null;
      render();
    },
  }),
};
let current = null;

// --- Affichage ----------------------------------------------------------------

function render() {
  const screen = !state.name ? screens.login : state.game || state.review ? screens.game : screens.lobby;
  if (screen !== current) {
    app.replaceChildren(screen.el);
    current = screen;
    if (screen === screens.login) screen.focus();
  }
  if (screen === screens.lobby) screen.update(state);
  if (screen === screens.game) {
    if (state.game) screen.show(state.game, 'live');
    else screen.show(state.review, 'review');
  }

  document.getElementById('session').hidden = !state.name;
  document.getElementById('me').textContent = state.name ?? '';
  renderNotices();
}

function renderNotices() {
  const items = [];
  if (state.name && state.link === 'reconnecting') {
    items.push(h('div', { class: 'notice warn' }, 'Connexion au serveur perdue, nouvelle tentative…'));
  }
  if (state.link === 'replaced') {
    items.push(
      h(
        'div',
        { class: 'notice warn' },
        h('span', {}, 'Cette session est ouverte dans un autre onglet.'),
        h('button', { class: 'btn small', type: 'button', onclick: () => client.connect() }, 'Reprendre ici'),
      ),
    );
  }
  for (const challenge of state.lobby.incoming) {
    items.push(
      h(
        'div',
        { class: 'notice' },
        h('span', {}, h('strong', {}, challenge.from), ' vous défie.'),
        h('button', { class: 'btn primary small', type: 'button', onclick: () => attempt(client.acceptChallenge(challenge.id)) }, 'Accepter'),
        h('button', { class: 'btn small', type: 'button', onclick: () => attempt(client.declineChallenge(challenge.id)) }, 'Refuser'),
      ),
    );
  }
  notices.replaceChildren(...items);
  document.body.classList.toggle('has-notices', items.length > 0);
}

let toastTimer;
function toast(message) {
  toastBox.textContent = message;
  toastBox.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (toastBox.hidden = true), 4000);
}

// Lance une action ; en cas de refus, affiche le message et remet l'écran d'aplomb.
async function attempt(action) {
  try {
    await action;
  } catch (error) {
    toast(error.message);
    if (error.status === 401) recover();
    else render();
  }
}

// --- Session ------------------------------------------------------------------

// Renvoie un message d'erreur si le serveur refuse, sinon rien.
async function signIn(name, token) {
  try {
    const session = await client.login(name, token);
    saveSession({ name: session.name, token });
    state.name = session.name;
    client.connect();
    refreshArchive();
    render();
  } catch (error) {
    return error.message;
  }
}

function signOut() {
  client.logout();
  clearSession();
  Object.assign(state, { name: null, lobby: EMPTY_LOBBY, game: null, review: null, link: 'online' });
  render();
}

// Le serveur ne connaît plus la session (il a redémarré, ou l'absence a été trop
// longue) : on se réinscrit avec le même pseudo.
async function recover() {
  const saved = loadSession();
  if (!saved || !state.name) return;
  try {
    await client.login(saved.name, saved.token);
    client.connect();
  } catch (error) {
    if (error instanceof ApiError && error.status) {
      signOut();
      screens.login.setError(error.message);
    } else {
      setTimeout(recover, 2000); // serveur injoignable : on réessaie
    }
  }
}

async function refreshArchive() {
  try {
    state.archive = await client.games();
    if (current === screens.lobby) render();
  } catch {
    // La liste sera rechargée au prochain événement « archive ».
  }
}

async function openGame(id) {
  try {
    state.review = await client.game(id);
    render();
  } catch (error) {
    toast(error.message);
  }
}

// --- Événements du serveur ------------------------------------------------------

client.on('hello', ({ name }) => {
  state.name = name;
  state.link = 'online';
  render();
});

client.on('lobby', (lobby) => {
  state.lobby = lobby;
  render();
});

client.on('game', (game) => {
  if (game) {
    state.game = game;
    state.review = null;
  } else if (state.game?.status === 'playing') {
    state.game = null; // la partie n'existe plus côté serveur
  }
  render();
});

client.on('archive', refreshArchive);

client.on('bye', () => {
  client.close();
  state.link = 'replaced';
  render();
});

client.on('link', (link) => {
  if (link === 'lost') {
    state.link = 'reconnecting';
    recover();
  } else {
    state.link = link;
  }
  render();
});

// --- Démarrage ----------------------------------------------------------------

document.getElementById('logout').addEventListener('click', signOut);

document.addEventListener('keydown', (event) => {
  if (current !== screens.game || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.target.closest?.('input, textarea, select')) return;
  if (screens.game.handleKey(event)) event.preventDefault();
});

const saved = loadSession();
if (saved) {
  const refusal = await signIn(saved.name, saved.token);
  if (refusal) {
    clearSession();
    screens.login.setError(refusal);
  }
}
render();
