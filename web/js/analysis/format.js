// Mise en forme de ce que renvoie l'analyse : appréciations des coups et évaluations.

// Appréciations, dans l'ordre d'affichage (de la meilleure à la pire).
// `phrase` complète « Nf3 … » dans le commentaire d'un coup.
export const CLASSES = {
  brilliant: { label: 'Brillant', symbol: '!!', color: '#1fb8a6', phrase: 'est un coup brillant' },
  great: { label: 'Très bon coup', symbol: '!', color: '#5b9bd5', phrase: 'est un très bon coup' },
  best: { label: 'Meilleur coup', symbol: '★', color: '#6dbb5a', phrase: 'est le meilleur coup' },
  excellent: { label: 'Excellent', symbol: '✓', color: '#8cc474', phrase: 'est un excellent coup' },
  good: { label: 'Bon', symbol: '+', color: '#9fb38c', phrase: 'est un bon coup' },
  book: { label: 'Théorique', symbol: '≡', color: '#c9a27a', phrase: 'est un coup théorique' },
  forced: { label: 'Forcé', symbol: '→', color: '#9aa1ad', phrase: 'était le seul coup possible' },
  inaccuracy: { label: 'Imprécision', symbol: '?!', color: '#e8c33d', phrase: 'est une imprécision' },
  mistake: { label: 'Erreur', symbol: '?', color: '#f0913a', phrase: 'est une erreur' },
  miss: { label: 'Occasion manquée', symbol: '✗', color: '#e86a8a', phrase: 'est une occasion manquée' },
  blunder: { label: 'Gaffe', symbol: '??', color: '#e2483d', phrase: 'est une gaffe' },
};

// Les coups dont on montre la meilleure alternative et qu'on signale sur la courbe.
export const FAULTS = ['inaccuracy', 'mistake', 'miss', 'blunder'];
export const HIGHLIGHTS = ['brilliant', 'great', 'mistake', 'miss', 'blunder'];
// Les coups auxquels il n'y avait rien de mieux à opposer : on ne leur cherche pas d'alternative.
export const FLAWLESS = ['brilliant', 'great', 'best', 'book'];

export const BEST_ARROW = '#6dbb5a';

// Évaluation lisible, du point de vue des Blancs : "+0.3", "-1.2", "+M3", "1-0"…
// `evaluation` porte { cp, mate, win } et éventuellement `over`.
export function evalLabel(evaluation) {
  if (!evaluation) return '';
  const { cp, mate, win, over } = evaluation;
  if (over === 'checkmate' || mate === 0) return win >= 0.5 ? '1-0' : '0-1';
  if (over) return '½-½';
  if (mate != null) return `${mate > 0 ? '+' : '-'}M${Math.abs(mate)}`;
  if (cp == null) return '';
  const pawns = cp / 100;
  if (Math.abs(pawns) < 0.05) return '0.0';
  return `${pawns > 0 ? '+' : '-'}${Math.abs(pawns).toFixed(1)}`;
}

// Numérote une suite de coups en notation algébrique à partir d'une position :
// "12. Nf3 Nc6 13. d4", ou "12… Nc6 13. d4" si c'est aux Noirs de jouer.
export function numberedLine(fen, sans) {
  const fields = fen.split(' ');
  let number = Number(fields[5]) || 1;
  let white = fields[1] !== 'b';
  const parts = [];
  sans.forEach((san, index) => {
    if (white) parts.push(`${number}. ${san}`);
    else parts.push(index === 0 ? `${number}… ${san}` : san);
    if (!white) number += 1;
    white = !white;
  });
  return parts.join(' ');
}
