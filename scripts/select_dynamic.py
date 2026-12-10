#!/usr/bin/env python3
"""Select equal positions that *look* tactical, as decoys for a puzzle set.

Usage:
  select_dynamic.py scan EVAL.jsonl.zst POOL.csv --puzzles PUZZLES.csv [--max-gb N]
  select_dynamic.py pick POOL.csv OUT.csv --puzzles PUZZLES.csv [--n 1000]
                         [--rounds K] [--predecessors IN.csv [--predecessors-out OUT.csv]]

`scan` reads the whole eval database once and keeps the best candidates of
every stratum. `pick` gives each puzzle its own look-alike from that pool.
With --predecessors only candidates listed there are used: those with a real
position one move earlier in the database (see find_predecessors.py), so that
the site can show a real last move; --predecessors-out saves the rows of the
chosen positions. --rounds K writes K look-alikes per puzzle instead of one:
the shortlist to look up predecessors for.
make_equal_set.sh runs the whole chain.

Training use: the output is mixed with real puzzles and the solver must first
decide "tactic or equal". So the equal positions must
  * really be equal (|eval| <= MAX_CP) in more than one way: the second best
    move is within OK_MARGIN of the best and inside the equal range itself.
    A position with a single equalising move is a find-the-only-move task,
    not an equal position,
  * not be recognisable by side features: they are drawn stratum by stratum
    so that piece count, material balance, amount of loose material and
    "in check" follow the same distribution as the puzzle set,
  * contain bait: tempting forcing moves (checks, promotions, captures that
    look like they win material) which the engine says are clearly worse.
"""
import argparse
import csv
import heapq
import random
import subprocess
import sys
import time
import zlib
from collections import defaultdict
from multiprocessing import Pool

import chess
import orjson

MAX_CP = 50          # |eval| limit, centipawns
OK_MARGIN = 30       # moves within this of the best count as acceptable answers;
                     # there must be at least two (no only-moves)
FAIL_MARGIN = 100    # a tempting move this much worse than best is "bait"
MIN_DEPTH = 24       # engine depth required to trust the eval
MIN_PVS = 3
VAL = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5,
       chess.QUEEN: 9, chess.KING: 0}
PIECES = (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)


def pv_score(pv, sign):
    """Score of a PV from the side to move's point of view (cp)."""
    if 'cp' in pv:
        return sign * pv['cp']
    return sign * (10000 if pv['mate'] > 0 else -10000)


def material(board, color):
    return sum(VAL[pt] * (len(board.pieces(pt, color)) - len(board.pieces(pt, not color)))
               for pt in PIECES)


def loose_value(board):
    """Total value of pieces under real threat (both sides): attacked and
    either undefended or attacked by something cheaper."""
    total = 0
    for sq, piece in board.piece_map().items():
        if piece.piece_type == chess.KING:
            continue
        attackers = board.attackers(not piece.color, sq)
        if not attackers:
            continue
        v = VAL[piece.piece_type]
        if not board.attackers(piece.color, sq):
            total += v if piece.piece_type != chess.PAWN else 0.5
        else:
            cheapest = min(VAL[board.piece_type_at(a)] or 99 for a in attackers)
            if cheapest < v:
                total += v - cheapest
    return total


def stratum(board):
    """Features a human could use to tell puzzle from decoy at a glance."""
    men = chess.popcount(board.occupied)
    men_b = 0 if men <= 10 else 1 if men <= 16 else 2 if men <= 22 else 3 if men <= 27 else 4
    if board.is_check():
        return (men_b, 9, 0)   # 9 = side to move is in check
    mat = material(board, board.turn)
    mat_b = -1 if mat <= -2 else 1 if mat >= 2 else 0
    loose = loose_value(board)
    loose_b = 0 if loose < 1 else 1 if loose < 4 else 2 if loose < 8 else 3
    return (men_b, mat_b, loose_b)


def tempting_moves(board):
    """Forcing moves with a weight saying how much they invite calculation:
    1   = looks like it wins something or checks for free (promotion, capture
          of a free or more valuable piece, check that does not hang the piece)
    0.5 = sacrifice next to the enemy king (check or capture)
    0   = everything else, including checks that just give a piece away.
    Returns (move, is_capture, is_check, weight)."""
    out = []
    us = board.turn
    ek = board.king(not us)
    for mv in board.legal_moves:
        chk = board.gives_check(mv)
        cap = board.is_capture(mv)
        w = 0.0
        if mv.promotion:
            # only queening tempts; underpromotions would count one pawn four times
            w = 1.0 if mv.promotion == chess.QUEEN else 0.0
        elif cap or chk:
            to = mv.to_square
            av = VAL[board.piece_type_at(mv.from_square)]
            vv = VAL[board.piece_type_at(to) or chess.PAWN] if cap else 0
            enemy = board.attackers(not us, to)
            if not enemy:
                hangs = False
            else:
                own = board.attackers(us, to) - chess.BB_SQUARES[mv.from_square]
                cheapest = min(VAL[board.piece_type_at(q)] or 99 for q in enemy)
                hangs = av > vv and (not own or cheapest < av)
            if not hangs and (chk or not enemy or vv > av):
                w = 1.0
            elif hangs and ek is not None and chess.square_distance(to, ek) <= 1:
                w = 0.5
        out.append((mv, cap, chk, w))
    return out


def score_position(fen, ev):
    pvs = ev['pvs']
    sign = 1 if fen.split(' ', 2)[1] == 'w' else -1
    board = chess.Board(fen)
    if not board.is_valid():
        return None

    first = {}
    for p in pvs:
        u = p['line'].split(' ', 1)[0]
        try:
            first[board.parse_uci(u)] = pv_score(p, sign)
        except ValueError:
            return None
    ranked = sorted(first.items(), key=lambda kv: -kv[1])
    if len(ranked) < MIN_PVS:
        return None
    best_mv, s_best = ranked[0]
    if s_best - ranked[1][1] > OK_MARGIN or ranked[1][1] < -MAX_CP:
        return None
    s_floor = ranked[-1][1]          # unlisted moves score at most this

    moves = tempting_moves(board)
    caps = sum(1 for _, c, _, _ in moves if c)
    checks = sum(1 for _, _, k, _ in moves if k)
    bait = []
    bait_w = 0.0
    for mv, cap, chk, w in moves:
        if w and s_best - first.get(mv, s_floor) >= FAIL_MARGIN:
            bait.append(mv)
            bait_w += w
    if bait_w < 1:
        return None
    best_quiet = not (board.is_capture(best_mv) or board.gives_check(best_mv))

    line = pvs[0]['line'].split() if first.get(best_mv) == pv_score(pvs[0], sign) else None
    if line is None:
        line = next(p['line'].split() for p in pvs
                    if board.parse_uci(p['line'].split(' ', 1)[0]) == best_mv)
    b = board.copy(stack=False)
    san = []
    try:
        for u in line[:6]:
            mv = b.parse_uci(u)
            san.append(b.san(mv))
            b.push(mv)
    except ValueError:
        return None

    # few score levels on purpose: within a level the choice is made later
    # by similarity to the puzzle set, not by "more contact is better"
    total = 80 * min(bait_w, 2) / 2 + 20 * best_quiet

    ok = [m for m, s in ranked if s_best - s <= OK_MARGIN]
    return (round(total, 2), fen, sign * s_best, ev['depth'],
            ' '.join(m.uci() for m in ok), ' '.join(board.san(m) for m in ok),
            ' '.join(board.san(m) for m in bait), ' '.join(san), ' '.join(line),
            bait_w, int(best_quiet), caps, checks, loose_value(board),
            material(board, board.turn), chess.popcount(board.occupied),
            int(board.is_check()), pawn_key(board), stratum(board))


def pawn_key(board):
    """Pawn structure: the final set has no two positions sharing one."""
    return f"{int(board.pieces(chess.PAWN, True))}-{int(board.pieces(chess.PAWN, False))}"


def process_chunk(chunk):
    out = []
    n = n_equal = 0
    for raw in chunk.split(b'\n'):
        if not raw:
            continue
        n += 1
        try:
            d = orjson.loads(raw)
        except orjson.JSONDecodeError:
            continue
        best = None
        for ev in d['evals']:
            if len(ev['pvs']) >= MIN_PVS and ev['depth'] >= MIN_DEPTH:
                # prefer more alternatives, then depth: bait needs a wide view
                if best is None or (len(ev['pvs']), ev['depth']) > (len(best['pvs']), best['depth']):
                    best = ev
        if best is None:
            continue
        top = best['pvs'][0]
        if 'cp' not in top or abs(top['cp']) > MAX_CP:
            continue
        # the deepest eval overall must agree that the position is equal
        dt = max(d['evals'], key=lambda e: e['depth'])['pvs'][0]
        if 'cp' not in dt or abs(dt['cp']) > MAX_CP:
            continue
        n_equal += 1
        try:
            r = score_position(d['fen'], best)
        except Exception:
            r = None
        if r:
            out.append(r)
    return n, n_equal, out


def chunks(stream, max_bytes, size=8 << 20):
    tail = b''
    read = 0
    while True:
        block = stream.read(size)
        if not block:
            break
        read += len(block)
        block = tail + block
        cut = block.rfind(b'\n')
        if cut < 0:
            tail = block
            continue
        tail = block[cut + 1:]
        yield block[:cut]
        if max_bytes and read >= max_bytes:
            return
    # a truncated last line (partial download) is dropped on purpose


def puzzle_targets(path, n):
    """One target per puzzle: the look of the position shown to the solver
    (FEN after the opponent's first move). Each target later gets its own
    look-alike equal position."""
    targets = []
    with open(path, newline='') as f:
        for row in csv.DictReader(f):
            b = chess.Board(row['FEN'])
            b.push_uci(row['Moves'].split()[0])
            mv = tempting_moves(b)
            targets.append({
                'stratum': stratum(b),
                'caps': sum(1 for m in mv if m[1]),
                'checks': sum(1 for m in mv if m[2]),
                'loose': loose_value(b),
                'mat': material(b, b.turn),
                'men': chess.popcount(b.occupied),
                'queens': bool(b.queens),
                'promo': pawn_on_seventh(b.board_fen(), b.turn),
                'white': b.turn,
            })
    rng = random.Random(0)
    rng.shuffle(targets)
    return targets[:n] if n else targets


def pawn_on_seventh(placement, white_to_move):
    """Side to move has a pawn one step from promotion (a strong visual cue)."""
    rows = placement.split('/')
    return 'P' in rows[1] if white_to_move else 'p' in rows[6]


def distance(t, r):
    """How different candidate r looks from puzzle target t (lower = closer).
    A better bait score buys a little distance."""
    fen = r[1]
    placement, turn = fen.split(' ', 2)[:2]
    return (abs(r[11] - t['caps']) + abs(r[12] - t['checks'])
            + 0.5 * abs(r[14] - t['mat']) + 0.3 * abs(r[15] - t['men'])
            + 0.2 * abs(r[13] - t['loose'])
            + 2.0 * (('q' in placement.lower()) != t['queens'])
            + 3.0 * (pawn_on_seventh(placement, turn == 'w') != t['promo'])
            + 1.0 * ((turn == 'w') != t['white'])
            - r[0] / 200)


FIELDS = ['FEN', 'EvalCp', 'Depth', 'SideToMove', 'AcceptableMovesUCI',
          'AcceptableMovesSAN', 'BaitMovesSAN', 'BestLineSAN', 'BestLineUCI',
          'Score', 'BaitWeight', 'BestIsQuiet', 'Captures', 'Checks',
          'LooseValue', 'MaterialStm', 'Men', 'InCheck']


def write_rows(path, rows):
    rows = sorted(rows, key=lambda r: zlib.crc32(r[1].encode()))
    with open(path, 'w', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(FIELDS)
        for r in rows:
            (total, fen, cp, depth, ok_uci, ok_san, bait_san, san, uci, bait_w,
             quiet, caps, checks, loose, mat, men, chk, _, _) = r
            w.writerow([fen, cp, depth, fen.split()[1], ok_uci, ok_san, bait_san,
                        san, uci, total, bait_w, quiet, caps, checks,
                        loose, mat, men, chk])


def read_rows(path):
    """Candidates as score_position() returns them, from a csv of write_rows()."""
    rows = []
    with open(path, newline='') as f:
        for d in csv.DictReader(f):
            b = chess.Board(d['FEN'])
            rows.append((float(d['Score']), d['FEN'], int(d['EvalCp']), int(d['Depth']),
                         d['AcceptableMovesUCI'], d['AcceptableMovesSAN'], d['BaitMovesSAN'],
                         d['BestLineSAN'], d['BestLineUCI'], float(d['BaitWeight']),
                         int(d['BestIsQuiet']), int(d['Captures']), int(d['Checks']),
                         float(d['LooseValue']), int(d['MaterialStm']), int(d['Men']),
                         int(d['InCheck']), pawn_key(b), stratum(b)))
    return rows


def scan(a):
    strata = {t['stratum'] for t in puzzle_targets(a.puzzles, 0)}
    heaps = {k: [] for k in strata}

    proc = subprocess.Popen(['zstd', '-dc', a.src], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, bufsize=0)
    tot = tot_eq = tot_cand = 0
    t0 = time.time()
    with Pool(a.workers) as pool:
        it = pool.imap_unordered(process_chunk,
                                 chunks(proc.stdout, int(a.max_gb * 1e9)))
        for i, (n, n_eq, out) in enumerate(it):
            tot += n
            tot_eq += n_eq
            tot_cand += len(out)
            for r in out:
                heap = heaps.get(r[-1])
                if heap is None:
                    continue
                # ties between equal scores are broken pseudo-randomly
                item = (r[0], zlib.crc32(r[1].encode()), r)
                if len(heap) < a.keep:
                    heapq.heappush(heap, item)
                elif item > heap[0]:
                    heapq.heapreplace(heap, item)
            if i % 200 == 0:
                print(f"{time.time()-t0:7.0f}s lines={tot:,} equal={tot_eq:,} "
                      f"cand={tot_cand:,}", file=sys.stderr, flush=True)
    proc.kill()
    kept = [item[2] for heap in heaps.values() for item in heap]
    write_rows(a.out, kept)
    print(f"done {time.time()-t0:.0f}s lines={tot:,} equal={tot_eq:,} "
          f"cand={tot_cand:,} kept={len(kept)} strata={len(heaps)}", file=sys.stderr)


def match(targets, pools, banned):
    """One candidate per puzzle target: the closest unused one of its stratum.
    Returns the candidates and how many had to come from another stratum."""
    used_fens = set(banned)
    used_pawns = set()
    picked = []
    unmatched = []

    def take(t, pool):
        best = None
        for r in pool:
            if r[1] in used_fens or r[-2] in used_pawns:
                continue
            d = distance(t, r)
            if best is None or d < best[0]:
                best = (d, r)
        if best is None:
            return False
        used_fens.add(best[1][1])
        used_pawns.add(best[1][-2])
        picked.append(best[1])
        return True

    for t in targets:
        if not take(t, pools.get(t['stratum'], ())):
            unmatched.append(t)
    everything = [r for pool in pools.values() for r in pool]
    outside = sum(take(t, everything) for t in unmatched)
    return picked, outside, len(unmatched) - outside


def pick(a):
    targets = puzzle_targets(a.puzzles, a.n)
    rows = read_rows(a.pool)
    n_pool = len(rows)
    predecessors = []
    if a.predecessors:
        with open(a.predecessors, newline='') as f:
            predecessors = list(csv.DictReader(f))
        real = {d['FEN'] for d in predecessors}
        rows = [r for r in rows if r[1] in real]
    pools = defaultdict(list)
    for r in rows:
        pools[r[-1]].append(r)
    picked = []
    outside = missing = 0
    for _ in range(a.rounds):
        got, out, miss = match(targets, pools, {r[1] for r in picked})
        picked += got
        outside += out
        missing += miss
    write_rows(a.out, picked)
    if a.predecessors_out:
        chosen = {r[1] for r in picked}
        with open(a.predecessors_out, 'w', newline='') as f:
            w = csv.DictWriter(f, ['FEN', 'PreFEN', 'Move'], lineterminator='\n')
            w.writeheader()
            w.writerows(d for d in predecessors if d['FEN'] in chosen)
    print(f"pool={n_pool} usable={len(rows)} picked={len(picked)} "
          f"matched_outside_stratum={outside} unmatched={missing}", file=sys.stderr)
    if missing:
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    sp = sub.add_parser('scan')
    sp.add_argument('src')
    sp.add_argument('out')
    sp.add_argument('--puzzles', required=True)
    sp.add_argument('--max-gb', type=float, default=0, help='stop after N GB decompressed')
    sp.add_argument('--keep', type=int, default=3000, help='candidates kept per stratum')
    sp.add_argument('--workers', type=int, default=10)
    sp.set_defaults(run=scan)
    pp = sub.add_parser('pick')
    pp.add_argument('pool')
    pp.add_argument('out')
    pp.add_argument('--puzzles', required=True)
    pp.add_argument('--n', type=int, default=1000)
    pp.add_argument('--rounds', type=int, default=1, help='look-alikes per puzzle')
    pp.add_argument('--predecessors', help='use only positions listed in this csv')
    pp.add_argument('--predecessors-out', help='write the rows of the chosen positions here')
    pp.set_defaults(run=pick)
    a = ap.parse_args()
    a.run(a)


if __name__ == '__main__':
    main()
