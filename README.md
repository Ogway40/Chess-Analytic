# Chess-Analytic

Un jeu d'échecs en ligne tout simple : on choisit un pseudo et on défie les joueurs connectés.

## Lancer

Il faut seulement Python 3.10 ou plus récent. Rien à installer.

```
python3 run.py
```

Ouvrir ensuite http://localhost:8000 dans un navigateur.

Pour essayer seul, ouvrir le site dans deux onglets avec deux pseudos différents.

Les parties terminées sont enregistrées dans `data/games.json`.

## Analyse

Pour le bilan des parties et le plateau d'analyse, installer le moteur Stockfish :

```
sudo apt install stockfish
```

Sans lui, le jeu fonctionne quand même, seule l'analyse est désactivée.

Les ouvertures sont reconnues grâce à la base de [Lichess](https://github.com/lichess-org/chess-openings).
