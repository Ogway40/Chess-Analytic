// Dessin des pièces avec les symboles d'échecs Unicode.
// Une pièce blanche superpose deux symboles : la forme pleine (en blanc) et le
// contour (en sombre), ce qui donne un rendu net sur les cases claires et foncées.

import { h } from '../dom.js';

const SOLID = { k: '♚', q: '♛', r: '♜', b: '♝', n: '♞', p: '♟' };
const OUTLINE = { k: '♔', q: '♕', r: '♖', b: '♗', n: '♘', p: '♙' };
const AS_TEXT = '︎'; // empêche l'affichage du pion en émoji

export function pieceElement(piece) {
  const kind = piece.toLowerCase();
  const white = piece !== kind;
  const node = h('span', { class: `piece ${white ? 'white' : 'black'}` }, SOLID[kind] + AS_TEXT);
  if (white) node.dataset.outline = OUTLINE[kind] + AS_TEXT;
  return node;
}
