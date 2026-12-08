// Liaison avec le serveur : requêtes HTTP et flux d'événements.

const SESSION_KEY = 'chess-analytic.session';
const EVENTS = ['hello', 'lobby', 'game', 'archive', 'bye', 'analysis', 'review'];

// La session vit dans sessionStorage : elle survit à un rechargement de la page,
// mais chaque onglet a la sienne (pratique pour jouer contre soi-même).
export function loadSession() {
  try {
    return JSON.parse(sessionStorage.getItem(SESSION_KEY));
  } catch {
    return null;
  }
}

export function saveSession(session) {
  sessionStorage.setItem(SESSION_KEY, JSON.stringify(session));
}

export function clearSession() {
  sessionStorage.removeItem(SESSION_KEY);
}

export function newToken() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status; // absent si le serveur est injoignable
  }
}

export class Client {
  constructor() {
    this.token = null;
    this.source = null;
    this.listeners = new Map();
  }

  // Événements du serveur (hello, lobby, game, archive, bye, analysis, review) et
  // de la liaison : "link" reçoit "online", "reconnecting" ou "lost".
  on(event, listener) {
    this.listeners.set(event, listener);
  }

  emit(event, data) {
    this.listeners.get(event)?.(data);
  }

  async request(method, path, body) {
    let response;
    try {
      response = await fetch(path, {
        method,
        headers: { 'Content-Type': 'application/json', 'X-Session': this.token ?? '' },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch {
      throw new ApiError('Serveur injoignable.');
    }
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new ApiError(data.error ?? `Erreur ${response.status}`, response.status);
    return data;
  }

  async login(name, token) {
    this.token = token;
    return this.request('POST', '/api/login', { name });
  }

  async logout() {
    this.close();
    await this.request('POST', '/api/logout', {}).catch(() => {});
    this.token = null;
  }

  connect() {
    this.close();
    const source = new EventSource(`/api/events?token=${encodeURIComponent(this.token)}`);
    this.source = source;
    for (const event of EVENTS) {
      source.addEventListener(event, (message) => this.emit(event, JSON.parse(message.data)));
    }
    source.onopen = () => this.emit('link', 'online');
    source.onerror = () => {
      // CLOSED : le serveur a refusé (session inconnue) ; sinon le navigateur réessaie seul.
      this.emit('link', source.readyState === EventSource.CLOSED ? 'lost' : 'reconnecting');
    };
  }

  close() {
    this.source?.close();
    this.source = null;
  }

  challenge(name) {
    return this.request('POST', '/api/challenge', { to: name });
  }

  acceptChallenge(id) {
    return this.request('POST', '/api/challenge/accept', { id });
  }

  declineChallenge(id) {
    return this.request('POST', '/api/challenge/decline', { id });
  }

  move(uci) {
    return this.request('POST', '/api/move', { uci });
  }

  resign() {
    return this.request('POST', '/api/resign', {});
  }

  games() {
    return this.request('GET', '/api/games');
  }

  game(id) {
    return this.request('GET', `/api/games/${encodeURIComponent(id)}`);
  }

  // --- Analyse ---------------------------------------------------------------
  // Les résultats du moteur arrivent ensuite par les événements "analysis" et "review".

  // Coups légaux et état d'une position quelconque.
  position(fen) {
    return this.request('POST', '/api/analysis/position', { fen });
  }

  // Joue un coup sur le plateau d'analyse ; renvoie le coup et la position obtenue.
  analysisMove(fen, uci) {
    return this.request('POST', '/api/analysis/move', { fen, uci });
  }

  // Lance l'analyse en direct d'une position (remplace la précédente).
  analyse(fen, lines = 3) {
    return this.request('POST', '/api/analysis/live', { fen, lines });
  }

  stopAnalysis() {
    return this.request('POST', '/api/analysis/stop', {});
  }

  // Appréciation de chaque coup d'une ligne jouée sur le plateau, comme dans un bilan :
  // { moves: [{ class, best, opening }], opening }, ou { replaced: true } si une autre demande a suivi.
  judge(fen, moves) {
    return this.request('POST', '/api/analysis/judge', { fen, moves });
  }

  // Bilan d'une partie enregistrée : renvoyé s'il existe déjà, lancé sinon.
  review(id) {
    return this.request('POST', '/api/review', { id });
  }

  // --- Import ----------------------------------------------------------------

  // Dernières parties d'un joueur de Chess.com : { player, games }, chaque partie avec son PGN.
  chesscomGames(username) {
    return this.request('POST', '/api/import/chesscom', { username });
  }

  // Enregistre la partie décrite par un PGN ; renvoie { id }.
  importPgn(pgn) {
    return this.request('POST', '/api/import/pgn', { pgn });
  }
}
