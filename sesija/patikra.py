"""Sesijos planavimo bandymai su išgalvotais įrašais."""
from collections import defaultdict
from datetime import date
import unittest
from planner import make_session, solve


def generate():
    groups = ["TEST-1", "TEST-2"]
    data = {"groups": groups, "lessons": [
        dict(group=g, subject=f"Dalykas {i}", teacher=f"T{i}", room="X")
        for g in groups for i in range(1, 7)
    ]}
    return make_session(data, "2031-02-03", end_date="2031-02-14")


def audit(test, cfg, result):
    exams = {e['id']: e for e in cfg['exams'] if e.get('enabled', True)}
    capacities = {r['name']: r['capacity'] for r in cfg['rooms']}
    active = set()
    grouped = defaultdict(list)
    for r in result['scheduled']:
        e = exams[r['id']]
        test.assertTrue(cfg['start_date'] <= r['date'] <= cfg['end_date'])
        test.assertIn(r['date'],cfg['dates'])
        test.assertGreaterEqual(capacities[r['room']], e['size'])
        test.assertEqual(r['start'], cfg['slots'][r['slot']]['start'])
        test.assertLessEqual(r['end'], cfg['slots'][r['slot']]['end'])
        people = [('teacher', t) for t in e['teachers']]
        for resource in [('group', e['group']),('room',r['room'])]+people:
            key = (r['date'],r['slot'],*resource)
            test.assertNotIn(key,active)
            active.add(key)
        grouped[e['group']].append(r)
    for b in cfg['blocks']+cfg['class_blocks']:
        for slot in range(len(cfg['slots'])) if b.get('slot') is None else [b['slot']]:
            test.assertNotIn((b['date'],slot,b['kind'],b['name']),active)
    expected=[]
    for group, rows in sorted(grouped.items()):
        rows.sort(key=lambda r:(r['date'],r['start']))
        for a,b in zip(rows, rows[1:]):
            if cfg['min_rest_days'] or cfg['max_per_day']==1:
                test.assertGreater((date.fromisoformat(b['date'])-date.fromisoformat(a['date'])).days,
                                   cfg['min_rest_days'])
            if a['hard'] and b['hard']:
                expected.append(dict(group=group, first_id=a['id'], second_id=b['id']))
    test.assertEqual(result['hard_sequence_pairs'],expected)
    test.assertEqual(result['metrics']['hard_sequence_pairs'],len(expected))
    test.assertEqual(result['metrics']['conflicts'],0)
    test.assertCountEqual([row['id'] for row in result['scheduled']+result['unscheduled']],list(exams))


class SessionTest(unittest.TestCase):

    def test_sesija(self):
        cfg = generate()
        plans = solve(cfg)
        for key in ("baseline", "improved"):
            plan = plans[key]
            audit(self, cfg, plan)
            self.assertEqual(len(plan["scheduled"]), 12)
        self.assertLessEqual(plans["improved"]["metrics"]["consecutive_pairs"],
                             plans["baseline"]["metrics"]["consecutive_pairs"])

    def test_trumpas_laikas(self):
        cfg = generate()
        cfg["dates"] = cfg["dates"][:1]
        cfg["end_date"] = cfg["dates"][0]
        plan = solve(cfg)["improved"]
        audit(self, cfg, plan)
        self.assertEqual(len(plan["unscheduled"]),10)

    def test_sunkus(self):
        cfg = generate()
        for e in cfg["exams"]:
            e["hard"] = e["group"] == "TEST-1"
        plan = solve(cfg)["improved"]
        audit(self, cfg, plan)
        self.assertEqual(plan["metrics"]["hard_sequence_pairs"], 5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
