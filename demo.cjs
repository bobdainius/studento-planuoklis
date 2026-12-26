'use strict';
const {events, diff} = require('./studento.cjs');
const group='TEST-1';
const schedules=[{id:'regular', kind:'regular', valid_from:'2031-02-03', valid_to:'2031-02-16'}];
const item={group, schedule_id:'regular', subject:'Bandymas A', week:'A', day:0,
  start:'09:00', end:'10:00', remote:false, room:'X'};
const before={schedules, lessons:[item]};
const after={schedules, lessons:[
  {...item, remote:true, room:''},
  {...item, subject:'Bandymas B', start:'09:40', end:'10:30',room:'Y'},
  {...item, subject:'Bandymas C', week:'B', activity_label:'Egz.'}
]};
for(const row of events(after,group)) {
  const label={lesson:'Paskaita',exam:'Egzaminas'}[row.kind] || row.kind;
  console.log(row.date, row.start, label, row.subject, row.remote?'nuotoliu':row.room);
  for(const other of row.overlaps) console.log('  Sutapimas su',other.subject,other.minutes,'min.');
}
for(const change of diff(before,after,group).mode_notices)
  console.log('Pasikeitė užsiėmimo būdas',change[3],change[6]?'nuotoliu':'auditorijoje');
