"""Compare the look of the equal set with the puzzle set. Usage: compare.py PUZZLES.csv EQUAL.csv"""
import csv, os, random, statistics as s, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chess, select_dynamic as sd
def feats(b):
    mv = sd.tempting_moves(b)
    return dict(men=chess.popcount(b.occupied), mat=sd.material(b, b.turn), loose=sd.loose_value(b),
                caps=sum(1 for m in mv if m[1]), checks=sum(1 for m in mv if m[2]),
                tempting=sum(1 for m in mv if m[3]), in_check=int(b.is_check()),
                white=int(b.turn), queens=int(bool(b.queens)),
                promo=int(any(m[0].promotion for m in mv)))
P = []
for r in csv.DictReader(open(sys.argv[1])):
    b = chess.Board(r['FEN']); b.push_uci(r['Moves'].split()[0]); P.append(feats(b))
rows = list(csv.DictReader(open(sys.argv[2])))
E = [feats(chess.Board(r['FEN'])) for r in rows]
for k in P[0]:
    print(f"{k:9} puzzles {s.mean(x[k] for x in P):6.2f} ±{s.pstdev(x[k] for x in P):5.2f} | equal {s.mean(x[k] for x in E):6.2f} ±{s.pstdev(x[k] for x in E):5.2f}")
for k in ['Score', 'BaitWeight', 'BestIsQuiet', 'Depth', 'EvalCp']:
    v = [float(r[k]) for r in rows]; print(k, min(v), s.median(v), max(v), round(s.mean(v), 2))
print('acceptable moves avg', s.mean(len(r['AcceptableMovesUCI'].split()) for r in rows), 'unique FEN', len({r['FEN'] for r in rows}))
random.seed(3)
for r in random.sample(rows, 6):
    print(r['FEN'], '| ev', r['EvalCp'], '| ok:', r['AcceptableMovesSAN'], '| bait:', r['BaitMovesSAN'])
