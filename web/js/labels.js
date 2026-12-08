// Libellés en français pour les résultats de partie.

const REASONS = {
  checkmate: 'par échec et mat',
  resignation: 'par abandon',
  abandonment: 'par forfait (joueur déconnecté)',
  stalemate: 'par pat',
  repetition: 'par triple répétition',
  fifty_moves: 'par la règle des 50 coups',
  insufficient_material: 'par manque de matériel',
  // Parties importées (jouées à la pendule sur un autre site).
  time: 'au temps',
  agreement: 'par accord mutuel',
  time_insufficient: 'au temps, matériel insuffisant',
};

const SOURCES = { 'chess.com': 'Chess.com', lichess: 'Lichess', pgn: 'PGN' };

export function reasonLabel(reason) {
  return REASONS[reason] ?? '';
}

// D'où vient une partie importée ; rien pour une partie jouée ici.
export function sourceLabel(source) {
  return SOURCES[source] ?? '';
}

export function resultLabel(result) {
  return result === '1/2-1/2' ? '½-½' : result;
}

// Résumé d'une partie terminée ; `game.you` n'existe que pour une partie qu'on vient de jouer.
export function outcome(game) {
  const detail = reasonLabel(game.reason);
  if (game.result === '1/2-1/2') return { title: 'Partie nulle', detail, tone: 'draw' };
  const winner = game.result === '1-0' ? 'w' : 'b';
  if (game.you) {
    const won = game.you === winner;
    return { title: won ? 'Victoire' : 'Défaite', detail, tone: won ? 'win' : 'loss' };
  }
  return { title: `Victoire des ${winner === 'w' ? 'Blancs' : 'Noirs'}`, detail, tone: 'draw' };
}

export function dateLabel(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleString('fr-FR', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}
