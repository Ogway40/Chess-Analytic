// Annotations dessinées au clic droit : flèches entre deux cases et cercles
// autour d'une case. Purement visuel, rien n'est envoyé au serveur.
// S'y ajoutent les « indications » : des flèches posées par l'écran (coups du
// moteur), que les clics de l'utilisateur n'effacent pas.

const SVG = 'http://www.w3.org/2000/svg';

const COLORS = { plain: '#f0a030', shift: '#4caf6a', ctrl: '#e5534b', alt: '#4a9df0' };

// La touche tenue pendant le clic droit choisit la couleur.
export function markColor(event) {
  if (event.shiftKey) return COLORS.shift;
  if (event.ctrlKey) return COLORS.ctrl;
  if (event.altKey) return COLORS.alt;
  return COLORS.plain;
}

export class Marks {
  // `center(case)` renvoie le centre de la case en unités de cases (0 à 8),
  // selon l'orientation du plateau.
  constructor(center) {
    this.center = center;
    this.arrows = new Map(); // "e2e4" -> couleur
    this.circles = new Map(); // "e4" -> couleur
    this.preview = null; // flèche en cours de tracé : { from, to, color }
    this.hints = []; // indications : [{ from, to, color, opacity }]
    this.el = document.createElementNS(SVG, 'svg');
    this.el.setAttribute('class', 'marks');
    this.el.setAttribute('viewBox', '0 0 8 8');
  }

  toggleArrow(from, to, color) {
    toggle(this.arrows, from + to, color);
    this.render();
  }

  toggleCircle(square, color) {
    toggle(this.circles, square, color);
    this.render();
  }

  setPreview(preview) {
    if (preview?.from === this.preview?.from && preview?.to === this.preview?.to) return;
    this.preview = preview;
    this.render();
  }

  setHints(hints) {
    const same =
      hints.length === this.hints.length &&
      hints.every((hint, index) => hint.from === this.hints[index].from && hint.to === this.hints[index].to && hint.color === this.hints[index].color);
    if (same) return;
    this.hints = hints;
    this.render();
  }

  // Efface ce que l'utilisateur a dessiné (les indications restent).
  clear() {
    if (!this.arrows.size && !this.circles.size && !this.preview) return;
    this.arrows.clear();
    this.circles.clear();
    this.preview = null;
    this.render();
  }

  render() {
    const nodes = [];
    for (const { from, to, color, opacity = 0.8 } of this.hints) {
      nodes.push(arrow(this.center(from), this.center(to), color, opacity));
    }
    for (const [square, color] of this.circles) nodes.push(circle(this.center(square), color));
    for (const [move, color] of this.arrows) {
      nodes.push(arrow(this.center(move.slice(0, 2)), this.center(move.slice(2)), color, 0.85));
    }
    if (this.preview) {
      const { from, to, color } = this.preview;
      nodes.push(arrow(this.center(from), this.center(to), color, 0.5));
    }
    this.el.replaceChildren(...nodes);
  }
}

// Même couleur : on efface. Autre couleur : on remplace.
function toggle(map, key, color) {
  if (map.get(key) === color) map.delete(key);
  else map.set(key, color);
}

function circle([x, y], color) {
  const node = document.createElementNS(SVG, 'circle');
  node.setAttribute('cx', x);
  node.setAttribute('cy', y);
  node.setAttribute('r', 0.44);
  node.setAttribute('fill', 'none');
  node.setAttribute('stroke', color);
  node.setAttribute('stroke-width', 0.075);
  node.setAttribute('opacity', 0.9);
  return node;
}

// Une flèche est un seul polygone (tige + pointe) : pas de recouvrement visible
// malgré la transparence.
function arrow([x1, y1], [x2, y2], color, opacity) {
  const length = Math.hypot(x2 - x1, y2 - y1);
  const ux = (x2 - x1) / length;
  const uy = (y2 - y1) / length;
  const px = -uy; // perpendiculaire
  const py = ux;
  const shaft = 0.075; // demi-largeur de la tige
  const head = 0.2; // demi-largeur de la pointe
  const tail = [x1 + ux * 0.3, y1 + uy * 0.3];
  const tip = [x2 - ux * 0.1, y2 - uy * 0.1];
  const neck = [tip[0] - ux * 0.4, tip[1] - uy * 0.4];
  const points = [
    [tail[0] + px * shaft, tail[1] + py * shaft],
    [neck[0] + px * shaft, neck[1] + py * shaft],
    [neck[0] + px * head, neck[1] + py * head],
    tip,
    [neck[0] - px * head, neck[1] - py * head],
    [neck[0] - px * shaft, neck[1] - py * shaft],
    [tail[0] - px * shaft, tail[1] - py * shaft],
  ];
  const node = document.createElementNS(SVG, 'polygon');
  node.setAttribute('points', points.map(([x, y]) => `${x.toFixed(3)},${y.toFixed(3)}`).join(' '));
  node.setAttribute('fill', color);
  node.setAttribute('opacity', opacity);
  return node;
}
