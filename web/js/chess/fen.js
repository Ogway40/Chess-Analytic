// Lecture d'une position FEN. Le navigateur ne connaît pas les règles : le
// serveur lui envoie la position après chaque coup et la liste des coups légaux.

export const FILES = 'abcdefgh';

export function isWhite(piece) {
  return piece === piece.toUpperCase();
}

// Renvoie { pieces: Map("e4" -> "P"), turn: "w" | "b" }.
export function parseFen(fen) {
  const [placement, turn] = fen.split(' ');
  const pieces = new Map();
  placement.split('/').forEach((row, index) => {
    const rank = 8 - index;
    let file = 0;
    for (const char of row) {
      if (char >= '1' && char <= '8') {
        file += Number(char);
      } else {
        pieces.set(FILES[file] + rank, char);
        file += 1;
      }
    }
  });
  return { pieces, turn };
}
