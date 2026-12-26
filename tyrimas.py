"""Pavyzdys su sugeneruotais duomenimis. Užtenka Python 3.10+ standartinės bibliotekos."""
import math
import random
from collections import Counter

EPOCHS = 40
FOLDS = 5
SEED = 2026

def read_data():
    # Išgalvotos paskaitos. Triukšmas neleidžia tobulai spėti vien pagal laiką.
    rng = random.Random(99)
    rows = []
    for lesson in range(1, 21):
        for day in range(1, 6):
            for group in range(1, 4):
                time = rng.choice(["08:00", "12:00", "17:15", "19:00"])
                size = rng.randint(1,3)
                remote = rng.random() < (0.12 + 0.30*(time >= "17:15") + 0.40*(size > 1))
                rows.append(dict(dalykas=f"D{lesson}", grupe=f"TEST-{group}", diena=str(day),
                                 saltinis="demo", pradzia=time, grupiu_kiekis=str(size),
                                 nuotoliu=str(int(remote))))
    return rows

def features(row, extra=True):
    # Dalykas naudojamas tik imtims atskirti. Klasės žymos ir auditorijos čia nėra.
    base = ('konstanta', 'g=' + row['grupe'], 's=' + row['saltinis'],
            'd=' + row['diena'], 't=' + row['pradzia'],
            'dt=' + row['diena'] + '/' + row['pradzia'])
    return base + ('k=' + row['grupiu_kiekis'],) if extra else base

def probability(w, x):
    z = sum(w.get(j, 0.) for j in x)
    return 1. / (1. + math.exp(-z))

def cost(w, data, indices):
    return sum(math.log1p(math.exp((1 - 2*data[i][1])*sum(w.get(j, 0.) for j in data[i][0])))
               for i in indices) / len(indices)

def train(data, train_ids, test_ids, fold):
    rng = random.Random(SEED + fold)
    weights = {}
    curve = []
    order = train_ids.copy()
    for epoch in range(EPOCHS + 1):
        if epoch:
            rng.shuffle(order)
            rate = 0.1 / math.sqrt(epoch)
            for i in order:
                x, y = data[i]
                step = rate * (y - probability(weights, x))
                for j in x:
                    weights[j] = weights.get(j, 0.) + step
        if epoch in (0, 1, 2, 5, 10, 20, 30, 40):
            curve.append([epoch, cost(weights, data, train_ids), cost(weights, data, test_ids)])
    return weights, curve

def metrics(pairs):
    matrix = Counter(pairs)
    tn, fp, fn, tp = [matrix[key] for key in [(0,0), (0,1), (1,0), (1,1)]]
    return dict(n=len(pairs), tn=tn, fp=fp, fn=fn, tp=tp, correct=tn+tp,
                accuracy=(tn+tp)/len(pairs), precision=tp/max(1,tp+fp),
                recall=tp/max(1,tp+fn), f1=2*tp/max(1,2*tp+fp+fn))

def main(extra=True):
    rows = read_data()
    data = [(features(r, extra), int(r['nuotoliu'])) for r in rows]
    folds = [(int(r['dalykas'][1:]) - 1) % FOLDS for r in rows]
    predictions, curves, sections = {}, [], []
    for fold in range(FOLDS):
        train_ids = [i for i,f in enumerate(folds) if f != fold]
        test_ids = [i for i,f in enumerate(folds) if f == fold]
        assert not ({rows[i]['dalykas'] for i in train_ids} & {rows[i]['dalykas'] for i in test_ids})
        weights, curve = train(data, train_ids, test_ids, fold)
        curves.append(curve)
        for i in test_ids:
            x, y = data[i]
            p = probability(weights, x)
            base = int(rows[i]['pradzia'] >= '17:15')
            assert i not in predictions
            predictions[i] = (y, base, int(p>=0.5), round(p,6), fold+1)
        sections.append(dict(fold=fold+1, train=len(train_ids), test=len(test_ids),
                             **{k:metrics([(predictions[i][0], predictions[i][j]) for i in test_ids])
                                for j,k in [(1,'rule'),(2,'model')]}))
    assert sorted(predictions) == list(range(len(rows)))
    pooled = {k:metrics([(p[0],p[j]) for p in predictions.values()])
              for j,k in [(1,'rule'),(2,'model')]}
    average = [[block[0][0]]+[sum(pt[j] for pt in block)/FOLDS for j in [1,2]]
               for block in zip(*curves)]
    result = dict(**pooled, folds=sections, curve=average)
    assert all(len(group["model"])>0 for group in sections)
    assert pooled["model"]["n"] == len(rows) == 300
    print("Papildomas grupių skaičiaus požymis", extra)
    for label, key in [("Laiko taisyklė", "rule"), ("Logistinė regresija", "model")]:
        print(label, "tikslumas", round(pooled[key]["accuracy"], 3), "F1", round(pooled[key]["f1"], 3))
    return result


if __name__ == "__main__":
    main(False)
    main()
