#!/usr/bin/env python3
"""Find real predecessors of the equal positions inside the eval database:
positions from which one legal move gives exactly one of the equal positions.

Usage: find_predecessors.py EVAL.jsonl.zst EQUAL.csv OUT.csv
       find_predecessors.py --selftest PUZZLES.csv

The eval database has no game ids, only positions. But people analyse whole
games and lines, so the position one move earlier is usually in it as well.
build_site_data.py uses these to show the last move of an equal position.
"""
import csv
import json
import subprocess
import sys
import time

import chess

BB = chess.BB_SQUARES
PROMO = (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)


def predecessor_keys(cur):
    """'board side' of every position that could precede `cur` (a superset;
    hits are verified by playing the move)."""
    them, us = not cur.turn, cur.turn          # `them` has just moved
    step = 8 if them == chess.WHITE else -8
    occ = cur.occupied
    side = ' w' if them == chess.WHITE else ' b'
    base = chess.BaseBoard(cur.board_fen())
    keys = set()

    def emit(*changes):
        b = base.copy()
        for sq, piece in changes:
            if piece is None:
                b.remove_piece_at(sq)
            else:
                b.set_piece_at(sq, piece)
        keys.add(b.board_fen() + side)

    def diagonals(to):
        for df in (-1, 1):
            f = chess.square_file(to) + df
            if 0 <= f < 8:
                frm = chess.square(f, chess.square_rank(to - step))
                if not occ & BB[frm]:
                    yield frm

    pawn = chess.Piece(chess.PAWN, them)
    for to in chess.SquareSet(cur.occupied_co[them]):
        piece = cur.piece_at(to)
        pt = piece.piece_type
        rank = chess.square_rank(to)
        rel = rank if them == chess.WHITE else 7 - rank
        taken = [chess.Piece(c, us) for c in PROMO]
        if rank not in (0, 7):
            taken.append(chess.Piece(chess.PAWN, us))
        if pt == chess.PAWN:
            if rel < 2:
                continue
            if not occ & BB[to - step]:
                emit((to, None), (to - step, piece))
                if rel == 3 and not occ & BB[to - 2 * step]:
                    emit((to, None), (to - 2 * step, piece))
            for frm in diagonals(to):
                for c in taken:
                    emit((to, c), (frm, piece))
                if rel == 5 and not occ & BB[to - step]:      # en passant
                    emit((to, None), (frm, piece), (to - step, chess.Piece(chess.PAWN, us)))
            continue
        for frm in chess.SquareSet(cur.attacks_mask(to) & ~occ):
            emit((to, None), (frm, piece))
            for c in taken:
                emit((to, c), (frm, piece))
        if rel == 7 and pt in PROMO:                          # promotion
            if not occ & BB[to - step]:
                emit((to, None), (to - step, pawn))
            for frm in diagonals(to):
                for c in taken:
                    emit((to, c), (frm, pawn))
    r = 0 if them == chess.WHITE else 7
    king, rook = chess.Piece(chess.KING, them), chess.Piece(chess.ROOK, them)
    for kf, rf, r0, empty in ((6, 5, 7, (4, 7)), (2, 3, 0, (0, 1, 4))):   # castling
        k, rk = chess.square(kf, r), chess.square(rf, r)
        if cur.piece_at(k) == king and cur.piece_at(rk) == rook and \
                not any(occ & BB[chess.square(f, r)] for f in empty):
            emit((k, None), (rk, None), (chess.square(4, r), king), (chess.square(r0, r), rook))
    return keys


def selftest(puzzles_csv):
    kinds, miss, total = {}, 0, 0
    for row in csv.DictReader(open(puzzles_csv, newline='')):
        b = chess.Board(row['FEN'])
        for uci in row['Moves'].split():          # every move of every puzzle is a known predecessor pair
            m = chess.Move.from_uci(uci)
            key = b.board_fen() + (' w' if b.turn else ' b')
            kind = ('castle' if b.is_castling(m) else 'ep' if b.is_en_passant(m) else
                    'promo' if m.promotion else 'capture' if b.is_capture(m) else 'quiet')
            b.push(m)
            total += 1
            kinds[kind] = kinds.get(kind, 0) + 1
            if key not in predecessor_keys(b):
                miss += 1
                print('MISSED', kind, key, uci)
    print(f"selftest: {total} known moves {kinds}, missed {miss}")
    return miss


def main():
    if sys.argv[1] == '--selftest':
        sys.exit(1 if selftest(sys.argv[2]) else 0)
    src, equal_csv, out = sys.argv[1:4]
    cand = {}                                     # key -> [(normalised epd, FEN as in the csv)]
    for row in csv.DictReader(open(equal_csv, newline='')):
        b = chess.Board(row['FEN'])
        target = (b.epd(en_passant='legal'), row['FEN'])
        for key in predecessor_keys(b):
            cand.setdefault(key.encode(), []).append(target)
    print(f"{len(cand):,} candidate keys", flush=True)
    proc = subprocess.Popen(['zstd', '-dc', src], stdout=subprocess.PIPE, bufsize=1 << 24)
    t0 = time.time()
    hits = n = 0
    found = set()
    with open(out, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['FEN', 'PreFEN', 'Move'])
        for line in proc.stdout:              # every line starts with {"fen":"
            n += 1
            key = line[8:line.find(b' ', 8) + 2]
            if key in cand:
                pre = json.loads(line)['fen']
                b = chess.Board(pre)
                targets = dict(cand[key])
                for m in list(b.legal_moves):
                    b.push(m)
                    fen = targets.get(b.epd(en_passant='legal'))
                    b.pop()
                    if fen:
                        hits += 1
                        found.add(fen)
                        w.writerow([fen, pre, m.uci()])
            if n % 20_000_000 == 0:
                print(f"{time.time() - t0:6.0f}s lines={n:,} predecessors={hits:,} "
                      f"positions covered={len(found)}", flush=True)
    print(f"done {time.time() - t0:.0f}s lines={n:,} predecessors={hits:,} "
          f"positions covered={len(found)}", flush=True)


if __name__ == '__main__':
    main()
