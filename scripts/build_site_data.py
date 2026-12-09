#!/usr/bin/env python3
"""Build docs/data/positions.json from the puzzle set and the equal (decoy) set.

Usage: build_site_data.py PUZZLES.csv EQUAL.csv OUT.json

Every entry is the position shown to the solver plus the opponent's last move.
Puzzles have a real last move. The eval database has none, so for equal
positions a legal-looking last move is synthesised (a piece of the opponent
"un-moved" to a square it could have come from); otherwise a missing
highlight would give the answer away.
"""
import csv
import json
import random
import sys
import zlib
from collections import Counter

import chess


def unmoves(cur):
    """Candidate last moves (from, to, piece_type) of the side that just moved."""
    opp = not cur.turn
    if cur.ep_square is not None:
        to = cur.ep_square + (8 if opp == chess.WHITE else -8)
        frm = cur.ep_square - (8 if opp == chess.WHITE else -8)
        return [(frm, to, chess.PAWN)]
    out = []
    occ = cur.occupied
    step = 8 if opp == chess.WHITE else -8
    for to in chess.SquareSet(cur.occupied_co[opp]):
        pt = cur.piece_type_at(to)
        if pt == chess.KING and cur.has_castling_rights(opp):
            continue
        if pt == chess.ROOK and cur.castling_rights & chess.BB_SQUARES[to]:
            continue
        if pt == chess.PAWN:
            rank = chess.square_rank(to) if opp == chess.WHITE else 7 - chess.square_rank(to)
            cands = []
            if rank >= 2 and not occ & chess.BB_SQUARES[to - step]:
                cands.append(to - step)
                if rank == 3 and not occ & chess.BB_SQUARES[to - 2 * step]:
                    cands.append(to - 2 * step)
            if rank >= 2 and chess.popcount(cur.occupied_co[cur.turn]) < 16:
                for df in (-1, 1):
                    f = chess.square_file(to) + df
                    if 0 <= f < 8:
                        frm = chess.square(f, chess.square_rank(to - step))
                        if not occ & chess.BB_SQUARES[frm]:
                            cands.append(frm)
        else:
            cands = list(chess.SquareSet(cur.attacks_mask(to) & ~occ))
        for frm in cands:
            pre = cur.copy(stack=False)
            piece = pre.remove_piece_at(to)
            pre.set_piece_at(frm, piece)
            if pt == chess.PAWN and chess.square_file(frm) != chess.square_file(to):
                # a pawn capture needs something to capture; which piece is unknown
                pre.set_piece_at(to, chess.Piece(chess.KNIGHT, cur.turn))
            pre.turn = opp
            pre.ep_square = None
            if pre.is_valid() and chess.Move(frm, to) in pre.legal_moves:
                out.append((frm, to, pt))
    return out


def main():
    puzzles_csv, equal_csv, out = sys.argv[1:4]
    positions = []
    last_piece = Counter()
    ratings = []
    for row in csv.DictReader(open(puzzles_csv, newline='')):
        b = chess.Board(row['FEN'])
        moves = row['Moves'].split()
        first = chess.Move.from_uci(moves[0])
        last_piece[b.piece_type_at(first.from_square)] += 1
        b.push(first)
        ratings.append(int(row['Rating']))
        positions.append({'id': 'p_' + row['PuzzleId'], 't': 'p', 'fen': b.fen(),
                          'last': moves[0][:4], 'sol': moves[1:],
                          'r': int(row['Rating']), 'th': row['Themes'].split()})

    equal = list(csv.DictReader(open(equal_csv, newline='')))
    # harder decoys (more bait) get the higher ratings of the puzzle range
    ratings.sort()
    order = sorted(range(len(equal)), key=lambda i: (float(equal[i]['BaitWeight']),
                                                     zlib.crc32(equal[i]['FEN'].encode())))
    rating_of = {i: ratings[min(len(ratings) - 1, k * len(ratings) // len(equal))]
                 for k, i in enumerate(order)}
    no_last = 0
    for i, row in enumerate(equal):
        b = chess.Board(row['FEN'])
        rng = random.Random(zlib.crc32(row['FEN'].encode()))
        cands = unmoves(b)
        last = None
        if cands:
            types = sorted({c[2] for c in cands})
            pt = rng.choices(types, weights=[last_piece[t] + 1 for t in types])[0]
            frm, to, _ = rng.choice(sorted(c for c in cands if c[2] == pt))
            last = chess.square_name(frm) + chess.square_name(to)
        else:
            no_last += 1
        positions.append({'id': 'e_%08x' % zlib.crc32(row['FEN'].encode()), 't': 'e',
                          'fen': b.fen(), 'last': last,
                          'ok': row['AcceptableMovesSAN'].split(),
                          'bait': row['BaitMovesSAN'].split(),
                          'line': row['BestLineSAN'], 'cp': int(row['EvalCp']),
                          'r': rating_of[i]})
    with open(out, 'w') as f:
        json.dump({'version': 1, 'positions': positions}, f, separators=(',', ':'))
    print(f"{len(positions)} positions, {no_last} equal without a last move")


if __name__ == '__main__':
    main()
