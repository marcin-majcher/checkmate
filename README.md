# Checkmate – trening rozpoznawania taktyki

Strona do treningu szachowego: w każdej pozycji trzeba najpierw ocenić, czy jest
taktyka, czy pozycja jest równa, a jeśli taktyka jest – znaleźć ją na szachownicy.
Postęp, kalendarz treningów i ranking są zapisywane w przeglądarce (localStorage).

Strona jest statyczna i leży w katalogu `docs/` (GitHub Pages: gałąź `main`, katalog `/docs`).

## Uruchomienie lokalne

```
cd docs && python3 -m http.server 8000
```

## Dane

- `puzzles_1800-2300_top1000.csv` – 1000 zadań z bazy lichess (ranking 1800–2300,
  niska niepewność rankingu, co najmniej 5000 rozegrań, najwyższa popularność).
- `equal_decoys_1000.csv` – 1000 pozycji równych z bazy ocen lichess: ocena w granicach ±0,5 piona,
  co najmniej dwa ruchy utrzymujące równowagę (bez „jedynych ruchów”), kuszący, ale zły ruch
  forsujący, wygląd dobrany tak, by przypominały zadania. Każda ma w bazie prawdziwą pozycję
  o jeden ruch wcześniejszą.
- `equal_predecessors.csv` – te wcześniejsze pozycje wraz z ruchem (baza nie ma identyfikatorów
  partii, ale zwykle zawiera też pozycję sprzed ruchu). Strona odgrywa z nich ostatni ruch
  przeciwnika, tak jak w zadaniach.
- `scripts/make_equal_set.sh` buduje oba pliki z bazy ocen (około 50 minut): `select_dynamic.py`
  wybiera kandydatów i pozycje, `find_predecessors.py` szuka poprzedników.
  `scripts/build_site_data.py` buduje `docs/data/positions.json`, `scripts/compare.py` porównuje
  zbiór równy z zadaniami.

Bazy źródłowe: https://database.lichess.org (CC0).

## Licencje

Kod: GPL-3.0-or-later (plik `LICENSE`). Szachownica: [chessground](https://github.com/lichess-org/chessground)
(GPL-3.0-or-later), reguły gry: [chess.js](https://github.com/jhlywa/chess.js) (BSD-2-Clause).
