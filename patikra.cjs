'use strict';
// Visi įrašai sukurti šiai patikrai. Tikrinami vietiniai kodo fragmentai.
const assert = require('node:assert/strict');
const { events, diff } = require('./studento.cjs');

let count = 0;
function check(title, run) {
  run();
  console.log('✓ ' + title);
  count++;
}

const group = 'TEST-1';
const first = '2031-02-03';
const item = {
  group, subject: 'Bandymas A', date: first, start: '09:00', end: '10:00',
  room: 'X', remote: false, schedule_id: 'regular'
};
const snapshot = (...lessons) => ({ schedules: [{id: 'regular', kind: 'regular'}], lessons });
const next = { ...item, subject: 'Bandymas B', start: '09:40', end: '10:30' };

check('Kitos grupės pakeitimas pasirinktos grupės neveikia', () => {
  const after = snapshot(item, { ...next, group: 'TEST-2' });
  assert.deepEqual(diff(snapshot(item), after, group).changes[group], []);
  assert.equal(events(after, group).length, 1);
});

check('Perkėlus paskaitą į nuotolį aptinkamas būdo pasikeitimas', () => {
  const result = diff(snapshot(item), snapshot({ ...item, remote: true, room: '' }), group);
  assert.equal(result.changes[group][0].removed[0][5], 'X');
  assert.equal(result.changes[group][0].added[0][5], 'Nuotoliu');
  assert.deepEqual(result.mode_notices, [[group, first, '09:00', 'Bandymas A', '', 'lesson', true]]);
});

check('Pakeitus tik auditoriją nėra įspėjimo apie nuotolį', () => {
  const result = diff(snapshot(item), snapshot({ ...item, room: 'Y' }), group);
  assert.equal(result.changes[group][0].added[0][5], 'Y');
  assert.deepEqual(result.mode_notices, []);
});

check('Du tos pačios grupės užsiėmimai persidengia 20 minučių', () => {
  const both = events(snapshot(item, next), group);
  assert.deepEqual(both.map(e => e.overlaps[0].minutes), [20, 20]);
});

check('Skirtingų pogrupių užsiėmimai nelaikomi konfliktu', () => {
  const both = events(snapshot({ ...item, subgroup: '1 gr.' }, { ...next, subgroup: '2 gr.' }), group);
  assert.deepEqual(both.map(e => e.overlaps), [[], []]);
});


check('Pirmadieniai priskiriami A ir B savaitėms', () => {
  const data = snapshot({ ...item, date: null, week:'A', day:0 }, { ...item, date:null, week:'B', day:0, subject:'Bandymas B' });
  Object.assign(data.schedules[0], {valid_from:first, valid_to:'2031-02-16'});
  assert.deepEqual(events(data,group).map(v=>[v.subject,v.date]),[['Bandymas A', first],['Bandymas B','2031-02-10']]);
});
check('Egz. santrumpa atpažįstama atskirame lauke', () => {
  assert.equal(events(snapshot({...item, activity_label:'Egz.'}),group)[0].kind,'exam');
});
check('Sudėtinę žymą reikia patvirtinti', () => {
  assert.equal(events(snapshot({...item, activity_label:'Bandomasis egz.'}),group)[0].kind,'unconfirmed');
});

console.log('Patikrų be klaidų skaičius – ' + count + '.');
