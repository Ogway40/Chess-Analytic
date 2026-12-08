// Point d'entrée : garde l'état de l'application, écoute le serveur et affiche
// l'écran qui convient (connexion, salon, partie, import, bilan ou plateau d'analyse).

import { ApiError, Client, clearSession, loadSession, newToken, saveSession } from './api.js';
import { h } from './dom.js';
import { AnalysisScreen } from './screens/analysis.js';
import { GameScreen } from './screens/game.js';
import { ImportScreen } from './screens/import.js';
import { LobbyScreen } from './screens/lobby.js';
import { LoginScreen } from './screens/login.js';
import { ReviewScreen } from './screens/review.js';

const EMPTY_LOBBY = { players: [], incoming: [], outgoing: [] };

const state = {
  name: null, // pseudo, une fois connecté
  lobby: EMPTY_LOBBY,
  game: null, // partie en cours, ou qui vient de se terminer
  review: null, // partie enregistrée dont on consulte le bilan
  analysis: null, // ligne ouverte sur le plateau d'analyse : { startFen, moves, ply, notes }
  importing: false, // l'écran d'import est ouvert (on y revient en quittant un bilan)
  archive: [], // résumés des parties enregistrées
  link: 'online', // "online", "reconnecting" ou "replaced"
};

const client = new Client();
const app = document.getElementById('app');
const notices = document.getElementById('notices');
const toastBox = document.getElementById('toast');

// Change une partie de l'état puis réaffiche.
function update(changes) {
  Object.assign(state, changes);
  render();
}

const screens = {
  login: new LoginScreen({ onSubmit: (name) => signIn(name, newToken()) }),
  lobby: new LobbyScreen({
    onChallenge: (name) => attempt(client.challenge(name)),
    onCancel: (id) => attempt(client.declineChallenge(id)),
    onOpenGame: openGame,
    onAnalyse: () => update({ analysis: {} }),
    onImport: () => update({ importing: true }),
  }),
  importer: new ImportScreen({
    search: (username) => client.chesscomGames(username),
    importPgn: async (pgn) => openGame((await client.importPgn(pgn)).id),
    onLeave: () => update({ importing: false }),
  }),
  game: new GameScreen({
    onMove: (uci) => attempt(client.move(uci)),
    onResign: () => attempt(client.resign()),
    onReview: openGame,
    onLeave: () => update({ game: null }),
  }),
  review: new ReviewScreen({
    loadReview: (id) => client.review(id),
    onAnalyse: (line) => update({ analysis: line }),
    onLeave: () => update({ review: null }), // retour à l'import s'il est ouvert, sinon au salon
  }),
  analysis: new AnalysisScreen({
    api: {
      position: (fen) => client.position(fen),
      move: (fen, uci) => client.analysisMove(fen, uci),
      analyse: (fen) => client.analyse(fen),
      judge: (fen, moves) => client.judge(fen, moves),
      stop: () => client.stopAnalysis().catch(() => {}),
    },
    onError: toast,
    onLeave: () => update({ analysis: null }), // retour au bilan s'il est ouvert, sinon au salon
  }),
};
let current = null;

// --- Affichage ----------------------------------------------------------------

// Une partie en cours passe avant tout ; le plateau d'analyse s'ouvre par-dessus le bilan.
function screenFor() {
  if (!state.name) return screens.login;
  if (state.game) return screens.game;
  if (state.analysis) return screens.analysis;
  if (state.review) return screens.review;
  if (state.importing) return screens.importer;
  return screens.lobby;
}

function render() {
  const screen = screenFor();
  if (screen !== current) {
    current?.leave?.();
    app.replaceChildren(screen.el);
    current = screen;
    if (screen === screens.login) screen.focus();
    if (screen === screens.analysis) screen.open(state.analysis);
    if (screen === screens.importer) screen.open();
  }
  if (screen === screens.lobby) screen.update(state);
  if (screen === screens.game) screen.show(state.game);
  if (screen === screens.review) screen.show(state.review);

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
  update({ name: null, lobby: EMPTY_LOBBY, game: null, review: null, analysis: null, importing: false, link: 'online' });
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

// Ouvre le bilan d'une partie enregistrée.
async function openGame(id) {
  try {
    const game = await client.game(id);
    update({ review: game, game: null, analysis: null });
  } catch (error) {
    toast(error.message);
  }
}

// --- Événements du serveur ------------------------------------------------------

client.on('hello', ({ name }) => {
  update({ name, link: 'online' });
  // Le flux vient de (re)démarrer : on relance ce que la coupure a interrompu.
  screens.review.resume();
  screens.analysis.resume();
});

client.on('lobby', (lobby) => update({ lobby }));

client.on('game', (game) => {
  if (game) {
    update({ game, review: null, analysis: null, importing: false });
  } else if (state.game?.status === 'playing') {
    update({ game: null }); // la partie n'existe plus côté serveur
  }
});

client.on('archive', refreshArchive);
client.on('analysis', (data) => screens.analysis.receive(data));
client.on('review', (data) => screens.review.receive(data));

client.on('bye', () => {
  client.close();
  update({ link: 'replaced' });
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

// Les flèches du clavier parcourent les coups de l'écran affiché.
document.addEventListener('keydown', (event) => {
  if (!current?.handleKey || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.target.closest?.('input, textarea, select')) return;
  if (current.handleKey(event)) event.preventDefault();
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
