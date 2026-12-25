// The inspection job: upload, confirm the readings beside the scan (or from a typed sheet or CSV), then approve the note.
// The server decides every step. Text from a scan or a model is always added as text, never as HTML.

const HEADING = { equipment_tag: 'Equipment tag', equipment_type: 'Equipment type', unit: 'Unit', previous_date: 'Previous inspection date', current_date: 'Current inspection date', required_thickness: 'Required minimum thickness', material: 'Material', organisation: 'Organisation' };
const COLUMNS = { point_id: 'Point', location: 'Location', nominal: 'Nominal', previous: 'Previous', current: 'Current', printed_loss: 'Loss' };
const WORDS = { background: 'Background', findings: 'Findings', request: 'Approval sought' };
const EXTRAS = { department: 'Department', ref_no: 'Reference file number', cost: 'Cost and shutdown impact', prepared_by: 'Prepared by', reviewed_by: 'Reviewed by', approved_by: 'Approved by' };
const STEPS = { upload: 'Keep the original file', read: 'Read the scan', map: 'Your choice of columns', check: 'Check the readings', confirm: 'Your answers', calculate: 'Calculate', draft: 'Write the note', 'check draft': 'Check the note', edit: 'Check the words again', approve: 'Your approval', reject: 'Your rejection', files: 'Make the files' };

// What a column of a CSV may hold. The server keeps the same list and refuses anything else.
const FIELDS = { point_id: 'Point', location: 'Location', nominal: 'Nominal', previous: 'Previous reading', current: 'Current reading', printed_loss: 'Loss', unit: 'Unit', current_date: 'Date of the reading', previous_date: 'Previous inspection date', equipment_tag: 'Equipment tag', required_thickness: 'Required minimum thickness', equipment_type: 'Equipment type', material: 'Material', organisation: 'Organisation' };
const typedJob = () => job && job.source === 'typed';

const AUTOMATED_STEPS = { confirm: 'Answers given automatically', approve: 'Approved automatically for a test', reject: 'Rejected automatically for a test' };
const AUTOMATED = 'This is an automated test. No person confirms or approves anything here, and the files say so.';

let job = null;       // The open job, as the server last sent it.
let form = null;      // What the person has typed on the confirm screen.
let jobView = 0;      // Goes up when another job is opened, so late answers are ignored.
let sendingJob = false;
const typedExtras = new Map();  // What a person typed under "Not on the sheet", by job, until the files are made.

const cellKey = (row, field) => `${row === null ? '' : row}:${field}`;
// A typed sheet's doubt carries its own key, which changes with its values. A scan's key is its place.
const doubtKey = (doubt) => doubt.key || `doubtful:${cellKey(doubt.row, doubt.field)}`;

function jobProblem(text, list) {
  const box = $('job-problem');
  box.replaceChildren(text || '');
  if (list && list.length) {
    const items = element('ul');
    for (const one of list) items.append(element('li', '', one));
    box.append(items);
  }
  box.hidden = !text;
}

async function ask(path, body) {
  const response = await fetch(`/api/inspections/${job.id}/${path}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...body, version: job.version }),
  }).catch(() => { throw new Error('The app is not answering. Check that it is still running.'); });
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(typeof answer.detail === 'string' ? answer.detail : `The app reported a problem (status ${response.status}).`);
    error.problems = answer.problems;
    error.view = answer.view;  // The refusal was recorded, so the job has moved on.
    throw error;
  }
  return answer;
}

// Sends one request at a time, then shows where the job stands.
async function act(path, body, trigger) {
  if (sendingJob) return;
  sendingJob = true;
  if (trigger) trigger.disabled = true;
  const view = jobView;
  jobProblem('');
  try {
    const answer = await ask(path, body);
    if (view === jobView) showJob(answer);
  } catch (error) {
    if (view === jobView) {
      if (error.view) showJob(error.view);
      jobProblem(error.message, error.problems);
      $('job-problem').scrollIntoView({ block: 'nearest' });
    }
  } finally {
    sendingJob = false;
    if (trigger) trigger.disabled = false;
    loadJobs();
  }
}

function button(text, onClick, className) {
  const item = element('button', className, text);
  item.type = 'button';
  item.addEventListener('click', () => onClick(item));
  return item;
}

// Upload

function newJob() {
  jobView += 1;
  job = null;
  form = null;
  jobProblem('');
  $('job-title').textContent = 'New inspection';
  const box = element('div', 'empty');
  const label = element('label', 'upload');
  const input = element('input');
  input.type = 'file';
  input.accept = '.png,.jpg,.jpeg,.pdf,.xlsx,.csv,image/png,image/jpeg,application/pdf,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
  label.append(element('span', 'empty-title', 'Choose an inspection sheet'), input);
  const blank = element('a', '', 'Download the blank Excel template');
  blank.href = '/api/inspections/template.xlsx';
  blank.download = 'inspection_template.xlsx';
  const typedNote = element('p', '', 'Or a typed sheet: the Excel template filled in (.xlsx), or a CSV exported by a thickness gauge with a row of headings. Plain code reads these, not a model. ');
  typedNote.append(blank, '.');
  box.append(label, element('p', '', 'A scan of one page, as PNG, JPG or PDF, up to 20 MB. The original is kept unchanged on this computer.'), typedNote);
  input.addEventListener('change', () => { if (input.files[0]) upload(input.files[0], input); });
  $('job-body').replaceChildren(box);
  markOpenJob();
}

async function upload(file, input) {
  const view = jobView;
  input.disabled = true;
  jobProblem('');
  try {
    const answer = await (await api(`/api/inspections?name=${encodeURIComponent(file.name)}`, { method: 'POST', body: file })).json();
    loadJobs();
    if (view === jobView) openJob(answer.id);
  } catch (error) {
    if (view !== jobView) return;
    jobProblem(error.message);
    input.disabled = false;
    input.value = '';
  }
}

// Showing a job

async function openJob(id) {
  const view = ++jobView;
  jobProblem('');
  try {
    const found = await (await api(`/api/inspections/${id}`)).json();
    if (view === jobView) showJob(found);
  } catch (error) {
    if (view === jobView) jobProblem(error.message);
  }
}

async function watchJob(view) {
  while (true) {
    await new Promise((resolve) => setTimeout(resolve, 1000));
    if (view !== jobView || !job) return;
    try {
      const found = await (await api(`/api/inspections/${job.id}`)).json();
      if (view !== jobView) return;
      if (!found.busy) { showJob(found); loadJobs(); return; }
      job = found;
      const list = $('job-body').querySelector('.steps');
      if (list) list.replaceWith(stepList(found));
    } catch (error) {
      if (view === jobView) jobProblem(error.message);
    }
  }
}

function showJob(found) {
  const view = ++jobView;
  job = found;
  form = null;
  $('job-title').textContent = found.title;
  markOpenJob();
  jobProblem(!found.busy && found.phase !== 'done' ? found.message || '' : '', found.phase === 'confirm' ? [] : found.problems);
  const body = $('job-body');
  if (found.busy) {
    body.replaceChildren(
      element('p', 'waiting', found.phase === 'reading' ? 'Reading the scan with two models, one after the other. This takes about two minutes.' : 'Writing the note. Code puts the numbers in and checks every one.'),
      button('Stop', (b) => stopJob(b)), stepList(found), ...(typedJob() ? [] : [scanPicture()]));
    watchJob(view);
    return;
  }
  const screens = {
    confirm: confirmScreen, approve: approveScreen, ask: askScreen, done: doneScreen, map: mapScreen,
    read_failed: () => typedJob()
      ? [element('p', '', 'The file was not read, so there is nothing to confirm. Upload it again.'), stepList(found)]
      : [element('p', '', 'The scan was not read, so there is nothing to confirm.'), button('Read it again', (b) => act('again', {}, b), 'primary'), stepList(found), scanPicture()],
    rejected: () => [element('p', '', found.rejected_by_test ? 'This note was rejected automatically for a test. No files were made.' : 'You rejected this note. No files were made.'), button('Write a new draft', (b) => act('again', {}, b), 'primary'), button('Change the readings', changeReadings), stepList(found)],
  };
  body.replaceChildren(...screens[found.phase]());
}

async function stopJob(trigger) {
  trigger.disabled = true;
  try { await ask('stop'); } catch (error) { jobProblem(error.message); trigger.disabled = false; }
}

function scanPicture() {
  const link = element('a', 'scan');
  link.href = `/api/inspections/${job.id}/scan`;
  link.target = '_blank';
  link.title = 'Open the scan at full size';
  const picture = element('img');
  picture.src = link.href;
  picture.alt = 'The scan that was uploaded';
  link.append(picture);
  return link;
}

function stepList(found) {
  const box = element('details', 'steps');
  box.open = found.busy || found.phase === 'done';
  box.append(element('summary', '', 'Steps and times'));
  const list = element('ul', 'rows');
  for (const step of found.steps) {
    const end = step.finished ? Date.parse(step.finished) : Date.now();
    const person = ['confirm', 'approve', 'reject', 'edit', 'map'].includes(step.name);
    const took = person ? '' : `${((end - Date.parse(step.started)) / 1000).toFixed(1)} s`;
    const name = step.name === 'read' && typedJob() ? 'Read the file with plain code' : STEPS[step.name];
    list.append(row((step.automated && AUTOMATED_STEPS[step.name]) || name || step.name, [step.model, took, step.error].filter(Boolean).join('. '),
      { running: 'Working', done: 'Done', stopped: step.name === 'confirm' ? 'Needs answers' : 'Stopped', failed: 'Not passed' }[step.state], step.state === 'done'));
  }
  box.append(list);
  return box;
}

function changeReadings() {
  jobProblem('');
  $('job-body').replaceChildren(...confirmScreen());
}

// Column screen, for a CSV whose columns are not all known for certain. Nothing is chosen for a person.

function mapScreen() {
  const chosen = {};
  const box = element('div', 'values');
  if (job.automating) box.append(element('p', 'warn', AUTOMATED));
  box.append(element('p', 'note', 'Plain code read this CSV, but could not tell for certain what every column holds. Say what each column is, or that it is not used. Columns whose heading the app knows are filled in for you; check them too.'));
  const wrap = element('div', 'table-box');
  const table = element('table');
  const head = element('tr');
  for (const name of ['Column', 'Heading in the file', 'First values', 'It holds']) head.append(element('th', '', name));
  table.append(head);
  for (const column of job.columns) {
    const line = element('tr');
    const pick = element('select');
    pick.setAttribute('aria-label', `What column ${column.column + 1} holds`);
    pick.append(new Option('Choose…', ''));
    for (const [field, name] of Object.entries(FIELDS)) pick.append(new Option(name, field));
    pick.append(new Option('Not used', 'not_used'));
    pick.value = column.match || '';
    if (column.match) chosen[column.column] = column.match;
    pick.addEventListener('change', () => { if (pick.value) chosen[column.column] = pick.value; else delete chosen[column.column]; });
    line.append(element('td', '', String(column.column + 1)), element('td', '', column.heading || '(no heading)'), element('td', '', column.examples.join(', ')));
    const cell = element('td');
    cell.append(pick);
    line.append(cell);
    table.append(line);
  }
  wrap.append(table);
  box.append(wrap, button('Use these columns', (b) => act('columns', { mapping: chosen }, b), 'primary'));
  return [box, stepList(job)];
}

// Confirm screen

function confirmScreen() {
  form = {
    sheet: JSON.parse(JSON.stringify(job.sheet)), start_date: job.start_date || '', left_out: { ...job.left_out },
    accepted: { ...job.accepted }, checked: new Set(job.checked), deleted: new Set(),
  };
  const side = element('div', typedJob() ? '' : 'beside');
  const values = element('div', 'values');
  side.append(...(typedJob() ? [] : [scanPicture()]), values);
  if (job.automating) values.append(element('p', 'warn', AUTOMATED));
  if (typedJob()) values.append(element('p', 'note', `Plain code read these values from ${job.title}. No model read it. Change any value, add or delete rows, or rename points. Every change is kept in the evidence log with the old and the new value.`));
  for (const note of job.notes) values.append(element('p', 'warn', note));
  const questions = questionList();
  const against = typedJob() ? 'your file' : 'the scan';
  if (questions.length) {
    values.append(element('h3', '', 'Check these first'), element('p', 'note', `Compare each one with ${against}. Nothing is calculated until every one has an answer.`), ...questions);
  } else {
    values.append(element('p', 'note', typedJob() ? 'The checks found nothing odd. Compare the table with your file before you confirm.' : 'Both readers agree on every value, and the checks found nothing odd. Compare the table with the scan before you confirm.'));
  }
  values.append(element('h3', '', 'All readings'), headingTable(), readingTable(), startDate());
  const done = button('Confirm readings and calculate', (b) => act('readings', { ...form, start_date: form.start_date || null, checked: [...form.checked], deleted: [...form.deleted] }, b), 'primary');
  values.append(done);
  return [side, stepList(job)];
}

function valueAt(rowNumber, field) {
  return rowNumber === null ? form.sheet.header[field] : form.sheet.rows[rowNumber][field];
}

// One box for one value. The same value may be on screen twice, so both boxes follow each other.
function valueBox(rowNumber, field, name) {
  const input = element('input');
  input.value = valueAt(rowNumber, field) || '';
  input.dataset.cell = cellKey(rowNumber, field);
  input.setAttribute('aria-label', rowNumber === null ? name : `${name}, row ${rowNumber + 1}`);
  input.autocomplete = 'off';
  input.addEventListener('input', () => setValue(rowNumber, field, input.value, input));
  return input;
}

function setValue(rowNumber, field, value, from) {
  (rowNumber === null ? form.sheet.header : form.sheet.rows[rowNumber])[field] = value.trim() || null;
  for (const other of document.querySelectorAll(`#job-body input[data-cell="${cellKey(rowNumber, field)}"]`)) {
    if (other !== from) other.value = value;
  }
}

function questionList() {
  const cells = new Map();  // Everything open about one value goes together.
  const at = (rowNumber, field) => {
    const id = cellKey(rowNumber, field);
    if (!cells.has(id)) cells.set(id, { row: rowNumber, field, doubt: null, flags: [] });
    return cells.get(id);
  };
  for (const doubt of job.doubts) if (!(doubt.row !== null && String(doubt.row) in job.left_out)) at(doubt.row, doubt.field).doubt = doubt;
  for (const flag of job.flags) at(flag.row, flag.field).flags.push(flag);
  const open = new Set(job.open);
  const isOpen = (cell) => cell.flags.some((f) => open.has(f.key)) || (cell.doubt && open.has(doubtKey(cell.doubt)));
  return [...cells.values()].sort((a, b) => isOpen(b) - isOpen(a)).map((cell) => question(cell, isOpen(cell)));
}

function question(cell, open) {
  const box = element('div', open ? 'question-box' : 'question-box answered');
  const single = cell.field && (cell.row === null ? cell.field in HEADING : cell.field in COLUMNS);
  const name = cell.row === null ? HEADING[cell.field] || 'This sheet' : `${job.sheet.rows[cell.row].point_id || `Row ${cell.row + 1}`}: ${COLUMNS[cell.field]}`;
  box.append(element('strong', '', name));
  if (cell.doubt) {
    const reader = (n) => job.readers[n] || `Reader ${n + 1}`;
    const seen = cell.doubt.suggestion ? ` ${cell.doubt.seen.map((value, n) => `${reader(n)} saw ${value || 'nothing'}.`).join(' ')}`
      : cell.doubt.seen.length === 2 ? ` They saw ${cell.doubt.seen.map((value) => value || 'nothing').join(' and ')}.` : '';
    box.append(element('p', 'warn', cell.doubt.why + seen));
  }
  for (const flag of cell.flags) box.append(element('p', 'warn', flag.text));
  if (single && !(cell.field === 'previous' && cell.row === null)) {
    const line = element('div', 'answer');
    line.append(valueBox(cell.row, cell.field, name));
    if (cell.doubt && cell.doubt.suggestion) {
      const accept = button(`Accept ${cell.doubt.suggestion}`, () => { setValue(cell.row, cell.field, cell.doubt.suggestion); });
      accept.setAttribute('aria-label', `Accept the suggestion ${cell.doubt.suggestion} for ${name}`);
      line.append(accept);
    } else for (const seen of new Set((cell.doubt && cell.doubt.seen.length === 2 ? cell.doubt.seen : []).filter(Boolean))) {
      line.append(button(`Use ${seen}`, () => { setValue(cell.row, cell.field, seen); }));
    }
    box.append(line);
  }
  // A suggestion has no tick: the field stays empty until a value is typed or accepted.
  if (cell.doubt && !cell.doubt.suggestion) box.append(tick(typedJob() ? 'I compared this value with my file' : 'I compared this value with the scan', form.checked.has(doubtKey(cell.doubt)), (on) => form.checked[on ? 'add' : 'delete'](doubtKey(cell.doubt))));
  if (cell.flags.some((flag) => flag.fix)) box.append(element('p', 'note', cell.row === null ? 'Fill in or correct the value.' : 'Correct the value, or leave the point out below.'));
  for (const flag of cell.flags.filter((f) => !f.fix && f.type === 'missing')) {
    const id = flag.key;
    box.append(tick('It is empty on the sheet', id in form.accepted, (on) => { if (on) form.accepted[id] = ''; else delete form.accepted[id]; }));
  }
  const odd = cell.flags.filter((f) => !f.fix && f.type !== 'missing').map((f) => f.key);
  if (odd.length) {
    const label = element('label', 'reason', single ? 'If the value is right, say why you accept it' : 'Say what you did about it');
    const reason = element('input');
    reason.value = form.accepted[odd[0]] || '';
    reason.addEventListener('input', () => {
      for (const id of odd) if (reason.value.trim()) form.accepted[id] = reason.value; else delete form.accepted[id];
    });
    label.append(reason);
    box.append(label);
  }
  return box;
}

function tick(text, on, change) {
  const label = element('label', 'tick');
  const box = element('input');
  box.type = 'checkbox';
  box.checked = on;
  box.addEventListener('change', () => change(box.checked));
  label.append(box, text);
  return label;
}

function marked(rowNumber, field) {
  return job.doubts.some((d) => d.row === rowNumber && d.field === field) || job.flags.some((f) => f.row === rowNumber && f.field === field);
}

function headingTable() {
  const box = element('div', 'fields');
  for (const [field, name] of Object.entries(HEADING)) {
    const label = element('label', marked(null, field) ? 'doubtful' : '', name);
    label.append(valueBox(null, field, name));
    box.append(label);
  }
  return box;
}

function readingTable() {
  const wrap = element('div', 'table-box');
  const table = element('table');
  const head = element('tr');
  for (const name of [...Object.values(COLUMNS), 'Leave out, and why', ...(typedJob() ? ['Delete'] : [])]) head.append(element('th', '', name));
  table.append(head);
  form.sheet.rows.forEach((_, n) => table.append(readingRow(n)));
  wrap.append(table, button(typedJob() ? 'Add a row' : 'Add a row the app missed', () => {
    form.sheet.rows.push(Object.fromEntries(Object.keys(COLUMNS).map((field) => [field, null])));
    table.append(readingRow(form.sheet.rows.length - 1));
  }));
  return wrap;
}

function readingRow(n) {
  const line = element('tr');
  for (const [field, name] of Object.entries(COLUMNS)) {
    const cell = element('td', marked(n, field) ? `doubtful ${field}` : field);
    cell.append(valueBox(n, field, name));
    line.append(cell);
  }
  const cell = element('td', 'leave');
  const reason = element('input');
  reason.placeholder = 'Reason';
  reason.value = form.left_out[n] || '';
  reason.hidden = !(n in form.left_out);
  reason.setAttribute('aria-label', `Reason for leaving out row ${n + 1}`);
  reason.addEventListener('input', () => { form.left_out[n] = reason.value; });
  const box = element('input');
  box.type = 'checkbox';
  box.checked = n in form.left_out;
  box.setAttribute('aria-label', `Leave out row ${n + 1}`);
  box.addEventListener('change', () => {
    reason.hidden = !box.checked;
    if (box.checked) form.left_out[n] = reason.value; else delete form.left_out[n];
  });
  cell.append(box, reason);
  line.append(cell);
  if (typedJob()) {
    // A deleted row is still shown, struck through, until the answers are sent. The log keeps what it held.
    const gone = element('td', 'leave');
    const remove = element('input');
    remove.type = 'checkbox';
    remove.checked = form.deleted.has(n);
    remove.setAttribute('aria-label', `Delete row ${n + 1}`);
    remove.addEventListener('change', () => {
      if (remove.checked) { form.deleted.add(n); box.checked = false; reason.hidden = true; delete form.left_out[n]; } else form.deleted.delete(n);
      box.disabled = remove.checked;
      for (const input of line.querySelectorAll('input:not([type=checkbox])')) input.disabled = remove.checked;  // A deleted row cannot be edited.
      line.classList.toggle('deleted', remove.checked);
    });
    gone.append(remove);
    line.append(gone);
  }
  return line;
}

function startDate() {
  const label = element('label', 'reason', 'Date from which the nominal thickness applies, YYYY-MM-DD. Leave empty if you do not know it. Without it there is no long-term rate.');
  const input = element('input');
  input.value = form.start_date;
  input.addEventListener('input', () => { form.start_date = input.value.trim(); });
  label.append(input);
  return label;
}

// Approve screen

function resultTable() {
  const unit = job.sheet.header.unit;
  const wrap = element('div', 'table-box');
  const table = element('table', 'results');
  const head = element('tr');
  for (const name of ['Point', 'Location', `Previous (${unit})`, `Current (${unit})`, `Loss (${unit})`, `Short-term (${unit}/yr)`, `Long-term (${unit}/yr)`, 'Rate used', 'Remaining life (years)']) head.append(element('th', '', name));
  table.append(head);
  for (const r of job.table || []) {
    const line = element('tr');
    for (const value of [r.point, r.location || 'Not on the sheet', r.previous, r.current, r.loss, r.short_term, r.long_term || 'Not available', r.basis, r.life || 'No loss, so no limit']) line.append(element('td', '', value));
    table.append(line);
  }
  wrap.append(table, element('p', 'warn', 'Calculation method not yet reviewed by a qualified engineer'));
  return wrap;
}

function noteEditor() {
  const boxes = {};
  const extras = {};
  if (!typedExtras.has(job.id)) typedExtras.set(job.id, {});
  const typed = typedExtras.get(job.id);
  const parts = [element('h3', '', 'The note')];
  for (const [name, title] of Object.entries(WORDS)) {
    const label = element('label', 'reason', title);
    const area = element('textarea');
    area.rows = 4;
    area.value = job.words ? job.words[name] || '' : '';
    boxes[name] = area;
    label.append(area);
    parts.push(label);
  }
  const words = () => Object.fromEntries(Object.entries(boxes).map(([name, area]) => [name, area.value]));
  const list = element('details', 'phrases');
  const items = element('ul');
  for (const phrase of job.phrases || []) items.append(element('li', '', phrase));
  list.append(element('summary', '', 'Phrases you can use for numbers'), element('p', 'note', 'A number may stand in the note only inside one of these. Copy the phrase as it is.'), items);
  parts.push(list);
  parts.push(button('Check my changes', (b) => act('words', { words: words() }, b)));
  parts.push(element('h3', '', 'Not on the sheet'), element('p', 'note', 'Anything you leave empty appears as "To be filled".'));
  const fields = element('div', 'fields');
  for (const [name, title] of Object.entries(EXTRAS)) {
    const label = element('label', '', title);
    const input = element('input');
    input.value = typed[name] ?? job.extras[name] ?? '';
    input.maxLength = 300;
    input.addEventListener('input', () => { typed[name] = input.value; });
    extras[name] = input;
    label.append(input);
    fields.append(label);
  }
  parts.push(fields);
  const decide = element('div', 'answer');
  decide.append(
    button('Approve and make the files', (b) => act('decision', { decision: 'approve', words: words(), extras: Object.fromEntries(Object.entries(extras).map(([name, input]) => [name, input.value])) }, b), 'primary'));
  decide.append(button('Reject', (b) => act('decision', { decision: 'reject' }, b)));
  decide.append(button('Change the readings', changeReadings));
  parts.push(decide);
  return parts;
}

function approveScreen() {
  return [...(job.automating ? [element('p', 'warn', AUTOMATED)] : []), element('p', 'note', `A model wrote these words. Code put in every number and traced it to ${job.confirmed_by_test ? 'the readings' : 'your readings'} or the calculation. ${job.automating ? 'The files are made only after an approval, here an automatic one.' : 'Read it before you approve. Only your approval makes the files.'}`), resultTable(), ...noteEditor(), stepList(job)];
}

function askScreen() {
  return [element('p', '', 'There is no checked note yet. Try another draft, or write the words yourself below.'), button('Try another draft', (b) => act('again', {}, b), 'primary'), resultTable(), ...noteEditor(), stepList(job)];
}

// Who confirmed the readings and who approved the note are two things. Either may have been a test.
function madeBy() {
  if (job.approved_by_test && job.confirmed_by_test) return 'This note was made automatically for a test. No person confirmed or approved it.';
  if (job.approved_by_test) return 'You confirmed the readings, but the note was approved automatically for a test. No person approved it.';
  if (job.confirmed_by_test) return 'You approved this note, but its readings were confirmed automatically for a test. No person compared them with the scan.';
  return 'You approved this note. These files are on this computer.';
}

function doneScreen() {
  typedExtras.delete(job.id);
  const list = element('ul', 'rows');
  for (const file of job.files) {
    const item = element('li');
    const link = element('a', 'row-name', file.name);
    link.href = `/api/inspections/${job.id}/files/${file.id}`;
    link.download = file.name;
    item.append(link, element('span', 'row-detail', `${Math.ceil(file.size / 1024)} KB`));
    list.append(item);
  }
  return [element('p', '', madeBy()), list, button('Create a slide deck', () => startPackFrom(job.id, 'brief-slides')), resultTable(), stepList(job)];
}

// List of jobs

function markOpenJob() {
  for (const item of document.querySelectorAll('#jobs .open')) {
    if (job && item.dataset.id === job.id) item.setAttribute('aria-current', 'true');
    else item.removeAttribute('aria-current');
  }
}

async function removeJob(one) {
  if (!window.confirm(`Delete "${one.title}", its scan and its files? This cannot be undone.`)) return;
  try {
    await api(`/api/inspections/${one.id}`, { method: 'DELETE' });
    typedExtras.delete(one.id);
    if (job && job.id === one.id) newJob();
  } catch (error) {
    jobProblem(error.message);
  }
  loadJobs();
}

async function loadJobs() {
  await fill('jobs', '/api/inspections', (data) => {
    if (!data.inspections.length) return [element('li', 'row-detail', 'No inspections yet.')];
    return data.inspections.map((one) => {
      const item = element('li');
      const open = button(one.title, () => openJob(one.id), 'open');
      open.dataset.id = one.id;
      open.title = one.title;
      const remove = button('Delete', () => removeJob(one), 'remove');
      remove.setAttribute('aria-label', `Delete ${one.title}`);
      item.append(open, remove);
      return item;
    });
  });
  markOpenJob();
}

function showPage(name) {
  for (const page of ['chat', 'inspection', 'documents', 'code', 'packs', 'sandbox']) {
    $(`${page}-page`).hidden = page !== name;
    if (page === name) $(`tab-${page}`).setAttribute('aria-current', 'page');
    else $(`tab-${page}`).removeAttribute('aria-current');
  }
  if (name === 'code') showCodeTasks();
  if (name === 'packs') showPacks();
  if (name === 'inspection') loadJobs();
  if (name === 'sandbox') loadSandbox();
  if (name === 'documents') loadLibrary();
}

$('tab-chat').addEventListener('click', () => showPage('chat'));
$('tab-inspection').addEventListener('click', () => showPage('inspection'));
$('tab-code').addEventListener('click', () => showPage('code'));
$('tab-packs').addEventListener('click', () => showPage('packs'));
$('tab-sandbox').addEventListener('click', () => showPage('sandbox'));
$('new-job').addEventListener('click', newJob);
newJob();
