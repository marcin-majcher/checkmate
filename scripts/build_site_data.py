#!/usr/bin/env python3
"""Build docs/data/positions.json from the puzzle set and the equal (decoy) set.

Usage: build_site_data.py PUZZLES.csv EQUAL.csv PREDECESSORS.csv OUT.json

Every entry is the position shown to the solver, the opponent's last move and
the board before that move (`pre`), so that the site can play the move out.
Puzzles come with their last move. The eval database has no games, only
positions, so for equal positions it comes from PREDECESSORS.csv: positions of
the same database from which one move gives the equal position
(find_predecessors.py). The equal set is chosen so that every position has
one; a position without it is an error, because a missing last move would
give the answer away.
"""
import csv
import json
import random
import sys
import zlib
from collections import Counter, defaultdict

import chess


def move_kind(board, move):
    """(piece that moves, piece it captures or 0)"""
    captured = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square) or 0
    return board.piece_type_at(move.from_square), captured


def main():
    puzzles_csv, equal_csv, predecessors_csv, out = sys.argv[1:5]
    positions = []
    kinds = {'puzzles': Counter(), 'equal': Counter()}
    ratings = []
    for row in csv.DictReader(open(puzzles_csv, newline='')):
        b = chess.Board(row['FEN'])
        moves = row['Moves'].split()
        first = chess.Move.from_uci(moves[0])
        kinds['puzzles'][move_kind(b, first)] += 1
        pre = b.board_fen()
        b.push(first)
        ratings.append(int(row['Rating']))
        positions.append({'id': 'p_' + row['PuzzleId'], 't': 'p', 'fen': b.fen(),
                          'last': moves[0][:4], 'pre': pre, 'sol': moves[1:],
                          'r': int(row['Rating']), 'th': row['Themes'].split()})

    predecessors = defaultdict(list)
    for row in csv.DictReader(open(predecessors_csv, newline='')):
        predecessors[row['FEN']].append((row['PreFEN'], row['Move']))
    equal = list(csv.DictReader(open(equal_csv, newline='')))
    # harder decoys (more bait) get the higher ratings of the puzzle range
    ratings.sort()
    order = sorted(range(len(equal)), key=lambda i: (float(equal[i]['BaitWeight']),
                                                     zlib.crc32(equal[i]['FEN'].encode())))
    rating_of = {i: ratings[min(len(ratings) - 1, k * len(ratings) // len(equal))]
                 for k, i in enumerate(order)}
    for i, row in enumerate(equal):
        b = chess.Board(row['FEN'])
        if row['FEN'] not in predecessors:
            sys.exit(f"no predecessor for {row['FEN']}")
        # several predecessors: always the same pseudo-random one
        rng = random.Random(zlib.crc32(row['FEN'].encode()))
        pre_fen, uci = rng.choice(sorted(predecessors[row['FEN']]))
        pre = chess.Board(pre_fen)
        move = chess.Move.from_uci(uci)
        kinds['equal'][move_kind(pre, move)] += 1
        after = pre.copy(stack=False)
        after.push(move)
        if after.epd(en_passant='legal') != b.epd(en_passant='legal'):
            sys.exit(f"{pre_fen} {uci} does not give {row['FEN']}")
        positions.append({'id': 'e_%08x' % zlib.crc32(row['FEN'].encode()), 't': 'e',
                          'fen': b.fen(), 'last': uci[:4], 'pre': pre.board_fen(),
                          'ok': row['AcceptableMovesSAN'].split(),
                          'bait': row['BaitMovesSAN'].split(),
                          'line': row['BestLineSAN'], 'cp': int(row['EvalCp']),
                          'r': rating_of[i]})
    with open(out, 'w') as f:
        json.dump({'version': 1, 'positions': positions}, f, separators=(',', ':'))
    print(f"{len(positions)} positions, {len(equal)} of them equal")
    # the played-out last move must not tell the two sets apart
    for name, count in kinds.items():
        total = sum(count.values()) or 1
        moved = ' '.join(f"{chess.piece_symbol(pt)}:{sum(n for k, n in count.items() if k[0] == pt) / total:.0%}"
                         for pt in chess.PIECE_TYPES)
        taken = ' '.join(f"{chess.piece_symbol(pt)}:{sum(n for k, n in count.items() if k[1] == pt) / total:.0%}"
                         for pt in chess.PIECE_TYPES[:5])
        print(f"last move, {name:7}: moved {moved} | captured {taken}")


if __name__ == '__main__':
    main()
